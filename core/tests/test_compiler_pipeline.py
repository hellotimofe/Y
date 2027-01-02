import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from compiler import (YNativeCompileError, compile_function_to_nasm, compile_function_to_allocated_nasm)


class SourceToX86_64PipelineTests(unittest.TestCase):
    def test_compiles_typed_y_function_end_to_end(self):
        source = """
        fn add(a: i32, b: i32) -> i32 {
            let result = a + b;
            return result;
        }
        """
        asm = compile_function_to_nasm(source, "add")
        self.assertIn("global add", asm)
        self.assertIn("add rax, r11", asm)
        self.assertIn("ret", asm)

    def test_resolves_control_flow_phi_before_emission(self):
        source = """
        fn choose(x: i32) -> i32 {
            var result = 1;
            if (x > 0) {
                result = 2;
            }
            return result;
        }
        """
        asm = compile_function_to_nasm(source, "choose")
        self.assertIn("global choose", asm)
        self.assertIn("jnz .Lchoose_", asm)
        self.assertIn("ret", asm)


    def test_compiles_scalar_function_with_physical_registers(self):
        source = """
        fn fast_add(a: i32, b: i32) -> i32 {
            let result = a + b;
            return result;
        }
        """
        asm = compile_function_to_allocated_nasm(source, "fast_add")
        self.assertIn("global fast_add", asm)
        self.assertIn("add rax,", asm)
        self.assertNotIn("[rbp -", asm)
        self.assertIn("ret", asm)

    def test_reports_missing_function(self):
        with self.assertRaisesRegex(YNativeCompileError, "was not found"):
            compile_function_to_nasm("fn present() -> i32 { return 1; }", "missing")

    def test_compiles_native_string_return(self):
        source = 'fn greeting() -> str { return "hello"; }'
        assembly = compile_function_to_nasm(source, "greeting")
        self.assertIn(".Lgreeting_str_", assembly)
        self.assertIn("dq 5", assembly)


if __name__ == "__main__":
    unittest.main()
