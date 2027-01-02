import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
YCC = ROOT / "core" / "ycc.py"


@unittest.skipUnless(shutil.which("nasm") and shutil.which("ld"),
                     "NASM and GNU ld are required")
class YCommandLineCompilerTests(unittest.TestCase):
    def test_compiles_y_file_to_executable_and_runs_it(self):
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "hello.y"
            output = pathlib.Path(directory) / "hello"
            source.write_text(
                "fn twice(value: i32) -> i32 { return value * 2; }\n"
                "fn main() -> i32 { return twice(21); }\n",
                encoding="utf-8",
            )
            built = subprocess.run(
                [sys.executable, str(YCC), str(source), "-o", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(built.returncode, 0, msg=built.stderr)
            self.assertTrue(output.is_file())
            executed = subprocess.run([str(output)], check=False)
            self.assertEqual(executed.returncode, 42)

    def test_emit_asm_writes_nasm_without_linking(self):
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "program.y"
            output = pathlib.Path(directory) / "program.asm"
            source.write_text(
                "fn main() -> i32 { return 9; }", encoding="utf-8"
            )
            result = subprocess.run(
                [sys.executable, str(YCC), str(source), "--emit-asm",
                 "-o", str(output)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            assembly = output.read_text(encoding="utf-8")
            self.assertIn("global _start", assembly)
            self.assertIn("call main", assembly)

    def test_reports_missing_source_file(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = pathlib.Path(directory) / "missing.y"
            result = subprocess.run(
                [sys.executable, str(YCC), str(missing)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("ycc: error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
