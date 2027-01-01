import pathlib
from dataclasses import replace
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir, LoweringError
from cfg import lower_to_cfg
from ssa import SSAPlan, plan_ssa, verify_ssa_plan, convert_to_ssa, SSAValue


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
            "fn inc(x: i32) -> i32 { return x; }"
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


    def test_ssa_conversion_versions_straight_line_assignments(self):
        fn = self.lower_entry("var x = 1; x = x + 1; print(x);")
        converted = convert_to_ssa(fn)
        entry = next(block for block in converted.blocks if block.id == converted.entry)
        x_results = [item.result for item in entry.instructions if item.result and item.result.name == "x"]
        self.assertEqual([value.version for value in x_results], [0, 1])
        use = entry.instructions[1].exprs[0].args[0]
        self.assertEqual(use.value, SSAValue("x", 0))

    def test_ssa_conversion_emits_branch_phi_with_edge_values(self):
        fn = self.lower_entry(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(x);"
        )
        converted = convert_to_ssa(fn)
        phi_blocks = [block for block in converted.blocks if block.phis]
        self.assertEqual(len(phi_blocks), 1)
        phi = phi_blocks[0].phis[0]
        self.assertEqual(phi.result.name, "x")
        self.assertEqual(len(phi.incoming), 2)
        self.assertEqual({value.name for _, value in phi.incoming}, {"x"})

    def test_ssa_conversion_emits_loop_carried_phi(self):
        fn = self.lower_entry("var x = 0; while (x < 3) { x = x + 1; } print(x);")
        converted = convert_to_ssa(fn)
        header = next(block for block in converted.blocks
                      if block.terminator.op == "branch")
        self.assertEqual(len(header.phis), 1)
        self.assertEqual(len(header.phis[0].incoming), 2)


    def test_ssa_verifier_rejects_use_before_definition(self):
        fn = self.lower_entry("var x = 1; x = x + 1; print(x);")
        converted = convert_to_ssa(fn)
        block = converted.blocks[0]
        reordered = replace(block, instructions=tuple(reversed(block.instructions)))
        malformed = replace(
            converted,
            blocks=tuple(reordered if item.id == block.id else item
                         for item in converted.blocks),
        )
        with self.assertRaisesRegex(LoweringError, "used before its definition"):
            from ssa import verify_ssa_function
            verify_ssa_function(fn, malformed)

    def test_ssa_verifier_rejects_undefined_phi_input(self):
        fn = self.lower_entry(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(x);"
        )
        converted = convert_to_ssa(fn)
        target = next(block for block in converted.blocks if block.phis)
        phi = target.phis[0]
        bad_phi = replace(
            phi,
            incoming=tuple((pred, SSAValue("x", 999)) for pred, _ in phi.incoming),
        )
        bad_block = replace(target, phis=(bad_phi,))
        malformed = replace(
            converted,
            blocks=tuple(bad_block if item.id == target.id else item
                         for item in converted.blocks),
        )
        with self.assertRaisesRegex(LoweringError, "undefined value"):
            from ssa import verify_ssa_function
            verify_ssa_function(fn, malformed)


if __name__ == "__main__":
    unittest.main()
