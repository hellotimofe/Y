import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from ssa import convert_to_ssa
from optimizer import optimize_ssa, propagate_copies


class OptimizerTests(unittest.TestCase):
    def lower_ssa(self, source):
        cfg = lower_to_cfg(lower_to_ir(Parser(lex(source)).parse())).entry
        return cfg, convert_to_ssa(cfg)

    def test_folds_arithmetic_and_propagates_local_constant(self):
        cfg, ssa = self.lower_ssa("let x = 2 + 3; print(x);")
        optimized = optimize_ssa(ssa, cfg)
        block = optimized.blocks[0]
        initializer = block.instructions[0].exprs[0]
        self.assertEqual((initializer.op, initializer.value), ("const", 5))
        call = block.instructions[1].exprs[0]
        self.assertEqual(call.args[1].op, "const")
        self.assertEqual(call.args[1].value, 5)

    def test_folds_boolean_comparison_in_branch_condition(self):
        cfg, ssa = self.lower_ssa("if (2 < 3) { print(1); }")
        optimized = optimize_ssa(ssa, cfg)
        branch = next(block for block in optimized.blocks
                      if block.terminator.op == "branch")
        self.assertEqual(branch.terminator.operands[0].op, "const")
        self.assertIs(branch.terminator.operands[0].value, True)

    def test_propagates_same_constant_through_branch_phi(self):
        source = (
            "var x = 0; if (true) { x = 7; } else { x = 7; } print(x);"
        )
        cfg, ssa = self.lower_ssa(source)
        optimized = optimize_ssa(ssa, cfg)
        merge = next(block for block in optimized.blocks if block.phis)
        phi = merge.phis[0]
        self.assertEqual(phi.result.name, "x")
        call_block = next(block for block in optimized.blocks
                          if any(item.op == "eval" for item in block.instructions))
        call = next(item for item in call_block.instructions if item.op == "eval")
        self.assertEqual(call.exprs[0].args[1].op, "const")
        self.assertEqual(call.exprs[0].args[1].value, 7)

    def test_propagates_simple_ssa_copies(self):
        cfg, ssa = self.lower_ssa("var x = 4; let y = x; print(y);")
        optimized = propagate_copies(ssa, cfg)
        block = optimized.blocks[0]
        x_value = next(item.result for item in block.instructions
                       if item.result is not None and item.result.name == "x")
        call = next(item for item in block.instructions if item.op == "eval")
        self.assertEqual(call.exprs[0].args[1].value, x_value)

    def test_does_not_fold_division_or_divide_by_zero(self):
        cfg, ssa = self.lower_ssa("let x = 8 / 2; print(x);")
        optimized = optimize_ssa(ssa, cfg)
        expr = optimized.blocks[0].instructions[0].exprs[0]
        self.assertEqual(expr.op, "binary:/")

    def test_keeps_side_effecting_instructions(self):
        cfg, ssa = self.lower_ssa("print(2 + 3);")
        optimized = optimize_ssa(ssa, cfg)
        self.assertEqual(len(optimized.blocks[0].instructions), 1)
        self.assertEqual(optimized.blocks[0].instructions[0].op, "eval")


class DeadCodeEliminationTests(unittest.TestCase):
    def test_removes_dead_pure_definition_chain(self):
        from dce import eliminate_dead_code
        cfg, ssa = OptimizerTests().lower_ssa(
            "let a = 1 + 2; let b = a * 4; print(0);"
        )
        result = eliminate_dead_code(ssa, cfg)
        self.assertFalse(any(item.result is not None for block in result.blocks
                             for item in block.instructions))

    def test_keeps_value_used_by_output(self):
        from dce import eliminate_dead_code
        cfg, ssa = OptimizerTests().lower_ssa("let x = 6 * 7; print(x);")
        result = eliminate_dead_code(ssa, cfg)
        self.assertTrue(any(item.result is not None for block in result.blocks
                            for item in block.instructions))

    def test_preserves_side_effecting_calls(self):
        from dce import eliminate_dead_code
        cfg, ssa = OptimizerTests().lower_ssa("print(123);")
        result = eliminate_dead_code(ssa, cfg)
        self.assertTrue(any(item.op == "eval" for block in result.blocks
                            for item in block.instructions))

    def test_preserves_potentially_trapping_division(self):
        from dce import eliminate_dead_code
        cfg, ssa = OptimizerTests().lower_ssa(
            "let risky = 8 / 2; print(0);"
        )
        result = eliminate_dead_code(ssa, cfg)
        self.assertTrue(any(item.result is not None and item.exprs
                            and item.exprs[0].op == "binary:/"
                            for block in result.blocks for item in block.instructions))

    def test_removes_unused_phi_and_branch_assignments(self):
        from dce import eliminate_dead_code
        cfg, ssa = OptimizerTests().lower_ssa(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(9);"
        )
        result = eliminate_dead_code(ssa, cfg)
        self.assertFalse(any(block.phis for block in result.blocks))


class OptimizerPipelineTests(unittest.TestCase):
    def test_pipeline_folds_propagates_and_removes_dead_values(self):
        from optimizer import optimize_pipeline
        cfg, ssa = OptimizerTests().lower_ssa(
            "let unused = 100 + 200; let answer = 6 * 7; print(answer);"
        )
        result = optimize_pipeline(ssa, cfg)
        definitions = [item for block in result.blocks for item in block.instructions
                       if item.result is not None]
        self.assertEqual(len(definitions), 0)
        call = next(item for block in result.blocks for item in block.instructions
                    if item.op == "eval")
        self.assertEqual(call.exprs[0].args[1].op, "const")
        self.assertEqual(call.exprs[0].args[1].value, 42)


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
