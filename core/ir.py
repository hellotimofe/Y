"""Typed, target-independent intermediate representation for the Y reference core.

This first IR slice deliberately covers scalar expressions and structured control
flow. Arrays and structs remain in the reference interpreter and are rejected by
this lowering pass until their storage and ABI semantics are specified.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ycore import (
    ArrayLiteral, Assign, Binary, Binding, Block, Break, Call, Continue, ExprStmt, Field,
    FieldAssign, Function, If, Index, IndexAssign, Literal, Name, Node,
    Return, StructDecl, StructLiteral, Unary, While, YError,
)
from typecheck import check_types


SCALAR_TYPES = {"int", "string", "bool", "void", "null", "unknown", "function"}


@dataclass(frozen=True)
class IRExpr:
    op: str
    type_name: str
    args: tuple["IRExpr", ...] = ()
    value: Any = None
    token: Any = None


@dataclass(frozen=True)
class IRStmt:
    op: str
    exprs: tuple[IRExpr, ...] = ()
    blocks: tuple["IRBlock", ...] = ()
    name: str | None = None
    mutable: bool = False
    token: Any = None


@dataclass(frozen=True)
class IRBlock:
    statements: tuple[IRStmt, ...]


@dataclass(frozen=True)
class IRFunction:
    name: str
    params: tuple[tuple[str, str], ...]
    return_type: str
    body: IRBlock
    token: Any = None


@dataclass(frozen=True)
class IRProgram:
    functions: tuple[IRFunction, ...]
    body: IRBlock


class LoweringError(YError):
    def __init__(self, message: str, token=None):
        super().__init__("IR lowering: " + message, token=token, code="Y3001")


class Lowerer:
    def __init__(self):
        self.scopes: list[dict[str, str]] = [{}]
        self.functions: dict[str, tuple[tuple[str, ...], str]] = {}
        self.structs: set[str] = set()

    def push(self):
        self.scopes.append({})

    def pop(self):
        self.scopes.pop()

    def define(self, name: str, type_name: str):
        if name in self.scopes[-1]:
            raise LoweringError(f"duplicate binding '{name}'")
        self.scopes[-1][name] = type_name

    def lookup(self, name: str) -> str:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        if name in {"print", "len"}:
            return "function"
        if name in self.functions:
            return "function"
        raise LoweringError(f"unknown name '{name}'")

    def lower(self, tree: Block) -> IRProgram:
        check_types(tree)
        # Predeclare functions and structs so forward references have stable symbols.
        for stmt in tree.statements:
            if isinstance(stmt, Function):
                params = tuple(self.annotation(p.type_ref) for p in stmt.params)
                result = self.annotation(stmt.return_type)
                self.functions[stmt.name] = (params, result)
            elif isinstance(stmt, StructDecl):
                self.structs.add(stmt.name)
        functions = []
        ordinary = []
        for stmt in tree.statements:
            if isinstance(stmt, Function):
                functions.append(self.function(stmt))
            elif isinstance(stmt, StructDecl):
                continue
            else:
                ordinary.append(stmt)
        self.define("print", "function")
        body = self.block(Block(tuple(ordinary)), new_scope=False)
        program = IRProgram(tuple(functions), body)
        verify_ir(program)
        return program

    @staticmethod
    def annotation(ref) -> str:
        if ref is None:
            return "unknown"
        names = {"i32": "int", "i64": "int", "u8": "int",
                 "str": "string", "bool": "bool", "void": "void"}
        base = names.get(ref.name, ref.name)
        for suffix in ref.suffixes:
            base = f"array[{base}]" if suffix == "[]" else f"{base}?"
        return base

    def function(self, node: Function) -> IRFunction:
        params = tuple((p.name, self.annotation(p.type_ref)) for p in node.params)
        self.push()
        try:
            for name, typ in params:
                self.define(name, typ)
            body = self.block(node.body, new_scope=False)
        finally:
            self.pop()
        declared_result = self.functions[node.name][1]
        if declared_result == "unknown":
            returned = self.return_types(body)
            inferred = returned[0] if returned and all(x == returned[0] for x in returned) else (
                "void" if not returned else "unknown")
            declared_result = inferred
            self.functions[node.name] = (self.functions[node.name][0], inferred)
        return IRFunction(node.name, params, declared_result, body, node.token)

    @staticmethod
    def return_types(body: IRBlock) -> list[str]:
        found = []
        for stmt in body.statements:
            if stmt.op == "return":
                found.append(stmt.exprs[0].type_name if stmt.exprs else "void")
            for child in stmt.blocks:
                found.extend(Lowerer.return_types(child))
        return found

    def block(self, node: Block, new_scope=True) -> IRBlock:
        if new_scope:
            self.push()
        try:
            return IRBlock(tuple(self.stmt(s) for s in node.statements))
        finally:
            if new_scope:
                self.pop()

    def stmt(self, node: Node) -> IRStmt:
        if isinstance(node, Binding):
            value = self.expr(node.value)
            typ = self.annotation(node.type_ref) if node.type_ref else value.type_name
            self.define(node.name, typ)
            return IRStmt("let", (value,), name=node.name,
                          mutable=node.mutable, token=node.token)
        if isinstance(node, Assign):
            typ = self.lookup(node.name)
            return IRStmt("store", (IRExpr("name", typ, value=node.name, token=node.token),
                                    self.expr(node.value)), token=node.token)
        if isinstance(node, ExprStmt):
            if isinstance(node.expr, (Assign, IndexAssign, FieldAssign)):
                return self.stmt(node.expr)
            return IRStmt("eval", (self.expr(node.expr),), token=node.token)
        if isinstance(node, Return):
            values = () if node.value is None else (self.expr(node.value),)
            return IRStmt("return", values, token=node.token)
        if isinstance(node, If):
            cond = self.expr(node.condition)
            yes = self.block(node.yes)
            no = self.block(node.no) if node.no else IRBlock(())
            return IRStmt("if", (cond,), (yes, no), token=node.token)
        if isinstance(node, While):
            cond = self.expr(node.condition)
            return IRStmt("while", (cond,), (self.block(node.body),), token=node.token)
        if isinstance(node, Break):
            return IRStmt("break", token=node.token)
        if isinstance(node, Continue):
            return IRStmt("continue", token=node.token)
        if isinstance(node, Block):
            return IRStmt("block", blocks=(self.block(node),), token=node.token)
        if isinstance(node, (StructDecl,)):
            return IRStmt("type_decl", name=node.name, token=node.token)
        if isinstance(node, (IndexAssign, FieldAssign)):
            raise LoweringError("array and struct mutation are not yet lowered", node.token)
        raise LoweringError(f"unsupported statement {type(node).__name__}", node.token)

    def expr(self, node: Node) -> IRExpr:
        if isinstance(node, Literal):
            typ = "null" if node.value is None else (
                "bool" if isinstance(node.value, bool) else
                "int" if isinstance(node.value, int) else "string")
            return IRExpr("const", typ, value=node.value, token=node.token)
        if isinstance(node, Name):
            return IRExpr("name", self.lookup(node.value),
                          value=node.value, token=node.token)
        if isinstance(node, Unary):
            arg = self.expr(node.expr)
            return IRExpr("not" if node.op == "!" else "neg",
                          "bool" if node.op == "!" else "int",
                          (arg,), token=node.token)
        if isinstance(node, Binary):
            left, right = self.expr(node.left), self.expr(node.right)
            typ = "bool" if node.op in ("&&", "||", "==", "!=", "<", "<=", ">", ">=") else (
                "string" if node.op == "+" and left.type_name == "string" else "int")
            return IRExpr("binary:" + node.op, typ, (left, right), token=node.token)
        if isinstance(node, Call):
            callee = self.expr(node.callee)
            args = tuple(self.expr(arg) for arg in node.args)
            result = "void"
            if isinstance(node.callee, Name) and node.callee.value == "len":
                result = "int"
            elif isinstance(node.callee, Name) and node.callee.value in self.functions:
                result = self.functions[node.callee.value][1]
            return IRExpr("call", result, (callee,) + args, token=node.token)
        if isinstance(node, (ArrayLiteral, Index, Field, StructLiteral)):
            raise LoweringError("arrays and structs are not yet lowered", node.token)
        raise LoweringError(f"unsupported expression {type(node).__name__}", node.token)


def verify_ir(program: IRProgram) -> None:
    """Validate IR shape, operand types, and structured control-flow invariants."""
    if not isinstance(program, IRProgram):
        raise LoweringError("root must be an IRProgram")

    def expr(value: IRExpr):
        if not isinstance(value, IRExpr):
            raise LoweringError("expression operand is not an IRExpr")
        if value.type_name not in SCALAR_TYPES and not value.type_name.startswith(("array[", "struct:")):
            raise LoweringError(f"unknown IR type '{value.type_name}'", value.token)
        arity = {"const": 0, "name": 0, "not": 1, "neg": 1}
        if value.op in arity and len(value.args) != arity[value.op]:
            raise LoweringError(f"{value.op} expects {arity[value.op]} operands", value.token)
        if value.op.startswith("binary:") and len(value.args) != 2:
            raise LoweringError("binary operation expects two operands", value.token)
        if value.op == "call" and not value.args:
            raise LoweringError("call requires a callee operand", value.token)
        for child in value.args:
            expr(child)

    def block(value: IRBlock, loop_depth=0):
        if not isinstance(value, IRBlock):
            raise LoweringError("control-flow body must be an IRBlock")
        for stmt in value.statements:
            if stmt.op not in {"let", "store", "eval", "return", "if", "while",
                               "break", "continue", "block", "type_decl"}:
                raise LoweringError(f"unknown IR instruction '{stmt.op}'", stmt.token)
            for item in stmt.exprs:
                expr(item)
            if stmt.op == "let" and (not stmt.name or len(stmt.exprs) != 1):
                raise LoweringError("let requires a name and one initializer", stmt.token)
            if stmt.op == "store" and len(stmt.exprs) != 2:
                raise LoweringError("store requires destination and value", stmt.token)
            if stmt.op == "if" and (len(stmt.exprs) != 1 or len(stmt.blocks) != 2):
                raise LoweringError("if requires a condition and two blocks", stmt.token)
            if stmt.op == "while" and (len(stmt.exprs) != 1 or len(stmt.blocks) != 1):
                raise LoweringError("while requires a condition and one body", stmt.token)
            if stmt.op in {"if", "while"} and stmt.exprs[0].type_name != "bool":
                raise LoweringError(f"{stmt.op} condition must be bool", stmt.token)
            if stmt.op == "store" and stmt.exprs[0].type_name != stmt.exprs[1].type_name:
                raise LoweringError("store source and destination types differ", stmt.token)
            if stmt.op in {"break", "continue"} and loop_depth == 0:
                raise LoweringError(f"{stmt.op} outside an IR loop", stmt.token)
            if stmt.op == "if":
                block(stmt.blocks[0], loop_depth)
                block(stmt.blocks[1], loop_depth)
            elif stmt.op == "while":
                block(stmt.blocks[0], loop_depth + 1)
            elif stmt.op == "block":
                if len(stmt.blocks) != 1:
                    raise LoweringError("block requires exactly one child block", stmt.token)
                block(stmt.blocks[0], loop_depth)

    names = set()
    for function in program.functions:
        if function.name in names:
            raise LoweringError(f"duplicate IR function '{function.name}'", function.token)
        names.add(function.name)
        for _, typ in function.params:
            if typ not in SCALAR_TYPES:
                raise LoweringError(f"unsupported IR parameter type '{typ}'", function.token)
        block(function.body)
    block(program.body)


def lower_to_ir(tree: Block) -> IRProgram:
    return Lowerer().lower(tree)
