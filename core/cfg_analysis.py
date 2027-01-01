"""Control-flow graph analyses used by later SSA and optimization passes."""
from __future__ import annotations

from dataclasses import dataclass

from cfg import CFGFunction, verify_cfg_function
from ir import LoweringError


@dataclass(frozen=True)
class CFGAnalysis:
    predecessors: dict[int, tuple[int, ...]]
    successors: dict[int, tuple[int, ...]]
    reachable: frozenset[int]
    dominators: dict[int, frozenset[int]]
    immediate_dominators: dict[int, int | None]
    dominance_frontiers: dict[int, frozenset[int]]


def analyze_cfg(function: CFGFunction) -> CFGAnalysis:
    """Compute graph edges, reachability, dominators, idoms, and frontiers."""
    verify_cfg_function(function)
    ids = {block.id for block in function.blocks}
    predecessors = {block_id: set() for block_id in ids}
    successors = {block_id: set() for block_id in ids}

    for block in function.blocks:
        for target in block.terminator.targets:
            successors[block.id].add(target)
            predecessors[target].add(block.id)

    reachable = set()
    pending = [function.entry]
    while pending:
        current = pending.pop()
        if current in reachable:
            continue
        reachable.add(current)
        pending.extend(successors[current] - reachable)

    dominators = {}
    for block_id in ids:
        if block_id not in reachable:
            dominators[block_id] = set()
        elif block_id == function.entry:
            dominators[block_id] = {function.entry}
        else:
            dominators[block_id] = set(reachable)

    changed = True
    while changed:
        changed = False
        for block_id in reachable - {function.entry}:
            incoming = predecessors[block_id] & reachable
            if not incoming:
                raise LoweringError(
                    f"reachable block {block_id} has no reachable predecessor",
                    function.token,
                )
            common = set.intersection(*(dominators[p] for p in incoming))
            updated = common | {block_id}
            if updated != dominators[block_id]:
                dominators[block_id] = updated
                changed = True

    immediate_dominators: dict[int, int | None] = {function.entry: None}
    for block_id in reachable - {function.entry}:
        strict = dominators[block_id] - {block_id}
        candidates = [candidate for candidate in strict
                      if all(other == candidate or other in dominators[candidate]
                             for other in strict)]
        if len(candidates) != 1:
            raise LoweringError(
                f"could not determine immediate dominator for block {block_id}",
                function.token,
            )
        immediate_dominators[block_id] = candidates[0]

    frontiers = {block_id: set() for block_id in ids}
    for block_id in reachable:
        incoming = predecessors[block_id] & reachable
        if len(incoming) < 2:
            continue
        stop = immediate_dominators[block_id]
        for predecessor in incoming:
            runner = predecessor
            while runner is not None and runner != stop:
                frontiers[runner].add(block_id)
                runner = immediate_dominators[runner]

    return CFGAnalysis(
        predecessors={k: tuple(sorted(v)) for k, v in predecessors.items()},
        successors={k: tuple(sorted(v)) for k, v in successors.items()},
        reachable=frozenset(reachable),
        dominators={k: frozenset(v) for k, v in dominators.items()},
        immediate_dominators=immediate_dominators,
        dominance_frontiers={k: frozenset(v) for k, v in frontiers.items()},
    )
