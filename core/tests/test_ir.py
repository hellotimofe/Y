import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import IRBlock, IRExpr, IRProgram, LoweringError, lower_to_ir, verify_ir


class IRTests(unittest.TestCase):
    def lower(self, source):
        return lower_to_ir(Parser(lex(source)).parse())

    def test_lowers_typed_scalar_function_and_call(self):
        ir = self.lower(
            "fn add(a: i32, b: i32) -> i32 { return a + b; } "
            "let answer: i32 = add(2, 3); print(answer);"
        )
        self.assertEqual(len(ir.functions), 1)
        self.assertEqual(ir.functions[0].name, "add")
        self.assertEqual(ir.functions[0].params, (("a", "int"), ("b", "int")))
        self.assertEqual(ir.functions[0].return_type, "int")
        self.assertEqual(ir.body.statements[0].op, "let")
        verify_ir(ir)

    def test_lowers_structured_control_flow(self):
        ir = self.lower("var i = 0; while (i < 3) { if (i == 1) { break; } i = i + 1; }")
        loop = ir.body.statements[1]
        self.assertEqual(loop.op, "while")
        self.assertEqual(loop.blocks[0].statements[0].op, "if")
        verify_ir(ir)

    def test_rejects_array_lowering_until_abi_is_defined(self):
        with self.assertRaisesRegex(LoweringError, "arrays and structs"):
            self.lower("let values: i32[] = [1, 2];")

    def test_verifier_rejects_bad_instruction_shape(self):
        bad = IRProgram((), IRBlock((__import__("ir").IRStmt("let"),)))
        with self.assertRaisesRegex(LoweringError, "let requires"):
            verify_ir(bad)

    def test_verifier_rejects_break_outside_loop(self):
        from ir import IRStmt
        bad = IRProgram((), IRBlock((IRStmt("break"),)))
        with self.assertRaisesRegex(LoweringError, "break outside"):
            verify_ir(bad)

    def test_verifier_rejects_non_boolean_branch_condition(self):
        from ir import IRStmt
        bad = IRProgram((), IRBlock((
            IRStmt("if", (IRExpr("const", "int", value=1),),
                   (IRBlock(()), IRBlock(()))),
        )))
        with self.assertRaisesRegex(LoweringError, "condition must be bool"):
            verify_ir(bad)


if __name__ == "__main__":
    unittest.main()
