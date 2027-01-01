import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from ssa import convert_to_ssa
from regalloc import allocate_registers


class RegisterAllocationTests(unittest.TestCase):
    def lower_ssa(self, source):
        cfg = lower_to_cfg(lower_to_ir(Parser(lex(source)).parse())).entry
        return cfg, convert_to_ssa(cfg)

    def assert_no_interference_shares_register(self, allocation):
        for value, neighbors in allocation.interference.items():
            if value not in allocation.registers:
                continue
            for neighbor in neighbors:
                if neighbor in allocation.registers:
                    self.assertNotEqual(allocation.registers[value],
                                        allocation.registers[neighbor])

    def test_assigns_registers_to_live_values(self):
        cfg, ssa = self.lower_ssa("let a = 10; let b = 20; print(a + b);")
        allocation = allocate_registers(cfg, ssa, register_count=4)
        self.assertTrue(allocation.registers)
        self.assertFalse(allocation.spills)
        self.assert_no_interference_shares_register(allocation)

    def test_reports_spills_when_register_budget_is_too_small(self):
        cfg, ssa = self.lower_ssa(
            "let a = 1; let b = 2; let c = 3; let d = 4; "
            "print(a + b + c + d);"
        )
        allocation = allocate_registers(cfg, ssa, register_count=1)
        self.assertTrue(allocation.spills)

    def test_branch_phi_values_are_accounted_for(self):
        cfg, ssa = self.lower_ssa(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(x);"
        )
        allocation = allocate_registers(cfg, ssa, register_count=3)
        self.assertTrue(allocation.interference)
        self.assert_no_interference_shares_register(allocation)

    def test_rejects_invalid_register_budget(self):
        cfg, ssa = self.lower_ssa("let x = 1; print(x);")
        with self.assertRaises(ValueError):
            allocate_registers(cfg, ssa, register_count=0)


if __name__ == "__main__":
    unittest.main()


    def test_assigns_aligned_non_overlapping_spill_slots(self):
        cfg, ssa = self.lower_ssa(
            "let a = 1; let b = 2; let c = 3; let d = 4; "
            "print(a + b + c + d);"
        )
        allocation = allocate_registers(cfg, ssa, register_count=1)
        from regalloc import layout_spills
        layout = layout_spills(allocation, stack_alignment=16)
        self.assertEqual(len(layout.slots), len(allocation.spills))
        self.assertEqual(layout.frame_size % 16, 0)
        ranges = []
        for slot in layout.slots:
            self.assertEqual(slot.offset % slot.alignment, 0)
            ranges.append((slot.offset - slot.size, slot.offset))
        for index, (start, end) in enumerate(ranges):
            for other_start, other_end in ranges[index + 1:]:
                self.assertTrue(end <= other_start or other_end <= start)

    def test_spill_layout_accepts_per_value_sizes(self):
        cfg, ssa = self.lower_ssa(
            "let a = 1; let b = 2; let c = 3; print(a + b + c);"
        )
        allocation = allocate_registers(cfg, ssa, register_count=1)
        from regalloc import layout_spills
        value = sorted(allocation.spills)[0]
        layout = layout_spills(allocation, {value: (4, 4)}, stack_alignment=16)
        slot = next(item for item in layout.slots if item.value == value)
        self.assertEqual((slot.size, slot.alignment), (4, 4))
        self.assertEqual(layout.frame_size % 16, 0)

    def test_rejects_invalid_spill_layout(self):
        cfg, ssa = self.lower_ssa("let a = 1; let b = 2; print(a + b);")
        allocation = allocate_registers(cfg, ssa, register_count=1)
        from regalloc import layout_spills
        with self.assertRaises(ValueError):
            layout_spills(allocation, stack_alignment=0)
