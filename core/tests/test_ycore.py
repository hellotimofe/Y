import unittest
from ycore import compile_and_run, lex, Parser, YError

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
        self.assertEqual(compile_and_run('print(false && missing); print(true || missing);'), 'falsetrue')
    def test_strings(self):
        self.assertEqual(compile_and_run('print("Y" + " language");'), 'Y language')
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

if __name__ == '__main__':
    unittest.main()
