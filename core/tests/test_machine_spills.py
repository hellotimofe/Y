import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineInstruction, MachineTerminator,
    MemoryOperand, VirtualRegister, verify_machine_function,
)
from machine_spills import insert_machine_spills


class MachineSpillInsertionTests(unittest.TestCase):
    def test_reloads_uses_and_stores_definitions(self):
        value, result = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("spill", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (value, Immediate(4, "int"))),
                MachineInstruction("add", (result, value, value)),
            ), MachineTerminator("return", (result,))),
        ), 2)
        out = insert_machine_spills(fn, {value})
        block = out.function.blocks[0]
        self.assertEqual(out.frame_size, 16)
        self.assertEqual(out.slots[0].offset, 8)
        self.assertEqual(block.instructions[0].opcode, "const")
        self.assertEqual(block.instructions[1].opcode, "store")
        self.assertEqual(block.instructions[2].opcode, "load")
        self.assertEqual(block.instructions[3].opcode, "add")
        self.assertEqual(block.instructions[3].operands[1],
                         block.instructions[3].operands[2])
        self.assertEqual(block.terminator.operands, (result,))
        verify_machine_function(out.function)

    def test_spilled_parameter_saved_at_entry(self):
        param = VirtualRegister(0)
        fn = MachineFunction("param", (param,), "int", 0, (
            MachineBlock(0, (), MachineTerminator("return", (param,))),
        ), 1)
        out = insert_machine_spills(fn, {param})
        prologue = next(block for block in out.function.blocks
                        if block.id == out.function.entry)
        body = next(block for block in out.function.blocks if block.id == 0)
        self.assertEqual(prologue.instructions[0].opcode, "store")
        self.assertEqual(prologue.terminator.targets, (0,))
        self.assertEqual(body.terminator.operands[0].id, 1)
        self.assertEqual(body.instructions[0].opcode, "load")

    def test_rewrites_spilled_memory_address_registers(self):
        base, result = VirtualRegister(0, "ptr"), VirtualRegister(1)
        fn = MachineFunction("address", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("load", (result, MemoryOperand(base=base))),
            ), MachineTerminator("return", (result,))),
        ), 2)
        out = insert_machine_spills(fn, {base})
        block = out.function.blocks[0]
        self.assertEqual(block.instructions[0].opcode, "load")
        rewritten = block.instructions[1].operands[1]
        self.assertNotEqual(rewritten.base, base)
        self.assertEqual(rewritten.base.type_name, "ptr")
        verify_machine_function(out.function)

    def test_rejects_unresolved_phis(self):
        from machine_ir import MachinePhi
        a, merged = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("phi", (), "int", 0, (
            MachineBlock(0, (), MachineTerminator("jump", (), (1,))),
            MachineBlock(1, (), MachineTerminator("return", (merged,)), (
                MachinePhi(merged, ((0, a),)),
            )),
        ), 2)
        with self.assertRaisesRegex(ValueError, "resolve machine phis"):
            insert_machine_spills(fn, {a})

    def test_cumulative_spill_slots_do_not_overlap(self):
        first, second = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("cumulative", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("return")),
        ), 2)
        first_result = insert_machine_spills(fn, {first})
        second_result = insert_machine_spills(
            fn, {second}, base_offset=first_result.frame_size
        )
        self.assertEqual(first_result.slots[0].offset, 8)
        self.assertEqual(second_result.slots[0].offset, 24)
        self.assertGreater(second_result.slots[0].offset, first_result.slots[0].offset)
        self.assertEqual(second_result.frame_size, 32)

    def test_custom_slot_layout_and_validation(self):
        value = VirtualRegister(0)
        fn = MachineFunction("layout", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("return")),
        ), 1)
        out = insert_machine_spills(fn, {value}, value_layouts={value: (24, 16)})
        self.assertEqual((out.slots[0].size, out.slots[0].alignment), (24, 16))
        self.assertEqual(out.frame_size, 32)
        with self.assertRaises(ValueError):
            insert_machine_spills(fn, {value}, stack_alignment=0)


if __name__ == "__main__":
    unittest.main()
