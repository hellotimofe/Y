"""Conservative dead-code elimination for scalar SSA."""
from __future__ import annotations

from dataclasses import replace

from cfg import CFGFunction
from cfg_analysis import analyze_cfg
from ir import IRExpr, LoweringError
from liveness import analyze_liveness, _expression_uses
from ssa import SSAFunction, SSAValue, verify_ssa_function


def _is_discardable(expr: IRExpr) -> bool:
    """Only discard expressions whose evaluation is pure and non-trapping."""
    if expr.op in {"const", "name", "neg", "not"}:
        return all(_is_discardable(child) for child in expr.args)
    if expr.op.startswith("binary:"):
        operator = expr.op.removeprefix("binary:")
        # Division/modulo and calls may trap or have effects; retain them.
        if operator not in {"+", "-", "*", "==", "!=", "<", "<=", ">", ">=", "&&", "||"}:
            return False
        return all(_is_discardable(child) for child in expr.args)
    return False


def eliminate_dead_code(function: SSAFunction, source: CFGFunction) -> SSAFunction:
    """Remove unused pure scalar definitions, iterating to expose dead chains.

    Calls/eval instructions, terminators, and potentially trapping expressions
    are never removed. Phi nodes are removed only when their result has no use.
    """
    verify_ssa_function(source, function)
    current = function
    reachable = analyze_cfg(source).reachable
    while True:
        live = analyze_liveness(source, current)
        changed = False
        new_blocks = []

        for block in current.blocks:
            if block.id not in reachable:
                # Unreachable blocks are preserved verbatim; they are outside
                # the executable data-flow domain of this prototype.
                new_blocks.append(block)
                continue

            needed = set(live.live_out[block.id])
            for expr in block.terminator.operands:
                needed.update(_expression_uses(expr))

            kept_reversed = []
            for instruction in reversed(block.instructions):
                result = instruction.result
                removable_kind = instruction.op in {"let", "store"} and result is not None
                pure = all(_is_discardable(expr) for expr in instruction.exprs)
                if removable_kind and pure and result not in needed:
                    changed = True
                    continue
                kept_reversed.append(instruction)
                if result is not None:
                    needed.discard(result)
                for expr in instruction.exprs:
                    needed.update(_expression_uses(expr))

            kept_instructions = tuple(reversed(kept_reversed))
            kept_phis = []
            for phi in block.phis:
                if phi.result not in needed:
                    changed = True
                    continue
                kept_phis.append(phi)
                needed.discard(phi.result)

            new_blocks.append(replace(
                block, phis=tuple(kept_phis), instructions=kept_instructions
            ))

        updated = replace(current, blocks=tuple(new_blocks))
        verify_ssa_function(source, updated)
        if not changed:
            return updated
        current = updated
