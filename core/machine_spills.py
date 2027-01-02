"""Materialize machine-IR spills as frame-relative loads and stores."""
from __future__ import annotations

from dataclasses import dataclass, replace

from machine_ir import (
    MachineBlock, MachineFunction, MachineInstruction, MachineTerminator, MemoryOperand, VirtualRegister,
    verify_machine_function,
)


@dataclass(frozen=True)
class MachineSpillSlot:
    register: VirtualRegister
    offset: int
    size: int
    alignment: int


@dataclass(frozen=True)
class MachineSpillResult:
    function: MachineFunction
    slots: tuple[MachineSpillSlot, ...]
    frame_size: int
    stack_alignment: int


def _roles(instruction):
    """Return operand indexes defined and used by an instruction."""
    op = instruction.opcode
    if op in {"const"}:
        return {0}, set()
    if op in {"move", "copy", *{"neg", "not"}}:
        return {0}, {1}
    if op == "load":
        return {0}, {1}
    if op == "store":
        return set(), {0, 1}
    if op == "call":
        return ({1} if instruction.operands[1] is not None else set(),
                set(range(0, len(instruction.operands))) - ({1} if instruction.operands[1] is not None else set()))
    if op in {"add", "sub", "mul", "div", "mod", "concat", "and", "or",
              "eq", "ne", "lt", "le", "gt", "ge"}:
        return {0}, {1, 2}
    raise ValueError(f"unsupported instruction for spill rewriting: {op}")


def insert_machine_spills(
    function: MachineFunction,
    spills,
    *,
    stack_alignment: int = 16,
    value_layouts: dict[VirtualRegister, tuple[int, int]] | None = None,
    base_offset: int = 0,
) -> MachineSpillResult:
    """Replace spilled virtual-register references with frame-relative accesses.

    Every spilled value receives a stable stack slot. Uses are reloaded into
    short-lived fresh virtual registers immediately before an instruction;
    definitions are stored immediately after it. The frame base and prologue
    are target responsibilities. Phi nodes must be resolved before this pass.
    """
    verify_machine_function(function)
    if any(block.phis for block in function.blocks):
        raise ValueError("resolve machine phis before inserting spill code")
    if (not isinstance(stack_alignment, int) or isinstance(stack_alignment, bool)
            or stack_alignment < 1):
        raise ValueError("stack_alignment must be a positive integer")
    spilled = frozenset(spills)
    if any(not isinstance(reg, VirtualRegister) for reg in spilled):
        raise TypeError("spills must contain VirtualRegister values")
    for reg in spilled:
        if not 0 <= reg.id < function.virtual_register_count:
            raise ValueError("spilled register is outside the function register range")

    layouts = value_layouts or {}
    if (not isinstance(base_offset, int) or isinstance(base_offset, bool) or base_offset < 0):
        raise ValueError("base_offset must be a non-negative integer")
    cursor = base_offset
    slots = []
    slot_by_reg = {}
    for reg in sorted(spilled, key=lambda item: item.id):
        size, alignment = layouts.get(reg, (8, 8))
        if (not isinstance(size, int) or isinstance(size, bool) or size < 1
                or not isinstance(alignment, int) or isinstance(alignment, bool)
                or alignment < 1):
            raise ValueError("spill slot size and alignment must be positive integers")
        cursor = ((cursor + alignment - 1) // alignment) * alignment
        cursor += size
        slot = MachineSpillSlot(reg, cursor, size, alignment)
        slots.append(slot)
        slot_by_reg[reg] = MemoryOperand(
            displacement=-cursor, size=size, alignment=alignment
        )
    frame_size = ((cursor + stack_alignment - 1) // stack_alignment) * stack_alignment

    next_id = function.virtual_register_count

    def fresh(type_name):
        nonlocal next_id
        result = VirtualRegister(next_id, type_name)
        next_id += 1
        return result

    def rewrite_operand(value, replacements, before, token):
        if isinstance(value, VirtualRegister) and value in spilled:
            if value not in replacements:
                temp = fresh(value.type_name)
                replacements[value] = temp
                before.append(MachineInstruction("load", (temp, slot_by_reg[value]), token))
            return replacements[value]
        if isinstance(value, MemoryOperand):
            base = rewrite_operand(value.base, replacements, before, token) if value.base else None
            index = rewrite_operand(value.index, replacements, before, token) if value.index else None
            return replace(value, base=base, index=index)
        return value

    rewritten_blocks = []
    for block in function.blocks:
        output = []
        for instruction in block.instructions:
            definitions, uses = _roles(instruction)
            before = []
            replacements = {}
            operands = list(instruction.operands)
            for index in sorted(uses):
                operands[index] = rewrite_operand(
                    operands[index], replacements, before, instruction.token
                )
            # A definition receives its own fresh register. If it is also used
            # by this instruction, reuse the same temporary to preserve RMW form.
            after = []
            for index in sorted(definitions):
                original = instruction.operands[index]
                if isinstance(original, VirtualRegister) and original in spilled:
                    temp = replacements.get(original)
                    if temp is None:
                        temp = fresh(original.type_name)
                        replacements[original] = temp
                    operands[index] = temp
                    after.append(MachineInstruction(
                        "store", (slot_by_reg[original], temp), instruction.token
                    ))
                else:
                    operands[index] = rewrite_operand(
                        operands[index], replacements, before, instruction.token
                    )
            output.extend(before)
            output.append(replace(instruction, operands=tuple(operands)))
            output.extend(after)

        term = block.terminator
        term_before = []
        term_replacements = {}
        term_operands = tuple(
            rewrite_operand(value, term_replacements, term_before, term.token)
            for value in term.operands
        )
        output.extend(term_before)
        rewritten_blocks.append(replace(
            block,
            instructions=tuple(output),
            terminator=replace(term, operands=term_operands),
        ))

    # Incoming spilled parameters are saved in a synthetic prologue block.
    # This keeps their incoming values available even if the original CFG entry
    # has a backedge and is executed again.
    parameter_stores = tuple(
        MachineInstruction("store", (slot_by_reg[param], param))
        for param in function.params if param in spilled
    )
    result_entry = function.entry
    if parameter_stores:
        prologue_id = max(block.id for block in rewritten_blocks) + 1
        rewritten_blocks.append(MachineBlock(
            prologue_id, parameter_stores,
            MachineTerminator("jump", (), (function.entry,))
        ))
        result_entry = prologue_id

    result_function = replace(
        function, entry=result_entry, blocks=tuple(rewritten_blocks), virtual_register_count=next_id
    )
    verify_machine_function(result_function)
    return MachineSpillResult(
        result_function, tuple(slots), frame_size, stack_alignment
    )
