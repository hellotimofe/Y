"""Lower the verified scalar SSA subset into target-independent machine IR."""
from __future__ import annotations

from dataclasses import replace

from ir import IRExpr, LoweringError
from machine_ir import (
    Immediate, MachineBlock, MachineFunction, MachineInstruction, MachinePhi,
    MachineTerminator, MachineIRError, VirtualRegister, verify_machine_function,
)
from ssa import SSAValue, verify_ssa_function


_BINARY = {
    "+": "concat", "-": "sub", "*": "mul", "/": "div", "%": "mod",
    "&&": "and", "||": "or", "==": "eq", "!=": "ne",
    "<": "lt", "<=": "le", ">": "gt", ">=": "ge",
}


def _machine_type(type_name: str) -> str:
    if type_name in {"int", "bool", "string"}:
        return type_name
    if type_name == "void":
        return "void"
    raise MachineIRError(f"SSA type '{type_name}' is not supported by scalar machine lowering")


def lower_ssa_to_machine(source, function) -> MachineFunction:
    """Lower scalar SSA expressions, calls, phis and CFG terminators.

    Phi nodes remain explicit parallel-copy candidates; resolving them and
    inserting spill code are later backend passes.
    """
    verify_ssa_function(source, function)
    value_types: dict[SSAValue, str] = {}

    for value, typ in function.params:
        value_types[value] = _machine_type(typ)
    for block in function.blocks:
        for phi in block.phis:
            value_types[phi.result] = _machine_type(
                next((typ for candidate, typ in function.params if candidate == phi.result),
                     _find_value_type(phi.result, block, function))
            )
        for instruction in block.instructions:
            if instruction.result is not None:
                if instruction.exprs:
                    value_types[instruction.result] = _machine_type(instruction.exprs[0].type_name)
                else:
                    value_types[instruction.result] = "int"

    ordered_values = sorted(value_types)
    registers = {value: VirtualRegister(index, value_types[value])
                 for index, value in enumerate(ordered_values)}
    next_id = len(registers)

    def fresh(type_name: str) -> VirtualRegister:
        nonlocal next_id
        result = VirtualRegister(next_id, _machine_type(type_name))
        next_id += 1
        return result

    def expression(expr: IRExpr, output: list[MachineInstruction],
                   destination: VirtualRegister | None = None):
        if not isinstance(expr, IRExpr):
            raise MachineIRError("machine lowering encountered a non-IR expression")
        typ = _machine_type(expr.type_name)
        if expr.op == "const":
            target = destination or fresh(typ)
            output.append(MachineInstruction("const", (target, Immediate(expr.value, typ)), expr.token))
            return target
        if expr.op == "name":
            if isinstance(expr.value, SSAValue):
                try:
                    source_reg = registers[expr.value]
                except KeyError as exc:
                    raise MachineIRError("SSA value has no machine register", expr.token) from exc
                if destination is not None and destination != source_reg:
                    output.append(MachineInstruction("copy", (destination, source_reg), expr.token))
                    return destination
                return source_reg
            # A string-valued name is a global symbol; it is legal only as a call target.
            return expr.value
        if expr.op in {"neg", "not"}:
            operand = expression(expr.args[0], output)
            target = destination or fresh(typ)
            output.append(MachineInstruction(expr.op, (target, operand), expr.token))
            return target
        if expr.op.startswith("binary:"):
            operator = expr.op.removeprefix("binary:")
            opcode = _BINARY.get(operator)
            if opcode is None:
                raise MachineIRError(f"unsupported binary operator '{operator}'", expr.token)
            left = expression(expr.args[0], output)
            right = expression(expr.args[1], output)
            target = destination or fresh(typ)
            output.append(MachineInstruction(opcode, (target, left, right), expr.token))
            return target
        if expr.op == "call":
            callee_expr, *arguments_expr = expr.args
            if callee_expr.op == "name" and isinstance(callee_expr.value, str):
                callee = callee_expr.value
            else:
                callee = expression(callee_expr, output)
            arguments = tuple(expression(arg, output) for arg in arguments_expr)
            target = None if typ == "void" else (destination or fresh(typ))
            output.append(MachineInstruction("call", (callee, target, *arguments), expr.token))
            return target
        raise MachineIRError(f"unsupported SSA expression '{expr.op}'", expr.token)

    machine_blocks = []
    for block in function.blocks:
        instructions: list[MachineInstruction] = []
        machine_phis = tuple(
            MachinePhi(
                registers[phi.result],
                tuple((pred, registers[value]) for pred, value in phi.incoming),
            )
            for phi in block.phis
        )
        for instruction in block.instructions:
            if instruction.op in {"let", "store"}:
                if instruction.result is None or len(instruction.exprs) != 1:
                    raise MachineIRError(f"malformed SSA {instruction.op}", instruction.token)
                expression(instruction.exprs[0], instructions, registers[instruction.result])
            elif instruction.op == "eval":
                if len(instruction.exprs) != 1:
                    raise MachineIRError("malformed SSA eval", instruction.token)
                expression(instruction.exprs[0], instructions)
            else:
                raise MachineIRError(f"unsupported SSA instruction '{instruction.op}'",
                                     instruction.token)

        term = block.terminator
        if term.op == "branch":
            condition = expression(term.operands[0], instructions)
            machine_term = MachineTerminator("branch", (condition,), term.targets, term.token)
        elif term.op == "return":
            operands = () if not term.operands else (
                expression(term.operands[0], instructions),
            )
            machine_term = MachineTerminator("return", operands, (), term.token)
        elif term.op in {"jump", "unreachable"}:
            machine_term = MachineTerminator(term.op, (), term.targets, term.token)
        else:
            raise MachineIRError(f"unsupported SSA terminator '{term.op}'", term.token)
        machine_blocks.append(MachineBlock(
            block.id, tuple(instructions), machine_term, machine_phis
        ))

    params = tuple(registers[value] for value, _ in function.params)
    result = MachineFunction(
        function.name, params, _machine_type(source.return_type), function.entry,
        tuple(machine_blocks), next_id,
    )
    verify_machine_function(result)
    return result


def _find_value_type(value: SSAValue, block, function) -> str:
    """Find a phi's type from its incoming definitions."""
    for candidate in block.phis:
        if candidate.result == value and candidate.incoming:
            incoming = candidate.incoming[0][1]
            for param, typ in function.params:
                if param == incoming:
                    return typ
            for other_block in function.blocks:
                for phi in other_block.phis:
                    if phi.result == incoming:
                        return _find_value_type(incoming, other_block, function)
                for instruction in other_block.instructions:
                    if instruction.result == incoming and instruction.exprs:
                        return instruction.exprs[0].type_name
    raise MachineIRError(f"cannot determine type for SSA value {value.name}.{value.version}")
