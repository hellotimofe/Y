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

    # Phi results are allocated when their own block is entered during dominator
    # tree traversal, so they are in scope for all dominated blocks.
    phi_results: dict[int, dict[str, SSAValue]] = {
        block_id: {} for block_id in plan.phi_nodes
    }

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
    """Validate SSA definitions, ordinary uses, phi edges, and dominance."""
    from ir import IRExpr

    if function.entry != source.entry:
        raise LoweringError("SSA entry block differs from source CFG", source.token)
    source_by_id = {block.id: block for block in source.blocks}
    blocks_by_id = {block.id: block for block in function.blocks}
    if set(blocks_by_id) != set(source_by_id):
        raise LoweringError("SSA block set differs from source CFG", source.token)

    analysis = analyze_cfg(source)
    # Each definition is recorded as (block ID, position). Parameters and phis
    # are available before ordinary instructions at their respective block.
    definitions: dict[SSAValue, tuple[int, int]] = {}

    def add_definition(value, block_id, position, token):
        if value in definitions:
            raise LoweringError("duplicate SSA definition", token)
        definitions[value] = (block_id, position)

    for value, _ in function.params:
        add_definition(value, function.entry, -2, source.token)

    for block in function.blocks:
        for phi in block.phis:
            add_definition(phi.result, block.id, -1, source.token)
        for index, instruction in enumerate(block.instructions):
            if instruction.result is not None:
                add_definition(instruction.result, block.id, index, instruction.token)

    def check_use(value, use_block, use_position, token):
        if not isinstance(value, SSAValue):
            return  # Global function/builtin symbol, not a local SSA value.
        definition = definitions.get(value)
        if definition is None:
            raise LoweringError("SSA use references an undefined value", token)
        def_block, def_position = definition
        if def_block == use_block:
            if def_position >= use_position:
                raise LoweringError("SSA value is used before its definition", token)
        elif def_block not in analysis.dominators.get(use_block, frozenset()):
            raise LoweringError("SSA definition does not dominate its use", token)

    def check_expr(expr, use_block, use_position):
        if not isinstance(expr, IRExpr):
            raise LoweringError("SSA instruction contains a non-IR expression")
        if expr.op == "name":
            if not isinstance(expr.value, (SSAValue, str)):
                raise LoweringError("SSA name use has an invalid symbol reference", expr.token)
            check_use(expr.value, use_block, use_position, expr.token)
        for child in expr.args:
            check_expr(child, use_block, use_position)

    for block in function.blocks:
        source_block = source_by_id[block.id]
        expected_preds = set(analysis.predecessors[block.id])
        for phi in block.phis:
            incoming = dict(phi.incoming)
            if len(incoming) != len(phi.incoming) or set(incoming) != expected_preds:
                raise LoweringError("SSA phi incoming edges do not match CFG predecessors", source.token)
            for predecessor, value in phi.incoming:
                # A phi operand is used on its incoming edge, at the end of
                # the predecessor, rather than at the start of the phi block.
                check_use(value, predecessor,
                          len(blocks_by_id[predecessor].instructions) + 1, source.token)

        for index, instruction in enumerate(block.instructions):
            for expr in instruction.exprs:
                check_expr(expr, block.id, index)
        for expr in block.terminator.operands:
            check_expr(expr, block.id, len(block.instructions) + 1)

        # The source and SSA CFG must retain identical control-flow shape.
        if block.terminator.op != source_block.terminator.op or block.terminator.targets != source_block.terminator.targets:
            raise LoweringError("SSA terminator differs from source CFG", source.token)
