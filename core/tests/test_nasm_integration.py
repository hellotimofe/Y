import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from compiler import (compile_function_to_nasm, compile_function_to_allocated_nasm,
                      compile_program_to_nasm, compile_executable_to_nasm, YNativeCompileError)
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineInstruction,
    MachineTerminator, MemoryOperand, VirtualRegister,
)
from machine_spills import insert_machine_spills
from x86_64 import emit_x86_64_nasm_allocated


@unittest.skipUnless(shutil.which("nasm") and shutil.which("ld"), "NASM and GNU ld are required")
class NASMAssemblyIntegrationTests(unittest.TestCase):
    def assemble_link_and_run(self, assembly, wrapper, expected=0, expected_stdout=""):
        complete_assembly = assembly + "\n" + wrapper
        with tempfile.TemporaryDirectory() as directory:
            asm_path = pathlib.Path(directory) / "program.asm"
            obj_path = pathlib.Path(directory) / "program.o"
            exe_path = pathlib.Path(directory) / "program"
            asm_path.write_text(complete_assembly, encoding="utf-8")
            assembled = subprocess.run(
                ["nasm", "-f", "elf64", str(asm_path), "-o", str(obj_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                assembled.returncode, 0,
                msg=f"NASM rejected generated assembly:\\n{assembled.stderr}\\n{complete_assembly}",
            )
            self.assertTrue(obj_path.is_file())
            self.assertGreater(obj_path.stat().st_size, 0)

            linked = subprocess.run(
                ["ld", "-o", str(exe_path), str(obj_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                linked.returncode, 0,
                msg=f"GNU ld rejected generated object:\\n{linked.stderr}",
            )
            executed = subprocess.run(
                [str(exe_path)], text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                executed.returncode, expected,
                msg=f"native Y program exited {executed.returncode}, expected {expected}\\nGenerated assembly:\\n{complete_assembly}",
            )
            self.assertEqual(executed.stdout, expected_stdout)

    def test_generated_y_function_assembles_links_and_executes(self):
        source = """
        fn calculate(a: i32, b: i32) -> i32 {
            var result = a * 3;
            if (b > 0) {
                result = result + b;
            }
            return result;
        }
        """
        assembly = compile_function_to_nasm(source, "calculate")
        wrapper = """
global _start
_start:
    mov edi, 7
    mov esi, 4
    call calculate
    cmp eax, 25
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 1
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)

    def test_loop_backedge_executes_with_correct_phi_values(self):
        source = """
        fn sum_to(n: i32) -> i32 {
            var i = 0;
            var total = 0;
            while (i < n) {
                total = total + i;
                i = i + 1;
            }
            return total;
        }
        """
        assembly = compile_function_to_nasm(source, "sum_to")
        wrapper = """
global _start
_start:
    mov edi, 10
    call sum_to
    cmp eax, 45
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 2
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)


    def test_allocated_y_function_assembles_links_and_executes(self):
        source = """
        fn allocated_calculate(a: i32, b: i32) -> i32 {
            let product = a * 3;
            let result = product + b;
            return result;
        }
        """
        assembly = compile_function_to_allocated_nasm(source, "allocated_calculate")
        wrapper = """
global _start
_start:
    mov edi, 7
    mov esi, 4
    call allocated_calculate
    cmp eax, 25
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 41
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)

    def test_allocated_emitter_materializes_spills_and_executes(self):
        left = VirtualRegister(0, "int")
        right = VirtualRegister(1, "int")
        result = VirtualRegister(2, "int")
        function = MachineFunction(
            name="allocated_spill_sum",
            params=(),
            return_type="int",
            entry=0,
            blocks=(MachineBlock(
                0,
                (
                    MachineInstruction("const", (left, Immediate(12, "int"))),
                    MachineInstruction("const", (right, Immediate(30, "int"))),
                    MachineInstruction("add", (result, left, right)),
                ),
                MachineTerminator("return", (result,)),
            ),),
            virtual_register_count=3,
        )
        spilled = insert_machine_spills(function, {left})
        assembly = emit_x86_64_nasm_allocated(spilled.function)
        wrapper = """
global _start
_start:
    call allocated_spill_sum
    cmp eax, 42
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 63
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)

    def test_allocated_register_indirect_memory_load_store_execute(self):
        pointer = VirtualRegister(0, "ptr")
        value = VirtualRegister(1, "int")
        loaded = VirtualRegister(2, "int")
        function = MachineFunction(
            name="allocated_memory_roundtrip",
            params=(pointer,),
            return_type="int",
            entry=0,
            blocks=(MachineBlock(
                0,
                (
                    MachineInstruction("const", (value, Immediate(77, "int"))),
                    MachineInstruction("store", (MemoryOperand(base=pointer), value)),
                    MachineInstruction("load", (loaded, MemoryOperand(base=pointer))),
                ),
                MachineTerminator("return", (loaded,)),
            ),),
            virtual_register_count=3,
        )
        assembly = emit_x86_64_nasm_allocated(function)
        wrapper = """
global _start
_start:
    sub rsp, 16
    lea rdi, [rsp]
    call allocated_memory_roundtrip
    add rsp, 16
    cmp eax, 77
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 61
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)

    def test_allocated_nested_direct_calls_execute(self):
        source = """
        fn allocated_add(a: i32, b: i32) -> i32 {
            return a + b;
        }
        fn allocated_compute(x: i32) -> i32 {
            let doubled = x * 2;
            let combined = allocated_add(doubled, 5);
            return combined + 1;
        }
        """
        add_asm = compile_function_to_allocated_nasm(source, "allocated_add")
        compute_asm = compile_function_to_allocated_nasm(source, "allocated_compute")
        wrapper = """
global _start
_start:
    mov edi, 10
    call allocated_compute
    cmp eax, 26
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 62
    syscall
"""
        self.assemble_link_and_run(add_asm + compute_asm, wrapper)

    def test_allocated_signed_division_and_remainder_execute(self):
        source = """
        fn allocated_quotient(a: i32, b: i32) -> i32 { return a / b; }
        fn allocated_remainder(a: i32, b: i32) -> i32 { return a % b; }
        """
        quotient = compile_function_to_allocated_nasm(source, "allocated_quotient")
        remainder = compile_function_to_allocated_nasm(source, "allocated_remainder")
        wrapper = """
global _start
_start:
    mov edi, -29
    mov esi, 5
    call allocated_quotient
    cmp eax, -6
    jne .quotient_failure
    mov edi, -29
    mov esi, 5
    call allocated_remainder
    cmp eax, 1
    jne .remainder_failure
    mov edi, 29
    mov esi, -5
    call allocated_quotient
    cmp eax, -6
    jne .quotient_failure
    mov edi, 29
    mov esi, -5
    call allocated_remainder
    cmp eax, -1
    jne .remainder_failure
    mov eax, 60
    xor edi, edi
    syscall
.quotient_failure:
    mov eax, 60
    mov edi, 51
    syscall
.remainder_failure:
    mov eax, 60
    mov edi, 52
    syscall
"""
        self.assemble_link_and_run(quotient + remainder, wrapper)

    def test_native_division_by_zero_exits_with_defined_status(self):
        source = """
        fn stack_divide(a: i32, b: i32) -> i32 { return a / b; }
        fn allocated_divide(a: i32, b: i32) -> i32 { return a / b; }
        """
        wrapper = """
global _start
_start:
    mov edi, 12
    xor esi, esi
    call stack_divide
    mov eax, 60
    xor edi, edi
    syscall
"""
        stack_assembly = compile_function_to_nasm(source, "stack_divide")
        self.assertIn("mov edi, 73", stack_assembly)
        self.assemble_link_and_run(stack_assembly, wrapper, expected=73)

        allocated_wrapper = wrapper.replace("stack_divide", "allocated_divide")
        allocated_assembly = compile_function_to_allocated_nasm(
            source, "allocated_divide"
        )
        self.assertIn("mov edi, 73", allocated_assembly)
        self.assemble_link_and_run(
            allocated_assembly, allocated_wrapper, expected=73
        )

    def test_native_signed_arithmetic_overflow_exits_with_status_72(self):
        source = """
        fn add_overflow(a: i64, b: i64) -> i32 { return a + b; }
        fn sub_overflow(a: i64, b: i64) -> i32 { return a - b; }
        fn mul_overflow(a: i64, b: i64) -> i32 { return a * b; }
        fn neg_overflow(a: i64) -> i32 { return -a; }
        """
        cases = [
            ("add_overflow", "    mov rdi, 9223372036854775807\n    mov rsi, 1\n"),
            ("sub_overflow", "    mov rdi, -9223372036854775808\n    mov rsi, 1\n"),
            ("mul_overflow", "    mov rdi, 9223372036854775807\n    mov rsi, 2\n"),
            ("neg_overflow", "    mov rdi, -9223372036854775808\n"),
        ]
        for compiler in (compile_function_to_nasm, compile_function_to_allocated_nasm):
            for name, arguments in cases:
                assembly = compiler(source, name)
                self.assertIn("jo .L", assembly)
                wrapper = (
                    "global _start\n_start:\n"
                    + arguments
                    + f"    call {name}\n"
                    + "    mov eax, 60\n    xor edi, edi\n    syscall\n"
                )
                with self.subTest(backend=compiler.__name__, function=name):
                    self.assemble_link_and_run(assembly, wrapper, expected=72)

    def test_signed_division_and_remainder_execute(self):
        source = """
        fn quotient(a: i32, b: i32) -> i32 { return a / b; }
        fn remainder(a: i32, b: i32) -> i32 { return a % b; }
        """
        quotient = compile_function_to_nasm(source, "quotient")
        remainder = compile_function_to_nasm(source, "remainder")
        wrapper = """
global _start
_start:
    mov edi, -29
    mov esi, 5
    call quotient
    cmp eax, -6
    jne .quotient_failure
    mov edi, -29
    mov esi, 5
    call remainder
    cmp eax, 1
    jne .remainder_failure

    mov edi, 29
    mov esi, -5
    call quotient
    cmp eax, -6
    jne .quotient_failure
    mov edi, 29
    mov esi, -5
    call remainder
    cmp eax, -1
    jne .remainder_failure

    mov edi, -29
    mov esi, -5
    call quotient
    cmp eax, 5
    jne .quotient_failure
    mov edi, -29
    mov esi, -5
    call remainder
    cmp eax, -4
    jne .remainder_failure

    mov edi, 29
    mov esi, 5
    call quotient
    cmp eax, 5
    jne .quotient_failure
    mov edi, 29
    mov esi, 5
    call remainder
    cmp eax, 4
    jne .remainder_failure

    mov eax, 60
    xor edi, edi
    syscall
.quotient_failure:
    mov eax, 60
    mov edi, 31
    syscall
.remainder_failure:
    mov eax, 60
    mov edi, 32
    syscall
"""
        self.assemble_link_and_run(quotient + remainder, wrapper)


    def test_whole_program_compiles_and_links_cross_function_calls(self):
        source = """
        fn twice(value: i32) -> i32 {
            return value * 2;
        }
        fn calculate(value: i32) -> i32 {
            return twice(value) + 2;
        }
        """
        assembly = compile_program_to_nasm(source)
        wrapper = """
global _start
_start:
    mov edi, 20
    call calculate
    cmp eax, 42
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 72
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)



    def test_native_print_writes_signed_integer_without_libc(self):
        source = """
        fn main() -> i32 {
            print(-2048);
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("mov eax, 1", assembly)  # Linux write syscall
        self.assertIn("cmp rax, -4", assembly)  # retry EINTR
        self.assertIn("jle .write_failed", assembly)  # reject zero/error writes
        self.assertIn("sub r9, rax", assembly)  # continue after partial writes
        self.assertNotIn("extern printf", assembly)
        self.assemble_link_and_run(assembly, "", expected=0, expected_stdout="-2048\n")

    def test_native_print_handles_zero_positive_and_repeated_calls(self):
        source = """
        fn main() -> i32 {
            print(0);
            print(42);
            print(-9);
            print(-9223372036854775808);
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="0\n42\n-9\n-9223372036854775808\n"
        )

    def test_native_print_writes_string_literal_without_libc(self):
        source = """
        fn main() -> i32 {
            print("Hello, Y!");
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("global print_string", assembly)
        self.assertIn("section .rodata", assembly)
        self.assertNotIn("extern printf", assembly)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="Hello, Y!\n"
        )

    def test_native_string_print_handles_large_payload_and_write_retries(self):
        payload = "x" * 70000
        source = (
            'fn main() -> i32 { print("' + payload + '"); return 0; }'
        )
        assembly = compile_executable_to_nasm(source)
        self.assertIn("cmp rax, -4", assembly)  # retry EINTR
        self.assertIn("jle .write_failed", assembly)  # reject zero/error writes
        self.assertIn("sub r9, rax", assembly)  # continue after partial writes
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout=payload + "\n"
        )

    def test_native_string_concatenation_reuses_and_grows_arenas(self):
        source = """
        fn append(value: str) -> str {
            return value + "x";
        }
        fn main() -> i32 {
            var value = "";
            var i = 0;
            while (i < 12000) {
                value = append(value);
                i = i + 1;
            }
            print(len(value));
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("y_string_arena_next", assembly)
        self.assertIn("y_string_arena_remaining", assembly)
        self.assertIn("mov esi, 65536", assembly)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="12000\n"
        )

    def test_native_string_concatenation_executes(self):
        source = """
        fn main() -> i32 {
            let greeting = "Hello, " + "Y!";
            let combined = greeting + " Runtime";
            print(combined);
            print("A" + "" + "B");
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("global y_string_concat", assembly)
        self.assertEqual(assembly.count("mov eax, 9"), 1)  # one arena mmap site
        self.assertIn("y_string_arena_next", assembly)
        self.assertIn("jc .failed", assembly)  # reject size arithmetic overflow
        self.assertIn("mov edi, 70", assembly)  # fail-fast allocation error exit
        self.assemble_link_and_run(
            assembly, "", expected=0,
            expected_stdout="Hello, Y! Runtime\nAB\n"
        )

    def test_native_print_rejects_multiple_arguments(self):
        source = """
        fn main() -> i32 {
            print(10, 20);
            return 0;
        }
        """
        with self.assertRaisesRegex(YNativeCompileError, "exactly one integer argument"):
            compile_executable_to_nasm(source)

    def test_linux_executable_entry_point_returns_y_main_status(self):
        source = """
        fn twice(value: i32) -> i32 { return value * 2; }
        fn main() -> i32 { return twice(21); }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("global _start", assembly)
        self.assertIn("call main", assembly)
        self.assemble_link_and_run(assembly, "", expected=42)

    def test_linux_executable_void_entry_point_exits_successfully(self):
        source = """
        fn main() -> void {}
        """
        assembly = compile_executable_to_nasm(source)
        self.assemble_link_and_run(assembly, "", expected=0)

    def test_linux_executable_rejects_parameterized_entry_point(self):
        source = """
        fn main(value: i32) -> i32 { return value; }
        """
        with self.assertRaisesRegex(YNativeCompileError, "must not take parameters"):
            compile_executable_to_nasm(source)

    def test_allocated_stack_passed_function_parameter_executes(self):
        source = """
        fn add_seventh(a: i32, b: i32, c: i32, d: i32,
                       e: i32, f: i32, g: i32) -> i32 {
            return a + g;
        }
        """
        assembly = compile_function_to_allocated_nasm(source, "add_seventh")
        wrapper = """
global _start
_start:
    mov edi, 35
    mov esi, 2
    mov edx, 3
    mov ecx, 4
    mov r8d, 5
    mov r9d, 6
    sub rsp, 16
    mov qword [rsp], 7
    call add_seventh
    add rsp, 16
    cmp eax, 42
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 71
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)



    def test_native_string_equality_and_inequality_execute(self):
        source = """
        fn main() -> i32 {
            let first = "Y";
            let same = "Y";
            let different = "N";
            if (first == same) {
                if (first != different) {
                    if (("Hello" + "Y") == "HelloY") {
                        print("string comparisons passed");
                        return 0;
                    }
                }
            }
            return 1;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("global y_string_equal", assembly)
        self.assemble_link_and_run(
            assembly, "", expected=0,
            expected_stdout="string comparisons passed\n"
        )

    def test_allocated_stack_passed_string_parameter(self):
        source = """
        fn choose_last(a: str, b: str, c: str, d: str,
                       e: str, f: str, g: str) -> str {
            return g;
        }
        """
        assembly = compile_function_to_allocated_nasm(source, "choose_last")
        wrapper = """
section .rodata
y_test_string: dq 1
    db 88, 0
section .text
global _start
_start:
    lea rax, [rel y_test_string]
    mov rdi, rax
    mov rsi, rax
    mov rdx, rax
    mov rcx, rax
    mov r8, rax
    mov r9, rax
    sub rsp, 16
    mov [rsp], rax
    call choose_last
    add rsp, 16
    lea rdx, [rel y_test_string]
    cmp rax, rdx
    jne .failure
    mov eax, 60
    xor edi, edi
    syscall
.failure:
    mov eax, 60
    mov edi, 81
    syscall
"""
        self.assemble_link_and_run(assembly, wrapper)

    def test_allocated_native_strings_support_descriptors_and_function_abi(self):
        source = """
        fn identity(value: str) -> str {
            return value;
        }
        fn main() -> i32 {
            let value = identity("A\\0B");
            let combined = value + "é";
            print(len(combined));
            print(combined);
            if (value == "A\\0B") {
                return 0;
            }
            return 1;
        }
        """
        assembly = compile_executable_to_nasm(source, allocated=True)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="5\nA\0Bé\n"
        )

    def test_native_string_function_arguments_and_returns(self):
        source = """
        fn identity(value: str) -> str {
            return value;
        }
        fn decorate(value: str) -> str {
            return "prefix:" + identity(value);
        }
        fn main() -> i32 {
            let result = decorate("A\\0B");
            print(len(result));
            print(result);
            if (result == "prefix:A\\0B") {
                return 0;
            }
            return 1;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="10\nprefix:A\0B\n"
        )

    def test_native_strings_preserve_embedded_nul_bytes(self):
        source = """
        fn main() -> i32 {
            let value = "A\\0B";
            print(len(value));
            print(len(value + "é"));
            print(value);
            if (value == "A\\0B") {
                return 0;
            }
            return 1;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="3\n5\nA\0B\n"
        )

    def test_native_string_length_returns_utf8_byte_count(self):
        source = """
        fn main() -> i32 {
            print(len("Y"));
            print(len("é"));
            print(len("A" + "é"));
            print(len(""));
            return 0;
        }
        """
        assembly = compile_executable_to_nasm(source)
        self.assertIn("global y_string_length", assembly)
        self.assemble_link_and_run(
            assembly, "", expected=0, expected_stdout="1\n2\n3\n0\n"
        )



if __name__ == "__main__":
    unittest.main()
