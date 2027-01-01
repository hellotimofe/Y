import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from cfg_analysis import analyze_cfg


class CFGAnalysisTests(unittest.TestCase):
    def lower_entry(self, source):
        return lower_to_cfg(lower_to_ir(Parser(lex(source)).parse())).entry

    def test_dominators_for_if_merge(self):
        fn = self.lower_entry("if (true) { print(1); } else { print(2); }")
        analysis = analyze_cfg(fn)
        merge = next(
            block.id for block in fn.blocks
            if len(analysis.predecessors[block.id]) == 2
        )
        self.assertIn(fn.entry, analysis.dominators[merge])
        self.assertIn(merge, analysis.dominators[merge])
        self.assertEqual(len(analysis.predecessors[merge]), 2)

    def test_loop_header_dominates_loop_body(self):
        fn = self.lower_entry("var x = 0; while (x < 3) { x = x + 1; }")
        analysis = analyze_cfg(fn)
        branch = next(b for b in fn.blocks if b.terminator.op == "branch")
        body_id = branch.terminator.targets[0]
        self.assertIn(branch.id, analysis.dominators[body_id])

    def test_unreachable_merge_is_not_reachable_when_both_arms_return(self):
        cfg = lower_to_cfg(lower_to_ir(Parser(lex(
            "fn f(flag: bool) -> i32 { if (flag) { return 1; } else { return 2; } }"
        )).parse()))
        fn = cfg.functions[0]
        analysis = analyze_cfg(fn)
        self.assertLess(len(analysis.reachable), len(fn.blocks))
        for block in fn.blocks:
            if block.id not in analysis.reachable:
                self.assertEqual(analysis.dominators[block.id], frozenset())

    def test_if_merge_is_in_both_branch_dominance_frontiers(self):
        fn = self.lower_entry("if (true) { print(1); } else { print(2); }")
        analysis = analyze_cfg(fn)
        merge = next(b.id for b in fn.blocks
                     if len(analysis.predecessors[b.id]) == 2)
        left, right = analysis.predecessors[merge]
        self.assertIn(merge, analysis.dominance_frontiers[left])
        self.assertIn(merge, analysis.dominance_frontiers[right])
        self.assertEqual(analysis.immediate_dominators[merge], fn.entry)

    def test_loop_header_is_in_loop_body_dominance_frontier(self):
        fn = self.lower_entry("var x = 0; while (x < 3) { x = x + 1; }")
        analysis = analyze_cfg(fn)
        header = next(b.id for b in fn.blocks if b.terminator.op == "branch")
        body = fn.blocks[[b.id for b in fn.blocks].index(header)].terminator.targets[0]
        self.assertIn(header, analysis.dominance_frontiers[body])
        self.assertEqual(analysis.immediate_dominators[header], fn.entry)


if __name__ == "__main__":
    unittest.main()
