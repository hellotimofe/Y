import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineInstruction,
    MachineTerminator, MemoryOperand, VirtualRegister,
)
from machine_regalloc import (analyze_machine_liveness, allocate_machine_registers, map_allocation_to_sysv, verify_machine_allocation)


class MachineRegisterAllocationTests(unittest.TestCase):
    def test_liveness_tracks_values_across_blocks(self):
        value = VirtualRegister(0)
        result = VirtualRegister(1)
        fn = MachineFunction("live", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (value, Immediate(7, "int"))),
            ), MachineTerminator("jump", (), (1,))),
            MachineBlock(1, (
                MachineInstruction("copy", (result, value)),
            ), MachineTerminator("return", (result,))),
        ), 2)
        live = analyze_machine_liveness(fn)
        self.assertIn(value, live.live_out[0])
        self.assertIn(value, live.live_in[1])

    def test_memory_address_registers_are_uses(self):
        pointer = VirtualRegister(0, "ptr")
        value = VirtualRegister(1)
        fn = MachineFunction("address", (pointer,), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("load", (value, MemoryOperand(base=pointer))),
            ), MachineTerminator("return", (value,))),
        ), 2)
        live = analyze_machine_liveness(fn)
        self.assertIn(pointer, live.uses[0])

    def test_interfering_values_receive_different_colours(self):
        left, right, total = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = MachineFunction("interfere", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (left, Immediate(10, "int"))),
                MachineInstruction("const", (right, Immediate(20, "int"))),
                MachineInstruction("add", (total, left, right)),
            ), MachineTerminator("return", (total,))),
        ), 3)
        allocation = allocate_machine_registers(fn, register_count=2)
        self.assertNotEqual(allocation.registers[left], allocation.registers[right])
        self.assertFalse(allocation.spills)

    def test_register_pressure_reports_spills(self):
        values = tuple(VirtualRegister(i) for i in range(3))
        result = VirtualRegister(3)
        fn = MachineFunction("pressure", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (values[0], Immediate(1, "int"))),
                MachineInstruction("const", (values[1], Immediate(2, "int"))),
                MachineInstruction("const", (values[2], Immediate(3, "int"))),
                MachineInstruction("add", (result, values[0], values[1])),
                MachineInstruction("add", (result, result, values[2])),
            ), MachineTerminator("return", (result,))),
        ), 4)
        allocation = allocate_machine_registers(fn, register_count=2)
        self.assertTrue(allocation.spills)
        self.assertEqual(allocation.register_count, 2)


    def test_sysv_mapping_uses_only_callee_saved_registers(self):
        left, right, total = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = MachineFunction("abi", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (left, Immediate(2, "int"))),
                MachineInstruction("const", (right, Immediate(3, "int"))),
                MachineInstruction("add", (total, left, right)),
            ), MachineTerminator("return", (total,))),
        ), 3)
        allocation = allocate_machine_registers(fn, register_count=3)
        plan = map_allocation_to_sysv(allocation)
        self.assertTrue(set(plan.physical_registers.values()) <=
                        {"rbx", "r12", "r13", "r14", "r15"})
        self.assertEqual(len(plan.used_callee_saved),
                         len(set(plan.physical_registers.values())))

    def test_sysv_mapping_rejects_more_than_five_colours(self):
        from machine_regalloc import MachineRegisterAllocation
        allocation = MachineRegisterAllocation({}, frozenset(), {}, 6)
        with self.assertRaisesRegex(ValueError, "at most five"):
            map_allocation_to_sysv(allocation)


    def test_allocation_verifier_accepts_valid_plan(self):
        left, right, total = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = MachineFunction("verify", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (left, Immediate(4, "int"))),
                MachineInstruction("const", (right, Immediate(5, "int"))),
                MachineInstruction("add", (total, left, right)),
            ), MachineTerminator("return", (total,))),
        ), 3)
        verify_machine_allocation(allocate_machine_registers(fn, 2))

    def test_allocation_verifier_rejects_interference_conflict(self):
        from machine_regalloc import MachineRegisterAllocation
        left, right = VirtualRegister(0), VirtualRegister(1)
        bad = MachineRegisterAllocation(
            {left: 0, right: 0}, frozenset(),
            {left: frozenset({right}), right: frozenset({left})}, 2,
        )
        with self.assertRaisesRegex(ValueError, "share colour"):
            verify_machine_allocation(bad)

    def test_rejects_unresolved_phis(self):
        from machine_ir import MachinePhi
        value = VirtualRegister(0)
        fn = MachineFunction("phi", (), "int", 0, (
            MachineBlock(0, (), MachineTerminator("return", (value,)),
                         (MachinePhi(value, ((0, value),)),)),
        ), 1)
        with self.assertRaisesRegex(ValueError, "resolve machine phis"):
            analyze_machine_liveness(fn)


if __name__ == "__main__":
    unittest.main()
