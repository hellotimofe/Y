"""SSA construction planning: variable definition sites and phi placement.

This module intentionally stops before renaming values. It computes the exact
iterated-dominance-frontier phi placement for the current name-based scalar IR.
Lexical symbol IDs and complete SSA renaming are a later milestone.
"""
from __future__ import annotations

from dataclasses import dataclass

from cfg import CFGFunction, verify_cfg_function
from cfg_analysis import analyze_cfg
from ir import LoweringError


@dataclass(frozen=True)
class SSAPlan:
    definition_blocks: dict[str, frozenset[int]]
    phi_nodes: dict[int, tuple[str, ...]]


def _definitions(function: CFGFunction) -> dict[str, set[int]]:
    result: dict[str, set[int]] = {}
    for name, _ in function.params:
        result.setdefault(name, set()).add(function.entry)

    for block in function.blocks:
        for stmt in block.instructions:
            if stmt.op == "let":
                result.setdefault(stmt.name, set()).add(block.id)
            elif stmt.op == "store":
                destination = stmt.exprs[0]
                if destination.op != "name" or not isinstance(destination.value, str):
                    raise LoweringError("SSA planning requires named scalar store destinations",
                                        stmt.token)
                result.setdefault(destination.value, set()).add(block.id)
    return result


def plan_ssa(function: CFGFunction) -> SSAPlan:
    """Place phi nodes using iterated dominance frontiers (Cytron algorithm)."""
    verify_cfg_function(function)
    analysis = analyze_cfg(function)
    definitions = _definitions(function)
    placed: dict[int, set[str]] = {block.id: set() for block in function.blocks}

    for variable in sorted(definitions):
        work = list(sorted(definitions[variable]))
        visited = set(work)
        while work:
            defining_block = work.pop()
            for frontier_block in sorted(analysis.dominance_frontiers[defining_block]):
                if frontier_block not in analysis.reachable:
                    continue
                if variable in placed[frontier_block]:
                    continue
                placed[frontier_block].add(variable)
                if frontier_block not in visited:
                    visited.add(frontier_block)
                    work.append(frontier_block)

    return SSAPlan(
        definition_blocks={name: frozenset(blocks)
                           for name, blocks in sorted(definitions.items())},
        phi_nodes={block_id: tuple(sorted(names))
                   for block_id, names in sorted(placed.items()) if names},
    )


def verify_ssa_plan(function: CFGFunction, plan: SSAPlan) -> None:
    """Validate that planned phi nodes are reachable and backed by definitions."""
    verify_cfg_function(function)
    analysis = analyze_cfg(function)
    known_blocks = {block.id for block in function.blocks}
    definitions = _definitions(function)
    if set(plan.definition_blocks) != set(definitions):
        raise LoweringError("SSA plan definition-variable set does not match CFG",
                            function.token)
    for name, blocks in plan.definition_blocks.items():
        if blocks != frozenset(definitions[name]):
            raise LoweringError(f"SSA definition sites for '{name}' are incorrect",
                                function.token)
    for block_id, names in plan.phi_nodes.items():
        if block_id not in known_blocks or block_id not in analysis.reachable:
            raise LoweringError("SSA phi node is placed in an invalid or unreachable block",
                                function.token)
        if len(names) != len(set(names)):
            raise LoweringError("SSA phi node list contains duplicate variables",
                                function.token)
        for name in names:
            if name not in definitions:
                raise LoweringError(f"SSA phi node references undefined variable '{name}'",
                                    function.token)
            if block_id not in analysis.dominance_frontiers_union:
                pass
