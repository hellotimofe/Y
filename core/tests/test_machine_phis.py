import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from machine_ir import (
    MachineBlock, MachineFunction, MachineInstruction, MachinePhi,
    MachineTerminator, VirtualRegister,
)
from machine_phis import resolve_machine_phis, _schedule_parallel_copies
from machine_ir import verify_machine_function


class MachinePhiResolutionTests(unittest.TestCase):
    def test_places_copy_on_single_successor_predecessor(self):
        left, merged = VirtualRegister(0), VirtualRegister(2)
        fn = MachineFunction("edge", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("jump", (), (1,))),
            MachineBlock(1, (), MachineTerminator("return"), (
                MachinePhi(merged, ((0, left),)),
            )),
        ), 3)
        result = resolve_machine_phis(fn)
        self.assertFalse(any(block.phis for block in result.blocks))
        self.assertEqual(result.blocks[0].instructions,
                         (MachineInstruction("copy", (merged, left)),))
        verify_machine_function(result)

    def test_splits_critical_edge_for_conditional_predecessor(self):
        cond, left, right, merged = (
            VirtualRegister(0, "bool"), VirtualRegister(1),
            VirtualRegister(2), VirtualRegister(3),
        )
        fn = MachineFunction("critical", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("branch", (cond,), (1, 2))),
            MachineBlock(1, (), MachineTerminator("return"), (
                MachinePhi(merged, ((0, left), (2, right))),
            )),
            MachineBlock(2, (), MachineTerminator("jump", (), (1,))),
        ), 4)
        result = resolve_machine_phis(fn)
        self.assertEqual(len(result.blocks), 4)
        entry = next(block for block in result.blocks if block.id == 0)
        split_id = entry.terminator.targets[0]
        split = next(block for block in result.blocks if block.id == split_id)
        self.assertEqual(split.instructions,
                         (MachineInstruction("copy", (merged, left)),))
        self.assertEqual(split.terminator.targets, (1,))
        verify_machine_function(result)

    def test_parallel_copy_cycle_uses_temporary(self):
        a, b = VirtualRegister(0), VirtualRegister(1)
        next_id = 2
        def fresh(type_name):
            nonlocal next_id
            value = VirtualRegister(next_id, type_name)
            next_id += 1
            return value
        copies = _schedule_parallel_copies(((a, b), (b, a)), fresh)
        self.assertEqual(len(copies), 3)
        self.assertEqual(copies[0].operands[0], VirtualRegister(2))
        self.assertEqual(copies[0].operands[1], b)
        self.assertEqual(copies[1].operands, (b, a))
        self.assertEqual(copies[2].operands, (a, VirtualRegister(2)))

    def test_drops_identity_copies(self):
        a = VirtualRegister(0)
        self.assertEqual(_schedule_parallel_copies(((a, a),), lambda _: None), ())

    def test_rejects_phi_with_missing_predecessor(self):
        a, merged = VirtualRegister(0), VirtualRegister(1)
        fn = MachineFunction("bad", (), "void", 0, (
            MachineBlock(0, (), MachineTerminator("jump", (), (1,))),
            MachineBlock(1, (), MachineTerminator("return"), (
                MachinePhi(merged, ()),
            )),
        ), 2)
        with self.assertRaisesRegex(Exception, "actual predecessors"):
            resolve_machine_phis(fn)


if __name__ == "__main__":
    unittest.main()
