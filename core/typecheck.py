"""Static semantic checks for the Y reference core.

The current surface language has inferred types (no type annotations yet).
Unknown parameter types are tracked conservatively and refined by use.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional

from ycore import (
    ArrayLiteral, Assign, Binary, Binding, Block, Break, Call, Continue, ExprStmt, Field, FieldAssign, Function, Index, IndexAssign, StructDecl, StructLiteral,
    If, Literal, Name, Node, Parameter, TypeRef, Return, Unary, While, YError,
)

@dataclass(frozen=True)
class Symbol:
    type_name: str
    mutable: bool = False
    params: tuple[str, ...] = ()
    return_type: str = "unknown"

class TypeChecker:
    def __init__(self):
        self.scopes: list[dict[str, Symbol]] = [{}]
        self.loop_depth = 0
        self.function_returns: list[list[str]] = []
        self.structs: dict[str, dict[str,str]] = {}
        self.current_node: Node | None = None

    def error(self, message: str):
        token = self.current_node.token if self.current_node is not None else None
        raise YError("type error: " + message, token=token, code="Y2001")

    def define(self, name: str, symbol: Symbol):
        scope = self.scopes[-1]
        if name in scope:
            self.error(f"duplicate declaration '{name}'")
        scope[name] = symbol

    def lookup(self, name: str) -> Symbol:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self.error(f"unknown name '{name}'")

    def push(self):
        self.scopes.append({})

    def pop(self):
        self.scopes.pop()

    @staticmethod
    def compatible(actual: str, expected: str) -> bool:
        return actual == expected or actual == "unknown" or expected == "unknown"

    def require(self, actual: str, expected: str, context: str):
        if not self.compatible(actual, expected):
            self.error(f"{context}: expected {expected}, got {actual}")

    def type_name(self, ref: TypeRef | None) -> str:
        if ref is None:
            return "unknown"
        aliases = {"i32":"int", "i64":"int", "u8":"int", "str":"string",
                   "bool":"bool", "void":"void"}
        base = aliases.get(ref.name, ref.name)
        if base not in ("int", "string", "bool", "void") and base not in self.structs:
            self.error(f"unknown declared type '{ref.name}'")
        for suffix in ref.suffixes:
            if suffix == "[]":
                base = f"array[{base}]"
            else:
                self.error(f"type suffix '{suffix}' is not implemented yet")
        return base

    def check(self, tree: Block):
        # print is a variadic built-in; its arguments may be any supported value.
        self.define("print", Symbol("function", False, ("variadic",), "void"))
        self.define("len", Symbol("function", False, ("string",), "int"))
        self.block(tree, new_scope=False)
        return tree

    def block(self, node: Block, new_scope=True):
        if new_scope:
            self.push()
        try:
            for statement in node.statements:
                self.stmt(statement)
        finally:
            if new_scope:
                self.pop()

    def stmt(self, node: Node):
        previous = self.current_node
        self.current_node = node
        try:
            return self._stmt(node)
        finally:
            self.current_node = previous

    def _stmt(self, node: Node):
        if isinstance(node, Binding):
            value_type = self.expr(node.value)
            declared = self.type_name(node.type_ref)
            if declared != "unknown":
                self.require(value_type, declared, f"initializer for '{node.name}'")
                value_type = declared
            self.define(node.name, Symbol(value_type, node.mutable))
        elif isinstance(node, StructDecl):
            if node.name in self.structs: self.error(f"duplicate struct '{node.name}'")
            fields={}
            for field_name, field_ref in node.fields:
                if field_name in fields: self.error(f"duplicate field '{field_name}' in struct '{node.name}'")
                fields[field_name]=self.type_name(field_ref)
            self.structs[node.name]=fields
            self.define(node.name,Symbol("struct:"+node.name))
        elif isinstance(node, FieldAssign):
            target_type=self.expr(node.target)
            if not target_type.startswith("struct:"): self.error("field assignment requires a struct")
            struct_name=target_type[7:]; fields=self.structs.get(struct_name,{})
            if node.name not in fields: self.error(f"struct '{struct_name}' has no field '{node.name}'")
            self.require(self.expr(node.value),fields[node.name],f"assignment to field '{node.name}'")
        elif isinstance(node, IndexAssign):
            target_type = self.expr(node.target)
            if not target_type.startswith("array[") or not target_type.endswith("]"):
                self.error("indexed assignment requires an array")
            self.require(self.expr(node.index), "int", "array index")
            element_type = target_type[6:-1]
            self.require(self.expr(node.value), element_type, "array element assignment")
        elif isinstance(node, Assign):
            symbol = self.lookup(node.name)
            if not symbol.mutable:
                self.error(f"cannot assign immutable binding '{node.name}'")
            value_type = self.expr(node.value)
            self.require(value_type, symbol.type_name, f"assignment to '{node.name}'")
        elif isinstance(node, Function):
            # Register before checking the body to permit direct recursion.
            parameter_types = tuple(self.type_name(p.type_ref) for p in node.params)
            declared_return = self.type_name(node.return_type)
            symbol = Symbol("function", False, parameter_types, declared_return)
            self.define(node.name, symbol)
            self.push()
            for parameter, parameter_type in zip(node.params, parameter_types):
                self.define(parameter.name, Symbol(parameter_type, False))
            self.function_returns.append([])
            try:
                self.block(node.body, new_scope=False)
                returns = self.function_returns[-1]
            finally:
                self.function_returns.pop()
                self.pop()
            if returns and any(not self.compatible(t, returns[0]) for t in returns[1:]):
                self.error(f"function '{node.name}' returns inconsistent types: {', '.join(returns)}")
            inferred_return = returns[0] if returns else "void"
            if declared_return != "unknown":
                for actual in returns:
                    self.require(actual, declared_return, f"return from '{node.name}'")
                result_type = declared_return
            else:
                result_type = inferred_return
            self.scopes[-1][node.name] = Symbol("function", False, symbol.params, result_type)
        elif isinstance(node, ExprStmt):
            if isinstance(node.expr, (Assign, IndexAssign, FieldAssign)):
                self.stmt(node.expr)
            else:
                self.expr(node.expr)
        elif isinstance(node, Block):
            self.block(node)
        elif isinstance(node, If):
            self.require(self.expr(node.condition), "bool", "if condition")
            self.block(node.yes)
            if node.no:
                self.block(node.no)
        elif isinstance(node, While):
            self.require(self.expr(node.condition), "bool", "while condition")
            self.loop_depth += 1
            try:
                self.block(node.body)
            finally:
                self.loop_depth -= 1
        elif isinstance(node, Return):
            if not self.function_returns:
                self.error("return outside a function")
            self.function_returns[-1].append("void" if node.value is None else self.expr(node.value))
        elif isinstance(node, (Break, Continue)):
            if self.loop_depth == 0:
                self.error(f"{'break' if isinstance(node, Break) else 'continue'} outside a loop")
        else:
            self.error(f"unsupported statement {type(node).__name__}")

    def expr(self, node: Node) -> str:
        previous = self.current_node
        self.current_node = node
        try:
            return self._expr(node)
        finally:
            self.current_node = previous

    def _expr(self, node: Node) -> str:
        if isinstance(node, Literal):
            if node.value is None: return "null"
            if isinstance(node.value, bool): return "bool"
            if isinstance(node.value, int): return "int"
            if isinstance(node.value, str): return "string"
        if isinstance(node, Name):
            return self.lookup(node.value).type_name
        if isinstance(node, StructLiteral):
            if node.name not in self.structs: self.error(f"unknown struct type '{node.name}'")
            expected=self.structs[node.name]; actual=dict(node.fields)
            if len(actual)!=len(node.fields): self.error(f"duplicate field in '{node.name}' initializer")
            missing=set(expected)-set(actual); extra=set(actual)-set(expected)
            if missing: self.error(f"missing fields for '{node.name}': {', '.join(sorted(missing))}")
            if extra: self.error(f"unknown fields for '{node.name}': {', '.join(sorted(extra))}")
            for field_name, value in node.fields:
                self.require(self.expr(value),expected[field_name],f"field '{field_name}' of '{node.name}'")
            return "struct:"+node.name
        if isinstance(node, Field):
            target_type=self.expr(node.target)
            if not target_type.startswith("struct:"): self.error("field access requires a struct")
            struct_name=target_type[7:]; fields=self.structs.get(struct_name,{})
            if node.name not in fields: self.error(f"struct '{struct_name}' has no field '{node.name}'")
            return fields[node.name]
        if isinstance(node, ArrayLiteral):
            if not node.items:
                self.error("cannot infer the element type of an empty array; add an explicit annotation")
            item_types = [self.expr(item) for item in node.items]
            first = item_types[0]
            if any(not self.compatible(item_type, first) for item_type in item_types[1:]):
                self.error("array literal elements must have one consistent type")
            return f"array[{first}]"
        if isinstance(node, Index):
            target_type = self.expr(node.target)
            self.require(self.expr(node.index), "int", "array index")
            if not target_type.startswith("array[") or not target_type.endswith("]"):
                self.error("indexing requires an array")
            return target_type[6:-1]
        if isinstance(node, Unary):
            operand = self.expr(node.expr)
            expected = "bool" if node.op == "!" else "int"
            self.require(operand, expected, f"unary {node.op}")
            return expected
        if isinstance(node, Binary):
            left = self.expr(node.left)
            right = self.expr(node.right)
            op = node.op
            if op in ("&&", "||"):
                self.require(left, "bool", f"left operand of {op}")
                self.require(right, "bool", f"right operand of {op}")
                return "bool"
            if op in ("==", "!="):
                if not self.compatible(left, right):
                    self.error(f"cannot compare {left} with {right}")
                return "bool"
            if op in ("<", "<=", ">", ">="):
                if left not in ("int", "string", "unknown") or right not in ("int", "string", "unknown"):
                    self.error(f"operator {op} requires matching int or string operands")
                if not self.compatible(left, right):
                    self.error(f"operator {op} cannot mix {left} and {right}")
                return "bool"
            if op == "+" and "string" in (left, right) and left in ("string", "unknown") and right in ("string", "unknown"):
                return "string"
            self.require(left, "int", f"left operand of {op}")
            self.require(right, "int", f"right operand of {op}")
            return "int"
        if isinstance(node, Call):
            callee_type = self.expr(node.callee)
            if callee_type != "function":
                self.error(f"attempt to call a {callee_type} value")
            if isinstance(node.callee, Name):
                symbol = self.lookup(node.callee.value)
                if symbol.params == ("variadic",):
                    for arg in node.args: self.expr(arg)
                    return "void"
                if len(node.args) != len(symbol.params):
                    self.error(f"{node.callee.value} expects {len(symbol.params)} arguments, got {len(node.args)}")
                for index, arg in enumerate(node.args):
                    actual = self.expr(arg)
                    expected = symbol.params[index]
                    self.require(actual, expected, f"argument {index + 1} of '{node.callee.value}'")
                return symbol.return_type
            for arg in node.args: self.expr(arg)
            return "unknown"
        self.error(f"unsupported expression {type(node).__name__}")
        return "unknown"


def check_types(tree: Block) -> Block:
    return TypeChecker().check(tree)
