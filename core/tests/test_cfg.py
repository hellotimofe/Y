import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import IRBlock, IRProgram, IRStmt, IRExpr, LoweringError, lower_to_ir
from cfg import lower_to_cfg, verify_cfg, verify_cfg_function


class CFGTests(unittest.TestCase):
    def lower(self, source):
        return lower_to_cfg(lower_to_ir(Parser(lex(source)).parse()))

    def test_if_else_builds_branch_and_merge(self):
        cfg = self.lower("let x = 1; if (x == 1) { print(x); } else { print(0); }")
        blocks = cfg.entry.blocks
        self.assertTrue(any(b.terminator.op == "branch" for b in blocks))
        self.assertGreaterEqual(sum(b.terminator.op == "jump" for b in blocks), 2)
        verify_cfg(cfg)

    def test_loop_builds_back_edge_and_exit(self):
        cfg = self.lower("var i = 0; while (i < 3) { i = i + 1; }")
        terms = [b.terminator for b in cfg.entry.blocks]
        self.assertGreaterEqual(sum(t.op == "branch" for t in terms), 1)
        self.assertGreaterEqual(sum(t.op == "jump" for t in terms), 2)
        verify_cfg(cfg)

    def test_break_and_continue_target_loop_blocks(self):
        cfg = self.lower("var i = 0; while (i < 5) { i = i + 1; if (i == 2) { continue; } if (i == 4) { break; } }")
        targets = [target for b in cfg.entry.blocks for target in b.terminator.targets]
        self.assertTrue(targets)
        verify_cfg(cfg)

    def test_return_terminates_function(self):
        cfg = self.lower("fn answer() -> i32 { return 42; }")
        fn = cfg.functions[0]
        self.assertEqual(fn.blocks[fn.entry].terminator.op, "return")
        verify_cfg(cfg)

    def test_verifier_rejects_missing_target(self):
        from cfg import BasicBlock, CFGFunction, Terminator
        bad = CFGFunction("bad", (), "void", 0,
                          (BasicBlock(0, (), Terminator("jump", (), (9,))),))
        with self.assertRaisesRegex(LoweringError, "target 9 does not exist"):
            verify_cfg_function(bad)

    def test_verifier_rejects_non_boolean_branch(self):
        from cfg import BasicBlock, CFGFunction, Terminator
        bad = CFGFunction("bad", (), "void", 0, (
            BasicBlock(0, (), Terminator("branch", (IRExpr("const", "int", value=1),), (1, 2))),
            BasicBlock(1, (), Terminator("return")),
            BasicBlock(2, (), Terminator("return")),
        ))
        with self.assertRaisesRegex(LoweringError, "branch condition must be bool"):
            verify_cfg_function(bad)


if __name__ == "__main__":
    unittest.main()
