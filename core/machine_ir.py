"""Target-independent machine IR for Y's scalar backend pipeline.

This layer makes virtual registers, immediates, memory references, explicit
instructions, and block terminators concrete. It is deliberately not an
x86-64 encoder and does not yet lower SSA automatically.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


MACHINE_TYPES = {"int", "string", "bool", "ptr", "void"}
BINARY_OPS = {
    "add", "sub", "mul", "div", "mod", "concat",
    "and", "or", "eq", "ne", "lt", "le", "gt", "ge",
}
UNARY_OPS = {"neg", "not"}
INSTRUCTION_ARITY = {
    "const": 2, "move": 2, "load": 2, "store": 2,
    "call": None, "copy": 2,
    **{op: 3 for op in BINARY_OPS},
    **{op: 2 for op in UNARY_OPS},
}


class MachineIRError(ValueError):
    """Raised when a machine-level IR object is malformed."""


@dataclass(frozen=True, order=True)
class VirtualRegister:
    id: int
    type_name: str = "int"


@dataclass(frozen=True)
class Immediate:
    value: int | bool | str | None
    type_name: str


@dataclass(frozen=True)
class MemoryOperand:
    """Abstract memory address; base/index are virtual registers when present."""
    base: VirtualRegister | None = None
    index: VirtualRegister | None = None
    scale: int = 1
    displacement: int = 0
    size: int = 8
    alignment: int = 8


@dataclass(frozen=True)
class MachineInstruction:
    opcode: str
    operands: tuple[Any, ...] = ()
    token: Any = None


@dataclass(frozen=True)
class MachinePhi:
    result: VirtualRegister
    incoming: tuple[tuple[int, VirtualRegister], ...]
    token: Any = None


@dataclass(frozen=True)
class MachineTerminator:
    opcode: str
    operands: tuple[Any, ...] = ()
    targets: tuple[int, ...] = ()
    token: Any = None


@dataclass(frozen=True)
class MachineBlock:
    id: int
    instructions: tuple[MachineInstruction, ...]
    terminator: MachineTerminator
    phis: tuple[MachinePhi, ...] = ()


@dataclass(frozen=True)
class MachineFunction:
    name: str
    params: tuple[VirtualRegister, ...]
    return_type: str
    entry: int
    blocks: tuple[MachineBlock, ...]
    virtual_register_count: int


def _check_vreg(value: Any, count: int, token=None) -> None:
    if not isinstance(value, VirtualRegister):
        raise MachineIRError("expected a virtual register")
    if not isinstance(value.id, int) or isinstance(value.id, bool) or not 0 <= value.id < count:
        raise MachineIRError("virtual register ID is outside the function register range")
    if value.type_name not in MACHINE_TYPES - {"void"}:
        raise MachineIRError(f"unsupported virtual-register type '{value.type_name}'")


def _check_operand(value: Any, count: int) -> None:
    if isinstance(value, VirtualRegister):
        _check_vreg(value, count)
    elif isinstance(value, Immediate):
        if value.type_name not in MACHINE_TYPES:
            raise MachineIRError(f"unsupported immediate type '{value.type_name}'")
        if value.type_name == "bool" and not isinstance(value.value, bool):
            raise MachineIRError("boolean immediate must contain bool")
        if value.type_name == "int" and (not isinstance(value.value, int) or isinstance(value.value, bool)):
            raise MachineIRError("integer immediate must contain int")
        if value.type_name == "string" and not isinstance(value.value, str):
            raise MachineIRError("string immediate must contain str")
    elif isinstance(value, MemoryOperand):
        if value.base is not None:
            _check_vreg(value.base, count)
        if value.index is not None:
            _check_vreg(value.index, count)
        if value.scale not in (1, 2, 4, 8):
            raise MachineIRError("memory index scale must be 1, 2, 4, or 8")
        if not isinstance(value.displacement, int) or isinstance(value.displacement, bool):
            raise MachineIRError("memory displacement must be an integer")
        if (not isinstance(value.size, int) or isinstance(value.size, bool) or value.size < 1
                or not isinstance(value.alignment, int) or isinstance(value.alignment, bool)
                or value.alignment < 1):
            raise MachineIRError("memory size and alignment must be positive integers")
    else:
        raise MachineIRError(f"unsupported machine operand: {type(value).__name__}")


def verify_machine_function(function: MachineFunction) -> None:
    """Validate register ranges, instruction shapes, memory operands and CFG edges."""
    if not isinstance(function, MachineFunction):
        raise MachineIRError("root must be a MachineFunction")
    if not function.name:
        raise MachineIRError("machine function requires a name")
    if (not isinstance(function.virtual_register_count, int)
            or isinstance(function.virtual_register_count, bool)
            or function.virtual_register_count < 0):
        raise MachineIRError("virtual_register_count must be a non-negative integer")
    if function.return_type not in MACHINE_TYPES:
        raise MachineIRError(f"unsupported machine return type '{function.return_type}'")
    for param in function.params:
        _check_vreg(param, function.virtual_register_count)
    if not function.blocks:
        raise MachineIRError("machine function must contain at least one block")
    ids = [block.id for block in function.blocks]
    if len(ids) != len(set(ids)):
        raise MachineIRError("duplicate machine block ID")
    known = set(ids)
    if function.entry not in known:
        raise MachineIRError("machine entry block does not exist")

    for block in function.blocks:
        if not isinstance(block.id, int) or isinstance(block.id, bool) or block.id < 0:
            raise MachineIRError("machine block IDs must be non-negative integers")
        for phi in block.phis:
            _check_vreg(phi.result, function.virtual_register_count)
            incoming_blocks = [pred for pred, _ in phi.incoming]
            if len(incoming_blocks) != len(set(incoming_blocks)):
                raise MachineIRError("machine phi has duplicate predecessor entries", phi.token)
            for predecessor, value in phi.incoming:
                if predecessor not in known:
                    raise MachineIRError(f"machine phi predecessor {predecessor} does not exist", phi.token)
                _check_vreg(value, function.virtual_register_count)
            if any(value.type_name != phi.result.type_name for _, value in phi.incoming):
                raise MachineIRError("machine phi input type differs from result type", phi.token)
        for instruction in block.instructions:
            if instruction.opcode not in INSTRUCTION_ARITY:
                raise MachineIRError(f"unsupported machine opcode '{instruction.opcode}'",
                                     instruction.token)
            expected = INSTRUCTION_ARITY[instruction.opcode]
            if expected is not None and len(instruction.operands) != expected:
                raise MachineIRError(
                    f"{instruction.opcode} expects {expected} operands", instruction.token)
            if instruction.opcode == "call":
                if len(instruction.operands) < 2:
                    raise MachineIRError("call expects a callee and result slot", instruction.token)
                callee, destination, *arguments = instruction.operands
                if not isinstance(callee, (str, VirtualRegister)):
                    raise MachineIRError("call callee must be a symbol or virtual register", instruction.token)
                if isinstance(callee, VirtualRegister):
                    _check_vreg(callee, function.virtual_register_count)
                if destination is not None:
                    _check_vreg(destination, function.virtual_register_count)
                for operand in arguments:
                    _check_operand(operand, function.virtual_register_count)
            else:
                for operand in instruction.operands:
                    _check_operand(operand, function.virtual_register_count)
            if instruction.opcode in {"const", "move", "copy", "load", *UNARY_OPS, *BINARY_OPS}:
                if not isinstance(instruction.operands[0], VirtualRegister):
                    raise MachineIRError(
                        f"{instruction.opcode} destination must be a virtual register",
                        instruction.token)
            if instruction.opcode == "load" and not isinstance(instruction.operands[1], MemoryOperand):
                raise MachineIRError("load source must be a memory operand", instruction.token)
            if instruction.opcode == "store" and not isinstance(instruction.operands[0], MemoryOperand):
                raise MachineIRError("store destination must be a memory operand", instruction.token)

        term = block.terminator
        if term.opcode not in {"jump", "branch", "return", "unreachable"}:
            raise MachineIRError(f"unsupported machine terminator '{term.opcode}'", term.token)
        expected = {"jump": (0, 1), "branch": (1, 2),
                    "return": (None, 0), "unreachable": (0, 0)}[term.opcode]
        if expected[0] is not None and len(term.operands) != expected[0]:
            raise MachineIRError(f"{term.opcode} terminator has invalid operand count", term.token)
        if term.opcode == "return" and len(term.operands) > 1:
            raise MachineIRError("return terminator accepts at most one operand", term.token)
        if len(term.targets) != expected[1]:
            raise MachineIRError(f"{term.opcode} terminator has invalid target count", term.token)
        for operand in term.operands:
            _check_operand(operand, function.virtual_register_count)
        if term.opcode == "branch":
            condition = term.operands[0]
            if not isinstance(condition, VirtualRegister) or condition.type_name != "bool":
                raise MachineIRError("branch condition must be a boolean virtual register",
                                     term.token)
        for target in term.targets:
            if target not in known:
                raise MachineIRError(f"machine branch target {target} does not exist",
                                     term.token)


def verify_machine_program(functions: tuple[MachineFunction, ...]) -> None:
    """Validate a collection of machine functions and unique function names."""
    names = set()
    for function in functions:
        if function.name in names:
            raise MachineIRError(f"duplicate machine function '{function.name}'")
        names.add(function.name)
        verify_machine_function(function)
