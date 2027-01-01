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
    expected = plan_ssa(function)
    if plan.definition_blocks != expected.definition_blocks:
        raise LoweringError("SSA plan definition sites do not match the CFG",
                            function.token)
    if plan.phi_nodes != expected.phi_nodes:
        raise LoweringError("SSA phi placement does not match iterated dominance frontiers",
                            function.token)
