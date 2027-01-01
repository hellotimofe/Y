import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineIRError,
    MachineInstruction, MachineTerminator, MemoryOperand, VirtualRegister,
    verify_machine_function, verify_machine_program,
)


class MachineIRTests(unittest.TestCase):
    def function(self, instructions=(), terminator=None, count=2):
        return MachineFunction(
            "sample", (), "void", 0,
            (MachineBlock(0, tuple(instructions),
                          terminator or MachineTerminator("return")),),
            count,
        )

    def test_accepts_typed_virtual_register_and_immediate(self):
        dst = VirtualRegister(0, "int")
        fn = self.function((MachineInstruction("const", (dst, Immediate(42, "int")),),))
        verify_machine_function(fn)

    def test_accepts_arithmetic_instruction(self):
        a, b, result = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = self.function((MachineInstruction("add", (result, a, b)),), count=3)
        verify_machine_function(fn)

    def test_accepts_memory_load_and_store(self):
        base = VirtualRegister(0, "ptr")
        value = VirtualRegister(1, "int")
        mem = MemoryOperand(base=base, displacement=8, size=8, alignment=8)
        fn = self.function((
            MachineInstruction("load", (value, mem)),
            MachineInstruction("store", (mem, value)),
        ))
        verify_machine_function(fn)

    def test_accepts_branch_with_boolean_register(self):
        cond = VirtualRegister(0, "bool")
        fn = MachineFunction("brancher", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("branch", (cond,), (1, 2))),
            MachineBlock(1, (), MachineTerminator("return")),
            MachineBlock(2, (), MachineTerminator("return")),
        ), 1)
        verify_machine_function(fn)

    def test_rejects_register_outside_declared_range(self):
        fn = self.function((MachineInstruction(
            "const", (VirtualRegister(2), Immediate(1, "int"))),), count=2)
        with self.assertRaisesRegex(MachineIRError, "outside"):
            verify_machine_function(fn)

    def test_rejects_wrong_instruction_arity(self):
        fn = self.function((MachineInstruction("add", (VirtualRegister(0),)),))
        with self.assertRaisesRegex(MachineIRError, "expects 3"):
            verify_machine_function(fn)

    def test_rejects_non_memory_load_source(self):
        fn = self.function((MachineInstruction(
            "load", (VirtualRegister(0), VirtualRegister(1))),))
        with self.assertRaisesRegex(MachineIRError, "memory operand"):
            verify_machine_function(fn)

    def test_rejects_invalid_memory_scale(self):
        fn = self.function((MachineInstruction(
            "load", (VirtualRegister(0), MemoryOperand(index=VirtualRegister(1), scale=3))),))
        with self.assertRaisesRegex(MachineIRError, "scale"):
            verify_machine_function(fn)

    def test_rejects_non_boolean_branch(self):
        fn = MachineFunction("bad", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator(
                "branch", (VirtualRegister(0, "int"),), (1, 2))),
            MachineBlock(1, (), MachineTerminator("return")),
            MachineBlock(2, (), MachineTerminator("return")),
        ), 1)
        with self.assertRaisesRegex(MachineIRError, "boolean"):
            verify_machine_function(fn)

    def test_rejects_missing_branch_target(self):
        fn = self.function(terminator=MachineTerminator("jump", (), (9,)))
        with self.assertRaisesRegex(MachineIRError, "target 9"):
            verify_machine_function(fn)

    def test_rejects_duplicate_function_names(self):
        fn = self.function()
        with self.assertRaisesRegex(MachineIRError, "duplicate"):
            verify_machine_program((fn, fn))


if __name__ == "__main__":
    unittest.main()
