"""Conservative scalar constant folding and local propagation over SSA.

This pass preserves every instruction and terminator. It only substitutes known
constants and folds pure scalar expression trees; it does not remove effects.
"""
from __future__ import annotations

from dataclasses import replace

from ir import IRExpr, LoweringError
from ssa import SSAFunction, SSAValue, SSABlock, verify_ssa_function


def _fold(expr: IRExpr) -> IRExpr:
    """Recursively fold operations whose operands are literal constants."""
    args = tuple(_fold(child) for child in expr.args)
    expr = replace(expr, args=args)
    if expr.op in {"neg", "not"} and len(args) == 1 and args[0].op == "const":
        value = args[0].value
        if expr.op == "neg" and isinstance(value, int) and not isinstance(value, bool):
            return replace(expr, op="const", type_name="int", args=(), value=-value)
        if expr.op == "not" and isinstance(value, bool):
            return replace(expr, op="const", type_name="bool", args=(), value=not value)
        return expr
    if not expr.op.startswith("binary:") or len(args) != 2:
        return expr
    left, right = args
    if left.op != "const" or right.op != "const":
        return expr
    a, b = left.value, right.value
    operator = expr.op.removeprefix("binary:")
    # bool is a subclass of int in Python; preserve Y's distinct bool semantics.
    try:
        if operator == "+" and type(a) is type(b) and type(a) in (int, str):
            value = a + b
        elif operator == "-" and type(a) is int and type(b) is int:
            value = a - b
        elif operator == "*" and type(a) is int and type(b) is int:
            value = a * b
        elif operator == "==" and type(a) is type(b):
            value = a == b
        elif operator == "!=" and type(a) is type(b):
            value = a != b
        elif operator == "<" and type(a) is type(b) and type(a) in (int, str):
            value = a < b
        elif operator == "<=" and type(a) is type(b) and type(a) in (int, str):
            value = a <= b
        elif operator == ">" and type(a) is type(b) and type(a) in (int, str):
            value = a > b
        elif operator == ">=" and type(a) is type(b) and type(a) in (int, str):
            value = a >= b
        elif operator == "&&" and type(a) is bool and type(b) is bool:
            value = a and b
        elif operator == "||" and type(a) is bool and type(b) is bool:
            value = a or b
        else:
            return expr
    except (ArithmeticError, TypeError, ValueError):
        return expr
    result_type = "bool" if isinstance(value, bool) else (
        "string" if isinstance(value, str) else "int")
    return replace(expr, op="const", type_name=result_type, args=(), value=value)


def _substitute(expr: IRExpr, constants: dict[SSAValue, IRExpr]) -> IRExpr:
    if expr.op == "name" and isinstance(expr.value, SSAValue):
        known = constants.get(expr.value)
        if known is not None:
            return replace(known, token=expr.token)
        return expr
    return replace(expr, args=tuple(_substitute(child, constants) for child in expr.args))


def optimize_ssa(function: SSAFunction, source) -> SSAFunction:
    """Fold scalar constants and propagate them within each basic block.

    The pass is deliberately block-local: it does not infer values across
    control-flow joins or loop back-edges. All original instructions remain.
    """
    verify_ssa_function(source, function)
    optimized_blocks = []
    for block in function.blocks:
        constants: dict[SSAValue, IRExpr] = {}
        instructions = []
        for instruction in block.instructions:
            expressions = tuple(_fold(_substitute(expr, constants))
                                for expr in instruction.exprs)
            updated = replace(instruction, exprs=expressions)
            instructions.append(updated)
            if instruction.result is not None:
                constants.pop(instruction.result, None)
                if instruction.op in {"let", "store"} and expressions and expressions[0].op == "const":
                    constants[instruction.result] = expressions[0]
        terminator = replace(
            block.terminator,
            operands=tuple(_fold(_substitute(expr, constants))
                           for expr in block.terminator.operands),
        )
        optimized_blocks.append(replace(
            block, instructions=tuple(instructions), terminator=terminator
        ))
    result = replace(function, blocks=tuple(optimized_blocks))
    verify_ssa_function(source, result)
    return result
