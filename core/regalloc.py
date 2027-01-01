"""Conservative graph-colouring register allocation for scalar SSA.

The allocator is target-independent: physical register names are supplied later
by a target backend. Values that cannot be coloured within the requested budget
are reported as spills; this module does not yet insert spill loads/stores.
"""
from __future__ import annotations

from dataclasses import dataclass

from cfg import CFGFunction
from cfg_analysis import analyze_cfg
from liveness import analyze_liveness, _expression_uses
from ssa import SSAFunction, SSAValue, verify_ssa_function


@dataclass(frozen=True)
class RegisterAllocation:
    """Abstract register assignment and spill set for one SSA function."""

    registers: dict[SSAValue, int]
    spills: frozenset[SSAValue]
    interference: dict[SSAValue, frozenset[SSAValue]]
    register_count: int


def _add_clique(graph: dict[SSAValue, set[SSAValue]], values) -> None:
    ordered = sorted(set(values))
    for index, left in enumerate(ordered):
        for right in ordered[index + 1:]:
            graph[left].add(right)
            graph[right].add(left)


def allocate_registers(
    source: CFGFunction,
    function: SSAFunction,
    register_count: int = 8,
) -> RegisterAllocation:
    """Colour the SSA interference graph using deterministic greedy colouring.

    This first allocator uses a conservative graph built from liveness sets and
    instruction program points. Phi inputs are edge uses through liveness; phi
    results are definitions at block entry. Spills are identified, not yet
    materialized as stack slots or load/store instructions.
    """
    if not isinstance(register_count, int) or isinstance(register_count, bool) or register_count < 1:
        raise ValueError("register_count must be a positive integer")
    verify_ssa_function(source, function)
    live = analyze_liveness(source, function)

    graph: dict[SSAValue, set[SSAValue]] = {}
    for value, _ in function.params:
        graph.setdefault(value, set())
    for block in function.blocks:
        for phi in block.phis:
            graph.setdefault(phi.result, set())
        for instruction in block.instructions:
            if instruction.result is not None:
                graph.setdefault(instruction.result, set())
            for expr in instruction.exprs:
                for value in _expression_uses(expr):
                    graph.setdefault(value, set())
        for expr in block.terminator.operands:
            for value in _expression_uses(expr):
                graph.setdefault(value, set())

    reachable = analyze_cfg(source).reachable
    for block in function.blocks:
        if block.id not in reachable:
            # Keep unreachable definitions represented, but do not invent
            # interference edges for code outside the executable CFG domain.
            continue
        _add_clique(graph, live.live_in[block.id])
        _add_clique(graph, live.live_out[block.id])

        current_live = set(live.live_out[block.id])
        for expr in block.terminator.operands:
            current_live.update(_expression_uses(expr))

        for instruction in reversed(block.instructions):
            result = instruction.result
            if result is not None:
                graph.setdefault(result, set())
                for other in current_live:
                    if other != result:
                        graph[result].add(other)
                        graph.setdefault(other, set()).add(result)
                current_live.discard(result)
            for expr in instruction.exprs:
                current_live.update(_expression_uses(expr))
            _add_clique(graph, current_live)

        # Phi results are simultaneous definitions at block entry. They
        # interfere with values live after the phi bundle, not their incoming
        # edge operands (which are parallel-copy sources).
        phi_results = {phi.result for phi in block.phis}
        for result in phi_results:
            for other in current_live:
                if other != result:
                    graph[result].add(other)
                    graph.setdefault(other, set()).add(result)
        current_live.update(phi_results)
        _add_clique(graph, current_live)

    # Deterministic greedy colouring: highest degree first, SSA name/version
    # breaks ties. This is intentionally simple before a spill-cost heuristic.
    order = sorted(graph, key=lambda value: (-len(graph[value]), value.name, value.version))
    assigned: dict[SSAValue, int] = {}
    spills: set[SSAValue] = set()
    for value in order:
        unavailable = {assigned[neighbor] for neighbor in graph[value]
                       if neighbor in assigned}
        register = next((candidate for candidate in range(register_count)
                         if candidate not in unavailable), None)
        if register is None:
            spills.add(value)
        else:
            assigned[value] = register

    return RegisterAllocation(
        registers=assigned,
        spills=frozenset(spills),
        interference={value: frozenset(neighbors)
                      for value, neighbors in graph.items()},
        register_count=register_count,
    )


@dataclass(frozen=True)
class SpillSlot:
    """Stack-frame home for one spilled SSA value."""

    value: SSAValue
    offset: int
    size: int
    alignment: int


@dataclass(frozen=True)
class SpillLayout:
    """Deterministic stack layout for values reported as spills."""

    slots: tuple[SpillSlot, ...]
    frame_size: int
    stack_alignment: int


def layout_spills(
    allocation: RegisterAllocation,
    value_sizes: dict[SSAValue, tuple[int, int]] | None = None,
    stack_alignment: int = 16,
) -> SpillLayout:
    """Assign aligned, non-overlapping stack slots to spilled SSA values.

    Offsets are positive byte offsets from a future frame-base convention;
    target-specific prologue/epilogue code must establish that convention.
    By default scalar Y int/bool values use an 8-byte slot. Callers may provide
    (size, alignment) per value when type/layout information becomes available.
    """
    if (not isinstance(stack_alignment, int) or isinstance(stack_alignment, bool)
            or stack_alignment < 1):
        raise ValueError("stack_alignment must be a positive integer")
    sizes = value_sizes or {}
    slots = []
    cursor = 0
    for value in sorted(allocation.spills):
        size, alignment = sizes.get(value, (8, 8))
        if (not isinstance(size, int) or isinstance(size, bool) or size < 1
                or not isinstance(alignment, int) or isinstance(alignment, bool)
                or alignment < 1):
            raise ValueError("spill slot size and alignment must be positive integers")
        cursor = ((cursor + alignment - 1) // alignment) * alignment
        cursor += size
        slots.append(SpillSlot(value, cursor, size, alignment))
    frame_size = ((cursor + stack_alignment - 1) // stack_alignment) * stack_alignment
    return SpillLayout(tuple(slots), frame_size, stack_alignment)
