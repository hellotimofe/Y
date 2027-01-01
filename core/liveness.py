"""SSA liveness analysis with edge-sensitive phi operands.

Phi inputs are uses on predecessor edges, not uses in the successor block.
Unreachable blocks are represented with empty live sets.
"""
from __future__ import annotations

from dataclasses import dataclass

from cfg import CFGFunction
from cfg_analysis import analyze_cfg
from ir import IRExpr, LoweringError
from ssa import SSAFunction, SSAValue, verify_ssa_function


@dataclass(frozen=True)
class Liveness:
    live_in: dict[int, frozenset[SSAValue]]
    live_out: dict[int, frozenset[SSAValue]]
    use: dict[int, frozenset[SSAValue]]
    definitions: dict[int, frozenset[SSAValue]]
    phi_definitions: dict[int, frozenset[SSAValue]]
    edge_uses: dict[tuple[int, int], frozenset[SSAValue]]


def _expression_uses(expr: IRExpr) -> set[SSAValue]:
    if not isinstance(expr, IRExpr):
        raise LoweringError("liveness encountered a non-IR expression")
    result: set[SSAValue] = set()
    if expr.op == "name" and isinstance(expr.value, SSAValue):
        result.add(expr.value)
    for child in expr.args:
        result.update(_expression_uses(child))
    return result


def analyze_liveness(source: CFGFunction, function: SSAFunction) -> Liveness:
    """Compute classic backwards liveness, treating phi operands as edge uses."""
    verify_ssa_function(source, function)
    graph = analyze_cfg(source)
    blocks = {block.id: block for block in function.blocks}
    uses: dict[int, frozenset[SSAValue]] = {}
    defs: dict[int, frozenset[SSAValue]] = {}
    phi_defs: dict[int, frozenset[SSAValue]] = {}
    edge_uses_mut: dict[tuple[int, int], set[SSAValue]] = {}

    for block_id, block in blocks.items():
        if block_id not in graph.reachable:
            uses[block_id] = frozenset()
            defs[block_id] = frozenset()
            phi_defs[block_id] = frozenset()
            continue
        defined = {phi.result for phi in block.phis}
        phi_defs[block_id] = frozenset(defined)
        used: set[SSAValue] = set()
        for phi in block.phis:
            for predecessor, value in phi.incoming:
                edge_uses_mut.setdefault((predecessor, block_id), set()).add(value)
        for instruction in block.instructions:
            for expr in instruction.exprs:
                used.update(_expression_uses(expr) - defined)
            if instruction.result is not None:
                defined.add(instruction.result)
        for expr in block.terminator.operands:
            used.update(_expression_uses(expr) - defined)
        uses[block_id] = frozenset(used)
        defs[block_id] = frozenset(defined)

    live_in = {block_id: set() for block_id in blocks}
    live_out = {block_id: set() for block_id in blocks}
    edge_uses = {edge: frozenset(values) for edge, values in edge_uses_mut.items()}

    changed = True
    while changed:
        changed = False
        for block_id in reversed(sorted(graph.reachable)):
            outgoing: set[SSAValue] = set()
            for successor in graph.successors[block_id]:
                if successor not in graph.reachable:
                    continue
                outgoing.update(live_in[successor] - set(phi_defs[successor]))
                outgoing.update(edge_uses.get((block_id, successor), frozenset()))
            incoming = set(uses[block_id]) | (outgoing - set(defs[block_id]))
            if outgoing != live_out[block_id] or incoming != live_in[block_id]:
                live_out[block_id] = outgoing
                live_in[block_id] = incoming
                changed = True

    return Liveness(
        live_in={key: frozenset(value) for key, value in live_in.items()},
        live_out={key: frozenset(value) for key, value in live_out.items()},
        use=uses,
        definitions=defs,
        phi_definitions=phi_defs,
        edge_uses=edge_uses,
    )
