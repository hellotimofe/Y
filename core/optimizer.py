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
    """Fold constants and propagate them across SSA blocks to a fixed point.

    SSA values are immutable, so a constant discovered at a definition is safe
    to substitute at dominated uses and on phi edges. A phi is constant only
    when every incoming value is already known and all values are identical.
    Cyclic/loop-carried phis without a proof remain unknown. Instructions are
    retained, including all operations that may have side effects.
    """
    verify_ssa_function(source, function)
    constants: dict[SSAValue, IRExpr] = {}

    def same_constant(left: IRExpr, right: IRExpr) -> bool:
        return (left.op == "const" and right.op == "const"
                and left.type_name == right.type_name
                and type(left.value) is type(right.value)
                and left.value == right.value)

    # Monotone discovery: each SSA definition can acquire a constant once.
    # Revisit blocks because a predecessor or phi may become known later.
    changed = True
    while changed:
        changed = False
        for block in function.blocks:
            for phi in block.phis:
                values = [constants.get(value) for _, value in phi.incoming]
                if values and all(value is not None for value in values):
                    first = values[0]
                    if all(same_constant(first, value) for value in values[1:]):
                        if phi.result not in constants:
                            constants[phi.result] = first
                            changed = True
            for instruction in block.instructions:
                if instruction.result is None or instruction.op not in {"let", "store"}:
                    continue
                if not instruction.exprs:
                    continue
                expression = _fold(_substitute(instruction.exprs[0], constants))
                if expression.op == "const" and instruction.result not in constants:
                    constants[instruction.result] = expression
                    changed = True

    optimized_blocks = []
    for block in function.blocks:
        instructions = []
        for instruction in block.instructions:
            expressions = tuple(_fold(_substitute(expr, constants))
                                for expr in instruction.exprs)
            instructions.append(replace(instruction, exprs=expressions))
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

def propagate_copies(function: SSAFunction, source) -> SSAFunction:
    """Replace SSA name uses with equivalent values from simple copy definitions.

    Copy chains are resolved to a fixed point. Phi copies are accepted only
    when every incoming edge carries the same SSA value. Definitions and
    instructions are retained; this pass only rewrites uses.
    """
    verify_ssa_function(source, function)
    aliases: dict[SSAValue, SSAValue] = {}

    def resolve(value: SSAValue) -> SSAValue:
        seen = set()
        while value in aliases and value not in seen:
            seen.add(value)
            value = aliases[value]
        return value

    changed = True
    while changed:
        changed = False
        for block in function.blocks:
            for phi in block.phis:
                incoming = {resolve(value) for _, value in phi.incoming}
                if len(incoming) == 1:
                    target = next(iter(incoming))
                    if target != phi.result and phi.result not in aliases:
                        aliases[phi.result] = target
                        changed = True
            for instruction in block.instructions:
                if (instruction.result is None or instruction.op not in {"let", "store"}
                        or len(instruction.exprs) != 1):
                    continue
                expression = instruction.exprs[0]
                if expression.op == "name" and isinstance(expression.value, SSAValue):
                    target = resolve(expression.value)
                    if target != instruction.result and instruction.result not in aliases:
                        aliases[instruction.result] = target
                        changed = True

    def rewrite(expr: IRExpr) -> IRExpr:
        if expr.op == "name" and isinstance(expr.value, SSAValue):
            target = resolve(expr.value)
            if target != expr.value:
                return replace(expr, value=target)
        return replace(expr, args=tuple(rewrite(child) for child in expr.args))

    blocks = []
    for block in function.blocks:
        instructions = tuple(
            replace(item, exprs=tuple(rewrite(expr) for expr in item.exprs))
            for item in block.instructions
        )
        terminator = replace(
            block.terminator,
            operands=tuple(rewrite(expr) for expr in block.terminator.operands),
        )
        blocks.append(replace(block, instructions=instructions, terminator=terminator))
    result = replace(function, blocks=tuple(blocks))
    verify_ssa_function(source, result)
    return result


def optimize_pipeline(function: SSAFunction, source, max_iterations: int = 8) -> SSAFunction:
    """Run scalar constant, copy, and dead-code passes to a stable result."""
    if max_iterations < 1:
        raise LoweringError("optimizer max_iterations must be positive")
    from dce import eliminate_dead_code

    verify_ssa_function(source, function)
    current = function
    for _ in range(max_iterations):
        updated = optimize_ssa(current, source)
        updated = propagate_copies(updated, source)
        updated = eliminate_dead_code(updated, source)
        if updated == current:
            return updated
        current = updated
    # A bounded pipeline is deterministic and safe; callers can rerun it if
    # future passes introduce longer optimization chains.
    verify_ssa_function(source, current)
    return current
