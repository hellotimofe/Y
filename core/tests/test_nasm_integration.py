import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from compiler import compile_function_to_nasm


@unittest.skipUnless(shutil.which("nasm"), "NASM assembler is not installed")
class NASMAssemblyIntegrationTests(unittest.TestCase):
    def test_generated_y_function_assembles_as_elf64(self):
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
        with tempfile.TemporaryDirectory() as directory:
            asm_path = pathlib.Path(directory) / "calculate.asm"
            obj_path = pathlib.Path(directory) / "calculate.o"
            asm_path.write_text(assembly, encoding="utf-8")
            completed = subprocess.run(
                ["nasm", "-f", "elf64", str(asm_path), "-o", str(obj_path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(
                completed.returncode, 0,
                msg=f"NASM rejected generated assembly:\n{completed.stderr}\n{assembly}",
            )
            self.assertTrue(obj_path.is_file())
            self.assertGreater(obj_path.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
