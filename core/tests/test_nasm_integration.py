import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from compiler import compile_function_to_nasm


@unittest.skipUnless(shutil.which("nasm") and shutil.which("ld"), "NASM and GNU ld are required")
class NASMAssemblyIntegrationTests(unittest.TestCase):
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
        complete_assembly = assembly + wrapper
        with tempfile.TemporaryDirectory() as directory:
            asm_path = pathlib.Path(directory) / "calculate.asm"
            obj_path = pathlib.Path(directory) / "calculate.o"
            exe_path = pathlib.Path(directory) / "calculate"
            asm_path.write_text(complete_assembly, encoding="utf-8")
            assembled = subprocess.run(
                ["nasm", "-f", "elf64", str(asm_path), "-o", str(obj_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                assembled.returncode, 0,
                msg=f"NASM rejected generated assembly:\n{assembled.stderr}\n{complete_assembly}",
            )
            self.assertTrue(obj_path.is_file())
            self.assertGreater(obj_path.stat().st_size, 0)

            linked = subprocess.run(
                ["ld", "-o", str(exe_path), str(obj_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                linked.returncode, 0,
                msg=f"GNU ld rejected generated object:\n{linked.stderr}",
            )
            executed = subprocess.run(
                [str(exe_path)], text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                executed.returncode, 0,
                msg="native Y function returned an unexpected result",
            )


if __name__ == "__main__":
    unittest.main()
