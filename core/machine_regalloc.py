"""Machine-IR liveness and deterministic virtual-register colouring.

This pass produces an allocation plan only. It does not rewrite machine
instructions or claim that physical-register assignments are ABI-safe.
Machine phis must be resolved before analysis.
"""
from __future__ import annotations

from dataclasses import dataclass

from machine_ir import (
    MachineFunction, MemoryOperand, VirtualRegister, verify_machine_function,
)


@dataclass(frozen=True)
class MachineLiveness:
    live_in: dict[int, frozenset[VirtualRegister]]
    live_out: dict[int, frozenset[VirtualRegister]]
    uses: dict[int, frozenset[VirtualRegister]]
    definitions: dict[int, frozenset[VirtualRegister]]


@dataclass(frozen=True)
class MachineRegisterAllocation:
    registers: dict[VirtualRegister, int]
    spills: frozenset[VirtualRegister]
    interference: dict[VirtualRegister, frozenset[VirtualRegister]]
    register_count: int


def _memory_uses(value):
    if isinstance(value, MemoryOperand):
        result = set()
        if value.base is not None:
            result.add(value.base)
        if value.index is not None:
            result.add(value.index)
        return result
    return set()


def _instruction_roles(instruction):
    op, args = instruction.opcode, instruction.operands
    defs, uses = set(), set()
    if op == "const":
        defs.add(args[0])
    elif op in {"move", "copy", "neg", "not"}:
        defs.add(args[0])
        if isinstance(args[1], VirtualRegister):
            uses.add(args[1])
    elif op == "load":
        defs.add(args[0])
        uses |= _memory_uses(args[1])
    elif op == "store":
        uses |= _memory_uses(args[0])
        if isinstance(args[1], VirtualRegister):
            uses.add(args[1])
    elif op == "call":
        callee, destination, *arguments = args
        if isinstance(callee, VirtualRegister):
            uses.add(callee)
        uses.update(x for x in arguments if isinstance(x, VirtualRegister))
        if destination is not None:
            defs.add(destination)
    else:
        defs.add(args[0])
        uses.update(x for x in args[1:] if isinstance(x, VirtualRegister))
    return defs, uses


def analyze_machine_liveness(function: MachineFunction) -> MachineLiveness:
    """Compute block live-in/live-out sets, including address-register uses."""
    verify_machine_function(function)
    if any(block.phis for block in function.blocks):
        raise ValueError("resolve machine phis before machine liveness analysis")
    by_id = {block.id: block for block in function.blocks}
    uses, definitions = {}, {}
    successors = {}
    for block in function.blocks:
        block_use, block_def = set(), set()
        for ins in block.instructions:
            defs, ins_uses = _instruction_roles(ins)
            block_use |= ins_uses - block_def
            block_def |= defs
        term = block.terminator
        block_use |= {x for x in term.operands if isinstance(x, VirtualRegister)} - block_def
        for operand in term.operands:
            block_use |= _memory_uses(operand) - block_def
        uses[block.id] = frozenset(block_use)
        definitions[block.id] = frozenset(block_def)
        successors[block.id] = term.targets

    live_in = {block.id: set() for block in function.blocks}
    live_out = {block.id: set() for block in function.blocks}
    changed = True
    while changed:
        changed = False
        for block in reversed(function.blocks):
            out = set().union(*(live_in[target] for target in successors[block.id])) if successors[block.id] else set()
            incoming = set(uses[block.id]) | (out - set(definitions[block.id]))
            if out != live_out[block.id] or incoming != live_in[block.id]:
                live_out[block.id] = out
                live_in[block.id] = incoming
                changed = True

    return MachineLiveness(
        {k: frozenset(v) for k, v in live_in.items()},
        {k: frozenset(v) for k, v in live_out.items()},
        uses, definitions,
    )


def allocate_machine_registers(
    function: MachineFunction, register_count: int = 6
) -> MachineRegisterAllocation:
    """Build an interference graph and greedily colour virtual registers.

    Colours are abstract indices, not physical x86 register names. Calls are
    conservatively treated as ordinary instructions here; call-clobber and
    callee-save constraints are intentionally left to a later ABI-aware pass.
    """
    if not isinstance(register_count, int) or isinstance(register_count, bool) or register_count < 1:
        raise ValueError("register_count must be a positive integer")
    live = analyze_machine_liveness(function)
    graph = {VirtualRegister(i, typ): set() for i in range(function.virtual_register_count)
             for typ in ("int", "bool", "ptr", "string")}
    # Only registers actually present in the function participate.
    # Dead incoming parameters need no machine register or stack home.
    present = set(function.params) & set(live.live_in[function.entry])
    for block in function.blocks:
        for ins in block.instructions:
            defs, uses = _instruction_roles(ins)
            present |= defs | uses
        present |= {x for x in block.terminator.operands if isinstance(x, VirtualRegister)}
        for ins in block.instructions:
            for operand in ins.operands:
                present |= _memory_uses(operand)
    graph = {reg: set() for reg in present}

    def connect_live_set(values):
        values = sorted(set(values), key=lambda item: (item.id, item.type_name))
        for index, left in enumerate(values):
            graph.setdefault(left, set())
            for right in values[index + 1:]:
                graph.setdefault(right, set())
                graph[left].add(right)
                graph[right].add(left)

    for block in function.blocks:
        current = set(live.live_out[block.id])
        connect_live_set(current)
        for ins in reversed(block.instructions):
            defs, uses = _instruction_roles(ins)
            # Every value simultaneously live at an instruction boundary must
            # have a distinct colour. This includes multiple operands used by
            # one instruction, not only definitions versus live-out values.
            connect_live_set((current - defs) | uses)
            for defined in defs:
                graph.setdefault(defined, set())
                for other in current - {defined}:
                    graph[defined].add(other)
                    graph.setdefault(other, set()).add(defined)
            current = (current - defs) | uses
        connect_live_set(current)
    # Parameters interfere only when their live ranges overlap. Treating every
    # incoming parameter as simultaneously live needlessly spills functions
    # with many parameters that are consumed at disjoint points or not at all.

    assigned, spilled = {}, set()
    for reg in sorted(graph, key=lambda item: (-len(graph[item]), item.id, item.type_name)):
        unavailable = {assigned[n] for n in graph[reg] if n in assigned}
        colour = next((c for c in range(register_count) if c not in unavailable), None)
        if colour is None:
            spilled.add(reg)
        else:
            assigned[reg] = colour
    return MachineRegisterAllocation(
        assigned, frozenset(spilled),
        {reg: frozenset(neighbours) for reg, neighbours in graph.items()},
        register_count,
    )


# These are all callee-saved under System V AMD64. Using only this set means
# allocated values survive calls; the eventual emitter must save/restore each
# register listed in used_callee_saved.
SYSV_CALLEE_SAVED_ALLOCATABLE = ("rbx", "r12", "r13", "r14", "r15")


@dataclass(frozen=True)
class SysVRegisterPlan:
    physical_registers: dict[VirtualRegister, str]
    used_callee_saved: tuple[str, ...]


def map_allocation_to_sysv(
    allocation: MachineRegisterAllocation,
) -> SysVRegisterPlan:
    """Map abstract colours to call-preserved System V registers.

    This is an ABI mapping plan, not emitted prologue/epilogue code. It is
    intentionally limited to five colours until register-save emission exists.
    """
    if allocation.register_count > len(SYSV_CALLEE_SAVED_ALLOCATABLE):
        raise ValueError("System V safe allocation supports at most five registers")
    mapping = {
        value: SYSV_CALLEE_SAVED_ALLOCATABLE[colour]
        for value, colour in allocation.registers.items()
    }
    used = tuple(
        register for register in SYSV_CALLEE_SAVED_ALLOCATABLE
        if register in mapping.values()
    )
    return SysVRegisterPlan(mapping, used)



def verify_machine_allocation(allocation: MachineRegisterAllocation) -> None:
    """Reject incomplete, out-of-range, or interference-violating allocations."""
    if not isinstance(allocation, MachineRegisterAllocation):
        raise TypeError("allocation must be a MachineRegisterAllocation")
    if allocation.register_count < 1:
        raise ValueError("allocation register_count must be positive")
    assigned = set(allocation.registers)
    spilled = set(allocation.spills)
    if assigned & spilled:
        raise ValueError("a virtual register cannot be both allocated and spilled")
    if assigned | spilled != set(allocation.interference):
        raise ValueError("allocation must classify every interference-graph register")
    for register, colour in allocation.registers.items():
        if not isinstance(colour, int) or isinstance(colour, bool) or not 0 <= colour < allocation.register_count:
            raise ValueError(f"invalid colour for virtual register {register.id}")
        for neighbour in allocation.interference[register]:
            if neighbour in allocation.registers and allocation.registers[neighbour] == colour:
                raise ValueError(
                    f"interfering virtual registers {register.id} and {neighbour.id} share colour {colour}"
                )
