"""Control-flow graph construction and verification for Y's typed IR."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ir import IRBlock, IRFunction, IRProgram, IRStmt, IRExpr, LoweringError


@dataclass(frozen=True)
class Terminator:
    op: str
    operands: tuple[IRExpr, ...] = ()
    targets: tuple[int, ...] = ()
    token: Any = None


@dataclass(frozen=True)
class BasicBlock:
    id: int
    instructions: tuple[IRStmt, ...]
    terminator: Terminator


@dataclass(frozen=True)
class CFGFunction:
    name: str
    params: tuple[tuple[str, str], ...]
    return_type: str
    entry: int
    blocks: tuple[BasicBlock, ...]
    token: Any = None


@dataclass(frozen=True)
class CFGProgram:
    functions: tuple[CFGFunction, ...]
    entry: CFGFunction


class CFGBuilder:
    def __init__(self):
        self.blocks: list[dict] = []
        self.current: int | None = None
        self.loop_stack: list[tuple[int, int]] = []

    def new_block(self) -> int:
        block_id = len(self.blocks)
        self.blocks.append({"instructions": [], "terminator": None})
        return block_id

    def start(self, block_id: int):
        self.current = block_id

    def terminate(self, op: str, operands=(), targets=(), token=None):
        if self.current is None:
            return
        block = self.blocks[self.current]
        if block["terminator"] is not None:
            raise LoweringError("attempted to terminate an already terminated block", token)
        block["terminator"] = Terminator(op, tuple(operands), tuple(targets), token)
        self.current = None

    def emit(self, stmt: IRStmt):
        if self.current is not None:
            self.blocks[self.current]["instructions"].append(stmt)

    def lower_block(self, block: IRBlock):
        for stmt in block.statements:
            if self.current is None:
                break
            self.lower_stmt(stmt)

    def lower_stmt(self, stmt: IRStmt):
        if stmt.op == "if":
            then_id = self.new_block()
            else_id = self.new_block()
            merge_id = self.new_block()
            self.terminate("branch", stmt.exprs, (then_id, else_id), stmt.token)

            self.start(then_id)
            self.lower_block(stmt.blocks[0])
            then_falls = self.current is not None
            if then_falls:
                self.terminate("jump", targets=(merge_id,), token=stmt.token)

            self.start(else_id)
            self.lower_block(stmt.blocks[1])
            else_falls = self.current is not None
            if else_falls:
                self.terminate("jump", targets=(merge_id,), token=stmt.token)

            if then_falls or else_falls:
                self.start(merge_id)
            else:
                # Keep a valid, explicitly unreachable merge block for stable IDs.
                self.blocks[merge_id]["terminator"] = Terminator("unreachable", token=stmt.token)
                self.current = None
            return

        if stmt.op == "while":
            cond_id = self.new_block()
            body_id = self.new_block()
            exit_id = self.new_block()
            self.terminate("jump", targets=(cond_id,), token=stmt.token)

            self.start(cond_id)
            self.terminate("branch", stmt.exprs, (body_id, exit_id), stmt.token)

            self.loop_stack.append((exit_id, cond_id))
            self.start(body_id)
            self.lower_block(stmt.blocks[0])
            if self.current is not None:
                self.terminate("jump", targets=(cond_id,), token=stmt.token)
            self.loop_stack.pop()

            self.start(exit_id)
            return

        if stmt.op == "return":
            self.terminate("return", stmt.exprs, token=stmt.token)
            return
        if stmt.op == "break":
            if not self.loop_stack:
                raise LoweringError("break outside CFG loop", stmt.token)
            self.terminate("jump", targets=(self.loop_stack[-1][0],), token=stmt.token)
            return
        if stmt.op == "continue":
            if not self.loop_stack:
                raise LoweringError("continue outside CFG loop", stmt.token)
            self.terminate("jump", targets=(self.loop_stack[-1][1],), token=stmt.token)
            return
        if stmt.op == "block":
            self.lower_block(stmt.blocks[0])
            return

        self.emit(stmt)

    def finish(self, name, params, return_type, body, token=None) -> CFGFunction:
        entry = self.new_block()
        self.start(entry)
        self.lower_block(body)
        if self.current is not None:
            self.terminate("return", token=token)
        blocks = tuple(
            BasicBlock(i, tuple(b["instructions"]),
                       b["terminator"] or Terminator("unreachable"))
            for i, b in enumerate(self.blocks)
        )
        function = CFGFunction(name, tuple(params), return_type, entry, blocks, token)
        verify_cfg_function(function)
        return function


def verify_cfg_function(function: CFGFunction) -> None:
    """Check block identity, terminator arity, and all control-flow targets."""
    if not function.blocks:
        raise LoweringError("CFG function must contain at least one block", function.token)
    ids = [block.id for block in function.blocks]
    if len(ids) != len(set(ids)):
        raise LoweringError("duplicate basic block ID", function.token)
    known = set(ids)
    if function.entry not in known:
        raise LoweringError("entry block does not exist", function.token)

    for block in function.blocks:
        term = block.terminator
        if term is None:
            raise LoweringError(f"basic block {block.id} has no terminator", function.token)
        expected = {"jump": (0, 1), "branch": (1, 2),
                    "return": (0, 0), "unreachable": (0, 0)}
        if term.op not in expected:
            raise LoweringError(f"unknown terminator '{term.op}'", term.token)
        min_targets, max_targets = expected[term.op]
        if term.op == "return":
            if len(term.targets) != 0 or len(term.operands) > 1:
                raise LoweringError("return terminator has invalid shape", term.token)
        elif len(term.targets) != max_targets or len(term.operands) != min_targets:
            raise LoweringError(f"{term.op} terminator has invalid shape", term.token)
        if term.op == "branch" and term.operands[0].type_name != "bool":
            raise LoweringError("branch condition must be bool", term.token)
        for target in term.targets:
            if target not in known:
                raise LoweringError(f"branch target {target} does not exist", term.token)


def lower_function(function: IRFunction) -> CFGFunction:
    return CFGBuilder().finish(function.name, function.params, function.return_type,
                               function.body, function.token)


def lower_to_cfg(program: IRProgram) -> CFGProgram:
    functions = tuple(lower_function(fn) for fn in program.functions)
    entry = CFGBuilder().finish("__y_entry__", (), "void", program.body)
    return CFGProgram(functions, entry)


def verify_cfg(program: CFGProgram) -> None:
    if not isinstance(program, CFGProgram):
        raise LoweringError("root must be a CFGProgram")
    names = set()
    for function in (*program.functions, program.entry):
        if function.name in names:
            raise LoweringError(f"duplicate CFG function '{function.name}'", function.token)
        names.add(function.name)
        verify_cfg_function(function)
