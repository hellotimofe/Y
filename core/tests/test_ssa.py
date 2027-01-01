import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir, LoweringError
from cfg import lower_to_cfg
from ssa import SSAPlan, plan_ssa, verify_ssa_plan


class SSATests(unittest.TestCase):
    def lower_entry(self, source):
        return lower_to_cfg(lower_to_ir(Parser(lex(source)).parse())).entry

    def test_straight_line_definitions_need_no_phi(self):
        fn = self.lower_entry("var x = 1; x = 2; print(x);")
        plan = plan_ssa(fn)
        self.assertEqual(plan.phi_nodes, {})
        self.assertEqual(plan.definition_blocks["x"], frozenset({fn.entry}))
        verify_ssa_plan(fn, plan)

    def test_branch_merge_places_phi_for_reassigned_variable(self):
        fn = self.lower_entry(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(x);"
        )
        plan = plan_ssa(fn)
        merge = next(b.id for b in fn.blocks
                     if len([p for p in plan.phi_nodes if p == b.id]) and
                     b.terminator.op == "return")
        self.assertIn("x", plan.phi_nodes[merge])
        verify_ssa_plan(fn, plan)

    def test_loop_places_phi_at_header_for_loop_carried_value(self):
        fn = self.lower_entry("var x = 0; while (x < 4) { x = x + 1; } print(x);")
        plan = plan_ssa(fn)
        header = next(b.id for b in fn.blocks
                      if b.terminator.op == "branch")
        self.assertIn("x", plan.phi_nodes[header])
        verify_ssa_plan(fn, plan)

    def test_parameters_are_definitions_at_entry(self):
        cfg = lower_to_cfg(lower_to_ir(Parser(lex(
            "fn inc(x: i32) -> i32 { x = x + 1; return x; }"
        )).parse()))
        fn = cfg.functions[0]
        plan = plan_ssa(fn)
        self.assertIn(fn.entry, plan.definition_blocks["x"])
        verify_ssa_plan(fn, plan)

    def test_verifier_rejects_incorrect_phi_plan(self):
        fn = self.lower_entry("var x = 0; if (true) { x = 1; } else { x = 2; }")
        with self.assertRaisesRegex(LoweringError, "phi placement"):
            verify_ssa_plan(fn, SSAPlan(
                definition_blocks=plan_ssa(fn).definition_blocks,
                phi_nodes={},
            ))


if __name__ == "__main__":
    unittest.main()
