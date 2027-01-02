import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineInstruction, MemoryOperand,
    MachineTerminator, VirtualRegister,
)
from x86_64 import X64EmitError, emit_x86_64_nasm, emit_x86_64_nasm_allocated


class X86_64EmitterTests(unittest.TestCase):
    def test_emits_integer_arithmetic_and_return(self):
        a, b, result = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = MachineFunction("sum", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (a, Immediate(20, "int"))),
                MachineInstruction("const", (b, Immediate(22, "int"))),
                MachineInstruction("add", (result, a, b)),
            ), MachineTerminator("return", (result,))),
        ), 3)
        asm = emit_x86_64_nasm(fn)
        self.assertIn("global sum", asm)
        self.assertIn("add rax, r11", asm)
        self.assertIn("mov rsp, rbp", asm)
        self.assertIn("ret", asm)

    def test_emits_branch_labels(self):
        cond = VirtualRegister(0, "bool")
        fn = MachineFunction("choose", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("branch", (cond,), (1, 2))),
            MachineBlock(1, (), MachineTerminator("return")),
            MachineBlock(2, (), MachineTerminator("return")),
        ), 1)
        asm = emit_x86_64_nasm(fn)
        self.assertIn("jnz .Lchoose_1", asm)
        self.assertIn("jmp .Lchoose_2", asm)

    def test_emits_sysv_parameters_and_direct_call(self):
        param, result = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("caller", (param,), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("call", ("callee", result, param)),
            ), MachineTerminator("return", (result,))),
        ), 2)
        asm = emit_x86_64_nasm(fn)
        self.assertIn("movsxd rax, edi", asm)
        self.assertIn("mov [rbp - 8], rax", asm)
        self.assertIn("call callee", asm)
        self.assertIn("mov [rbp - 16], rax", asm)

    def test_emits_frame_relative_spill_load_store(self):
        value, pointer = VirtualRegister(0), VirtualRegister(1, "ptr")
        fn = MachineFunction("memory", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("load", (value, MemoryOperand(displacement=-8))),
                MachineInstruction("store", (MemoryOperand(base=pointer), value)),
            ), MachineTerminator("return", (value,))),
        ), 2)
        asm = emit_x86_64_nasm(fn)
        self.assertIn("mov rax, [rbp - 24]", asm)
        self.assertIn("mov [r10], rax", asm)


    def test_allocated_emitter_uses_physical_registers(self):
        left, right, result = VirtualRegister(0), VirtualRegister(1), VirtualRegister(2)
        fn = MachineFunction("fast_sum", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (left, Immediate(12, "int"))),
                MachineInstruction("const", (right, Immediate(30, "int"))),
                MachineInstruction("add", (result, left, right)),
            ), MachineTerminator("return", (result,))),
        ), 3)
        asm = emit_x86_64_nasm_allocated(fn)
        self.assertIn("push rbx", asm)
        self.assertIn("add rax,", asm)
        self.assertIn("pop rbx", asm)
        self.assertNotIn("[rbp -", asm)

    def test_allocated_emitter_preserves_registers_and_aligns_calls(self):
        param, result = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("fast_call", (param,), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("call", ("callee", result, param)),
            ), MachineTerminator("return", (result,))),
        ), 2)
        asm = emit_x86_64_nasm_allocated(fn)
        self.assertIn("push rbx", asm)
        self.assertIn("sub rsp, 8", asm)
        self.assertIn("call callee", asm)
        self.assertIn("add rsp, 8", asm)
        self.assertIn("pop rbx", asm)

    def test_allocated_emitter_rejects_spills(self):
        values = tuple(VirtualRegister(i) for i in range(3))
        result = VirtualRegister(3)
        fn = MachineFunction("pressure_alloc", (), "int", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (values[0], Immediate(1, "int"))),
                MachineInstruction("const", (values[1], Immediate(2, "int"))),
                MachineInstruction("const", (values[2], Immediate(3, "int"))),
                MachineInstruction("add", (result, values[0], values[1])),
                MachineInstruction("add", (result, result, values[2])),
            ), MachineTerminator("return", (result,))),
        ), 4)
        with self.assertRaisesRegex(X64EmitError, "spill-free"):
            emit_x86_64_nasm_allocated(fn)

    def test_rejects_string_immediate(self):
        value = VirtualRegister(0, "string")
        fn = MachineFunction("text", (), "string", 0, (
            MachineBlock(0, (
                MachineInstruction("const", (value, Immediate("hello", "string"))),
            ), MachineTerminator("return", (value,))),
        ), 1)
        with self.assertRaises(X64EmitError):
            emit_x86_64_nasm(fn)

    def test_rejects_too_many_parameters(self):
        params = tuple(VirtualRegister(i) for i in range(7))
        fn = MachineFunction("many", params, "void", 0, (
            MachineBlock(0, (), MachineTerminator("return")),
        ), 7)
        with self.assertRaisesRegex(X64EmitError, "more than six"):
            emit_x86_64_nasm(fn)


if __name__ == "__main__":
    unittest.main()
