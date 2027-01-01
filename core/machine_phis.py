"""Resolve machine phi nodes into edge-specific parallel copies."""
from __future__ import annotations

from dataclasses import replace

from machine_ir import (
    MachineBlock, MachineFunction, MachineInstruction, MachineIRError,
    MachineTerminator, VirtualRegister, verify_machine_function,
)


def _schedule_parallel_copies(assignments, fresh):
    """Return a safe sequential copy schedule, breaking cycles with a temp."""
    pending = [(dst, src) for dst, src in assignments if dst != src]
    result = []
    while pending:
        sources = {src for _, src in pending}
        ready = next((index for index, (dst, _) in enumerate(pending)
                      if dst not in sources), None)
        if ready is not None:
            result.append(pending.pop(ready))
            continue

        # Every remaining destination is also a source: a cycle exists.
        dst, src = pending[0]
        temporary = fresh(src.type_name)
        result.append((temporary, src))
        pending = [(target, temporary if value == src else value)
                   for target, value in pending]
    return tuple(MachineInstruction("copy", (dst, src)) for dst, src in result)


def resolve_machine_phis(function: MachineFunction) -> MachineFunction:
    """Remove all phis, placing parallel copies on their incoming CFG edges.

    Critical edges are split so copies execute only on the edge that supplies
    the corresponding phi input. Cyclic copy groups use a fresh virtual register.
    """
    verify_machine_function(function)
    blocks = {block.id: block for block in function.blocks}
    predecessors = {block_id: set() for block_id in blocks}
    successors = {block_id: set(block.terminator.targets) for block_id, block in blocks.items()}
    for source, targets in successors.items():
        for target in targets:
            predecessors[target].add(source)

    next_register = function.virtual_register_count

    def fresh(type_name):
        nonlocal next_register
        value = VirtualRegister(next_register, type_name)
        next_register += 1
        return value

    edge_copies = {}
    for block in function.blocks:
        for phi in block.phis:
            if set(pred for pred, _ in phi.incoming) != predecessors[block.id]:
                raise MachineIRError(
                    f"phi in block {block.id} does not cover its actual predecessors",
                    phi.token,
                )
            for predecessor, source_reg in phi.incoming:
                edge_copies.setdefault((predecessor, block.id), []).append(
                    (phi.result, source_reg)
                )

    new_blocks = dict(blocks)
    next_block = max(blocks) + 1
    for (predecessor, target), assignments in sorted(edge_copies.items()):
        copies = _schedule_parallel_copies(assignments, fresh)
        if not copies:
            continue
        pred_block = new_blocks[predecessor]
        term = pred_block.terminator
        if len(successors[predecessor]) == 1:
            new_blocks[predecessor] = replace(
                pred_block,
                instructions=pred_block.instructions + copies,
            )
        else:
            # Split a critical edge (or any multi-successor predecessor edge).
            split_id = next_block
            next_block += 1
            split = MachineBlock(
                split_id, copies, MachineTerminator("jump", (), (target,))
            )
            new_blocks[split_id] = split
            new_targets = tuple(split_id if item == target else item
                                for item in term.targets)
            new_blocks[predecessor] = replace(
                pred_block, terminator=replace(term, targets=new_targets)
            )

    result_blocks = tuple(
        replace(new_blocks[block.id], phis=())
        for block in function.blocks
    ) + tuple(new_blocks[key] for key in sorted(new_blocks) if key not in blocks)

    result = replace(
        function,
        blocks=result_blocks,
        virtual_register_count=next_register,
    )
    verify_machine_function(result)
    return result
