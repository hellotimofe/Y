import unittest
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import compile_and_run, lex, Parser, YError
from typecheck import check_types

class CoreTests(unittest.TestCase):
    def test_arithmetic_and_precedence(self):
        self.assertEqual(compile_and_run('print(2 + 3 * 4);'), '14')
    def test_mutability(self):
        self.assertEqual(compile_and_run('var x = 2; x = x + 5; print(x);'), '7')
    def test_immutable_rejected(self):
        with self.assertRaisesRegex(YError, 'immutable'):
            compile_and_run('let x = 1; x = 2;')
    def test_functions_and_return(self):
        src='fn square(x) { return x * x; } print(square(9));'
        self.assertEqual(compile_and_run(src), '81')
    def test_if_else(self):
        self.assertEqual(compile_and_run('if (2 < 3) { print("yes"); } else { print("no"); }'), 'yes')
    def test_while(self):
        self.assertEqual(compile_and_run('var i = 0; while (i < 4) { print(i); i = i + 1; }'), '0123')
    def test_short_circuit(self):
        self.assertEqual(compile_and_run('let missing = true; print(false && missing); print(true || missing);'), 'falsetrue')
    def test_strings(self):
        self.assertEqual(compile_and_run('print("Y" + " language");'), 'Y language')
    def test_string_len_returns_utf8_byte_count(self):
        self.assertEqual(compile_and_run('print(len("Y")); print(len("é")); print(len("Aé"));'), '123')

    def test_string_len_counts_embedded_nul_utf8_bytes(self):
        self.assertEqual(compile_and_run('print(len("A\\\\0B"));'), '3')

    def test_string_len_rejects_non_string(self):
        with self.assertRaisesRegex(YError, "argument 1 of 'len'"):
            compile_and_run('len(42);')

    def test_string_len_rejects_wrong_arity(self):
        with self.assertRaisesRegex(YError, "len expects 1 arguments"):
            compile_and_run('len("a", "b");')

    def test_comments(self):
        self.assertEqual(compile_and_run('// hi\nprint(1); /* ok */'), '1')
    def test_division_by_zero(self):
        with self.assertRaisesRegex(YError, 'division by zero'):
            compile_and_run('print(3 / 0);')
    def test_arity(self):
        with self.assertRaisesRegex(YError, 'expects 1 arguments'):
            compile_and_run('fn f(x) { return x; } f();')
    def test_syntax_error(self):
        with self.assertRaises(YError):
            Parser(lex('let = 1;')).parse()

    def test_diagnostic_has_stable_code_and_caret(self):
        from ycore import format_diagnostic
        source = "let answer = 1;\nprint(answer)"
        with self.assertRaises(YError) as caught:
            Parser(lex(source)).parse()
        self.assertEqual(caught.exception.code, "Y0001")
        rendered = format_diagnostic(caught.exception, source, "example.y")
        self.assertIn("y[Y0001]:", rendered)
        self.assertIn("example.y:", rendered)
        self.assertIn("^", rendered)

    def test_semantic_diagnostic_has_stable_code(self):
        with self.assertRaises(YError) as caught:
            compile_and_run('let value: i32 = "wrong";')
        self.assertEqual(caught.exception.code, "Y2001")

    def test_ast_nodes_retain_start_tokens(self):
        tree = Parser(lex('let first = 1;\nlet second = first + 2;')).parse()
        self.assertEqual((tree.statements[0].token.line, tree.statements[0].token.column), (1, 1))
        self.assertEqual((tree.statements[1].token.line, tree.statements[1].token.column), (2, 1))
        self.assertEqual((tree.statements[1].value.token.line, tree.statements[1].value.token.column), (2, 14))

    def test_semantic_diagnostic_includes_source_location(self):
        from ycore import format_diagnostic
        source = 'let okay = 1;\nlet broken: i32 = "not an integer";'
        with self.assertRaises(YError) as caught:
            compile_and_run(source)
        self.assertEqual(caught.exception.code, "Y2001")
        self.assertIsNotNone(caught.exception.token)
        self.assertEqual(caught.exception.token.line, 2)
        rendered = format_diagnostic(caught.exception, source, "semantic.y")
        self.assertIn("semantic.y:2:", rendered)
        self.assertIn("^", rendered)


    def test_static_type_check_accepts_valid_program(self):
        self.assertEqual(compile_and_run('fn square(x) { return x * x; } print(square(9));'), '81')

    def test_static_type_check_rejects_bad_condition(self):
        with self.assertRaisesRegex(YError, 'if condition'):
            compile_and_run('if (1) { print("bad"); }')

    def test_static_type_check_rejects_assignment_type_change(self):
        with self.assertRaisesRegex(YError, 'assignment'):
            compile_and_run('var count = 1; count = "one";')

    def test_static_type_check_rejects_mixed_arithmetic(self):
        with self.assertRaisesRegex(YError, 'expected int'):
            compile_and_run('print(1 + "two");')

    def test_static_type_check_rejects_return_outside_function(self):
        with self.assertRaisesRegex(YError, 'return outside'):
            compile_and_run('return 1;')

    def test_static_type_check_rejects_break_outside_loop(self):
        with self.assertRaisesRegex(YError, 'break outside'):
            compile_and_run('break;')

    def test_static_type_check_rejects_inconsistent_returns(self):
        with self.assertRaisesRegex(YError, 'inconsistent types'):
            compile_and_run('fn choose(flag) { if (flag) { return 1; } else { return "one"; } }')

    def test_explicit_binding_type(self):
        self.assertEqual(compile_and_run('let answer: i32 = 42; print(answer);'), '42')

    def test_explicit_binding_type_rejects_mismatch(self):
        with self.assertRaisesRegex(YError, 'initializer'):
            compile_and_run('let answer: i32 = "forty-two";')

    def test_explicit_void_function_accepts_bare_return(self):
        self.assertEqual(
            compile_and_run('fn stop() -> void { return; } stop(); print("ok");'),
            'ok',
        )

    def test_unannotated_bare_return_infers_void(self):
        self.assertEqual(
            compile_and_run('fn stop() { return; } stop(); print("ok");'),
            'ok',
        )

    def test_typed_function_signature(self):
        self.assertEqual(compile_and_run('fn add(a: i32, b: i32) -> i32 { return a + b; } print(add(4, 5));'), '9')

    def test_typed_function_rejects_wrong_argument(self):
        with self.assertRaisesRegex(YError, 'argument 1'):
            compile_and_run('fn add(a: i32) -> i32 { return a; } add("4");')

    def test_typed_function_rejects_wrong_return(self):
        with self.assertRaisesRegex(YError, "return from 'count'"):
            compile_and_run('fn count() -> i32 { return "many"; }')


    def test_array_literal_and_index(self):
        self.assertEqual(compile_and_run('let values: i32[] = [3, 5, 8]; print(values[1]);'), '5')

    def test_array_element_mutation(self):
        self.assertEqual(compile_and_run('let values = [3, 5, 8]; values[1] = 7; print(values[1]);'), '7')

    def test_array_rejects_mixed_elements(self):
        with self.assertRaisesRegex(YError, 'consistent type'):
            compile_and_run('let values = [1, "two"];')

    def test_array_rejects_non_integer_index(self):
        with self.assertRaisesRegex(YError, 'array index'):
            compile_and_run('let values = [1, 2]; print(values["zero"]);')

    def test_array_rejects_wrong_element_assignment(self):
        with self.assertRaisesRegex(YError, 'element assignment'):
            compile_and_run('let values: i32[] = [1, 2]; values[0] = "zero";')

    def test_array_bounds_error(self):
        with self.assertRaisesRegex(YError, 'out of bounds'):
            compile_and_run('let values = [1]; print(values[2]);')

    def test_struct_literal_and_field_access(self):
        src='struct Point { x: i32, y: i32 } let p = Point { x: 4, y: 9 }; print(p.x); print(p.y);'
        self.assertEqual(compile_and_run(src), '49')

    def test_struct_field_mutation(self):
        src='struct Point { x: i32, y: i32 } let p = Point { x: 4, y: 9 }; p.x = 12; print(p.x);'
        self.assertEqual(compile_and_run(src), '12')

    def test_struct_rejects_missing_field(self):
        with self.assertRaisesRegex(YError, 'missing fields'):
            compile_and_run('struct Point { x: i32, y: i32 } let p = Point { x: 4 };')

    def test_struct_rejects_wrong_field_type(self):
        with self.assertRaisesRegex(YError, "field 'x'"):
            compile_and_run('struct Point { x: i32 } let p = Point { x: "bad" };')

    def test_struct_rejects_unknown_field(self):
        with self.assertRaisesRegex(YError, 'unknown fields'):
            compile_and_run('struct Point { x: i32 } let p = Point { x: 1, z: 2 };')

    def test_struct_rejects_unknown_field_access(self):
        with self.assertRaisesRegex(YError, "has no field 'z'"):
            compile_and_run('struct Point { x: i32 } let p = Point { x: 1 }; print(p.z);')

if __name__ == '__main__':
    unittest.main()
