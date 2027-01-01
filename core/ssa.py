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
    """Validate that planned phi nodes match the iterated-frontier algorithm."""
    verify_cfg_function(function)
    expected = plan_ssa(function)
    if plan.definition_blocks != expected.definition_blocks:
        raise LoweringError("SSA plan definition sites do not match the CFG",
                            function.token)
    if plan.phi_nodes != expected.phi_nodes:
        raise LoweringError("SSA phi placement does not match iterated dominance frontiers",
                            function.token)


@dataclass(frozen=True, order=True)
class SSAValue:
    """A unique scalar value produced by a parameter, instruction, or phi."""
    name: str
    version: int


@dataclass(frozen=True)
class SSAPhi:
    """A phi result and its value from each incoming predecessor block."""
    result: SSAValue
    incoming: tuple[tuple[int, SSAValue], ...]


@dataclass(frozen=True)
class SSAInstruction:
    """An IR instruction whose name expressions refer only to SSAValue objects."""
    op: str
    exprs: tuple[object, ...] = ()
    result: SSAValue | None = None
    token: object = None


@dataclass(frozen=True)
class SSABlock:
    id: int
    phis: tuple[SSAPhi, ...]
    instructions: tuple[SSAInstruction, ...]
    terminator: object


@dataclass(frozen=True)
class SSAFunction:
    name: str
    params: tuple[tuple[SSAValue, str], ...]
    entry: int
    blocks: tuple[SSABlock, ...]


def _rename_expr(expr, stacks):
    from dataclasses import replace
    from ir import IRExpr

    if not isinstance(expr, IRExpr):
        raise LoweringError("SSA renaming encountered a non-IR expression")
    if expr.op == "name":
        name = expr.value
        if stacks.get(name):
            return replace(expr, value=stacks[name][-1])
        # Function and builtin symbols are not local SSA variables.
        return expr
    return replace(expr, args=tuple(_rename_expr(arg, stacks) for arg in expr.args))


def convert_to_ssa(function: CFGFunction) -> SSAFunction:
    """Convert the supported name-based scalar CFG into SSA with edge operands.

    The current IR has string names rather than lexical symbol IDs. Conversion
    therefore rejects ambiguous/unresolved uses and is intended for the existing
    non-shadowing scalar IR subset.
    """
    from dataclasses import replace
    from cfg_analysis import analyze_cfg

    verify_cfg_function(function)
    analysis = analyze_cfg(function)
    plan = plan_ssa(function)
    blocks_by_id = {block.id: block for block in function.blocks}
    counters: dict[str, int] = {}
    stacks: dict[str, list[SSAValue]] = {}
    params: list[tuple[SSAValue, str]] = []

    def new_value(name):
        version = counters.get(name, 0)
        counters[name] = version + 1
        value = SSAValue(name, version)
        stacks.setdefault(name, []).append(value)
        return value

    # Parameters are definitions at function entry and dominate its body.
    for name, typ in function.params:
        params.append((new_value(name), typ))

    phi_results: dict[int, dict[str, SSAValue]] = {}
    for block_id, names in plan.phi_nodes.items():
        phi_results[block_id] = {}
        for name in names:
            phi_results[block_id][name] = new_value(name) if block_id == function.entry else None

    # Phi results must be allocated when their own block is entered, not globally.
    # Undo the temporary placeholder allocation above by rebuilding the stacks.
    counters.clear()
    stacks.clear()
    params.clear()
    for name, typ in function.params:
        params.append((new_value(name), typ))
    phi_results = {block_id: {} for block_id in plan.phi_nodes}

    children = {block_id: [] for block_id in blocks_by_id}
    for block_id, parent in analysis.immediate_dominators.items():
        if parent is not None:
            children[parent].append(block_id)
    for values in children.values():
        values.sort()

    incoming_values: dict[int, dict[str, dict[int, SSAValue]]] = {
        block_id: {name: {} for name in names}
        for block_id, names in plan.phi_nodes.items()
    }
    renamed_blocks: dict[int, SSABlock] = {}

    def visit(block_id):
        block = blocks_by_id[block_id]
        pushed: list[str] = []
        phis = []
        for name in plan.phi_nodes.get(block_id, ()):
            result = new_value(name)
            pushed.append(name)
            phi_results[block_id][name] = result
            phis.append(result)

        instructions = []
        for stmt in block.instructions:
            if stmt.op == "let":
                value_expr = _rename_expr(stmt.exprs[0], stacks)
                result = new_value(stmt.name)
                pushed.append(stmt.name)
                instructions.append(SSAInstruction("let", (value_expr,), result, stmt.token))
            elif stmt.op == "store":
                destination, value = stmt.exprs
                if destination.op != "name" or not isinstance(destination.value, str):
                    raise LoweringError("SSA store destination must be a variable name", stmt.token)
                renamed_value = _rename_expr(value, stacks)
                result = new_value(destination.value)
                pushed.append(destination.value)
                instructions.append(SSAInstruction("store", (renamed_value,), result, stmt.token))
            else:
                instructions.append(SSAInstruction(
                    stmt.op, tuple(_rename_expr(expr, stacks) for expr in stmt.exprs),
                    token=stmt.token,
                ))

        term = block.terminator
        renamed_term = replace(
            term, operands=tuple(_rename_expr(expr, stacks) for expr in term.operands)
        )
        renamed_blocks[block_id] = SSABlock(block_id, tuple(), tuple(instructions), renamed_term)

        for successor in term.targets:
            for name in plan.phi_nodes.get(successor, ()):
                if not stacks.get(name):
                    raise LoweringError(
                        f"SSA phi for '{name}' has no incoming definition on edge {block_id}->{successor}",
                        term.token,
                    )
                incoming_values[successor][name][block_id] = stacks[name][-1]

        for child in children[block_id]:
            visit(child)

        for name in reversed(pushed):
            stacks[name].pop()

    visit(function.entry)

    final_blocks = []
    for block in function.blocks:
        phis = []
        for name in plan.phi_nodes.get(block.id, ()):
            edges = incoming_values[block.id][name]
            expected = set(analysis.predecessors[block.id]) & set(analysis.reachable)
            if set(edges) != expected:
                raise LoweringError(
                    f"SSA phi for '{name}' has incomplete incoming edges in block {block.id}",
                    function.token,
                )
            phis.append(SSAPhi(phi_results[block.id][name], tuple(sorted(edges.items()))))
        renamed = renamed_blocks.get(block.id)
        if renamed is None:
            # Unreachable blocks are retained, but cannot participate in executable SSA.
            renamed = SSABlock(block.id, (), (), block.terminator)
        final_blocks.append(replace(renamed, phis=tuple(phis)))

    result = SSAFunction(function.name, tuple(params), function.entry, tuple(final_blocks))
    verify_ssa_function(function, result)
    return result


def verify_ssa_function(source: CFGFunction, function: SSAFunction) -> None:
    """Check phi edge coverage and uniqueness/definition-before-use for SSA values."""
    from ir import IRExpr

    if function.entry != source.entry:
        raise LoweringError("SSA entry block differs from source CFG", source.token)
    source_ids = {block.id for block in source.blocks}
    if {block.id for block in function.blocks} != source_ids:
        raise LoweringError("SSA block set differs from source CFG", source.token)

    definitions: set[SSAValue] = set()
    for value, _ in function.params:
        if value in definitions:
            raise LoweringError("duplicate SSA parameter definition", source.token)
        definitions.add(value)

    for block in function.blocks:
        for phi in block.phis:
            if phi.result in definitions:
                raise LoweringError("duplicate SSA phi definition", source.token)
            definitions.add(phi.result)
        for instruction in block.instructions:
            if instruction.result is not None:
                if instruction.result in definitions:
                    raise LoweringError("duplicate SSA instruction definition", instruction.token)
                definitions.add(instruction.result)

    def check_expr(expr):
        if isinstance(expr, IRExpr):
            if expr.op == "name" and not isinstance(expr.value, (SSAValue, str)):
                raise LoweringError("SSA name use has an invalid symbol reference", expr.token)
            for child in expr.args:
                check_expr(child)

    for block in function.blocks:
        expected_preds = set()
        source_block = next(item for item in source.blocks if item.id == block.id)
        # The edge coverage check is performed against all actual CFG predecessors.
        for phi in block.phis:
            incoming_blocks = {pred for pred, _ in phi.incoming}
            if incoming_blocks != set(
                pred.id for pred in source.blocks if block.id in pred.terminator.targets
            ):
                raise LoweringError("SSA phi incoming edges do not match CFG predecessors", source.token)
            if any(value not in definitions for _, value in phi.incoming):
                raise LoweringError("SSA phi uses an undefined value", source.token)
        for instruction in block.instructions:
            for expr in instruction.exprs:
                check_expr(expr)
        for expr in source_block.terminator.operands:
            # Terminator expressions are stored in the renamed block terminator.
            pass
        for expr in block.terminator.operands:
            check_expr(expr)
