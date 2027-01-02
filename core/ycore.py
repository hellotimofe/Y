"""Y core: deterministic lexer, Pratt parser, typed-AST-ready nodes, and interpreter.

This is an executable reference implementation of the v0 core grammar.
It is deliberately explicit about the supported subset; it is not yet the
production native compiler or the Y-written self-hosting compiler.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
import argparse
import pathlib
import sys

# Keep AST class identity shared when the CLI runs as __main__ and the
# semantic checker imports this module by its package name.
if __name__ == "__main__":
    sys.modules.setdefault("ycore", sys.modules[__name__])

@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int
    column: int

class YError(Exception):
    """A user-facing compiler error with a stable diagnostic identifier."""
    def __init__(self, message: str, token: Token | None = None, code: str = "Y0001"):
        self.message, self.token, self.code = message, token, code
        if token:
            super().__init__(f"{token.line}:{token.column}: {message}")
        else:
            super().__init__(message)


def format_diagnostic(error: YError, source: str, filename: str = "<source>") -> str:
    """Render a compact, caret-based diagnostic when a token location is known."""
    header = f"y[{error.code}]: {error.message}"
    token = error.token
    if token is None:
        return header
    lines = source.splitlines()
    if token.line < 1 or token.line > len(lines):
        return f"{header}\\n --> {filename}:{token.line}:{token.column}"
    line_text = lines[token.line - 1]
    return (f"{header}\\n --> {filename}:{token.line}:{token.column}\\n"
            f"  |\\n{token.line:>2} | {line_text}\\n"
            f"  | {' ' * max(0, token.column - 1)}^")

KEYWORDS = {"struct","let","var","fn","return","if","else","while","break","continue","true","false","null"}
MULTI = ("==","!=","<=",">=","&&","||","->")
SINGLE = set("(){}[],:;.+-*/%!<>=")

def lex(source: str) -> list[Token]:
    out=[]; i=0; line=1; col=1; n=len(source)
    def add(k,v,l,c): out.append(Token(k,v,l,c))
    while i<n:
        ch=source[i]
        if ch in " \t\r": i+=1; col+=1; continue
        if ch=="\n": i+=1; line+=1; col=1; continue
        if source.startswith("//",i):
            while i<n and source[i]!="\n": i+=1; col+=1
            continue
        if source.startswith("/*",i):
            sl,sc=line,col; i+=2; col+=2
            while i<n and not source.startswith("*/",i):
                if source[i]=="\n": line+=1; col=1; i+=1
                else: i+=1; col+=1
            if i>=n: raise YError("unterminated block comment",Token("EOF","",sl,sc))
            i+=2; col+=2; continue
        l,c=line,col
        if ch.isdigit():
            j=i
            while i<n and source[i].isdigit(): i+=1; col+=1
            add("INT",source[j:i],l,c); continue
        if ch.isalpha() or ch=="_":
            j=i
            while i<n and (source[i].isalnum() or source[i]=="_"): i+=1; col+=1
            v=source[j:i]; add(v.upper() if v in KEYWORDS else "IDENT",v,l,c); continue
        if ch=='"':
            i+=1; col+=1; chars=[]
            while i<n and source[i]!='"':
                if source[i]=="\n": raise YError("newline in string literal",Token("STRING","",l,c))
                if source[i]=="\\":
                    i+=1; col+=1
                    if i>=n: raise YError("unterminated escape",Token("STRING","",l,c))
                    esc=source[i]; mapping={"n":"\n","r":"\r","t":"\t","0":"\0",'"':'"',"\\":"\\"}
                    if esc not in mapping: raise YError(f"unknown escape \\{esc}",Token("STRING","",line,col))
                    chars.append(mapping[esc])
                else: chars.append(source[i])
                i+=1; col+=1
            if i>=n: raise YError("unterminated string",Token("STRING","",l,c))
            i+=1; col+=1; add("STRING","".join(chars),l,c); continue
        op=next((x for x in MULTI if source.startswith(x,i)),None)
        if op: add(op,op,l,c); i+=len(op); col+=len(op); continue
        if ch in SINGLE: add(ch,ch,l,c); i+=1; col+=1; continue
        raise YError(f"unexpected character {ch!r}",Token("INVALID",ch,l,c))
    out.append(Token("EOF","",line,col))
    return out

@dataclass(frozen=True, kw_only=True)
class Node:
    token: Token | None = None
@dataclass(frozen=True)
class Literal(Node): value: Any
@dataclass(frozen=True)
class Name(Node): value: str
@dataclass(frozen=True)
class Unary(Node): op: str; expr: Node
@dataclass(frozen=True)
class Binary(Node): op: str; left: Node; right: Node
@dataclass(frozen=True)
class Call(Node): callee: Node; args: tuple[Node,...]
@dataclass(frozen=True)
class TypeRef(Node): name: str; suffixes: tuple[str,...] = ()
@dataclass(frozen=True)
class Parameter(Node): name: str; type_ref: TypeRef | None = None
@dataclass(frozen=True)
class Binding(Node): name: str; mutable: bool; value: Node; type_ref: TypeRef | None = None
@dataclass(frozen=True)
class Assign(Node): name: str; value: Node
@dataclass(frozen=True)
class ArrayLiteral(Node): items: tuple[Node,...]
@dataclass(frozen=True)
class Index(Node): target: Node; index: Node
@dataclass(frozen=True)
class IndexAssign(Node): target: Node; index: Node; value: Node
@dataclass(frozen=True)
class StructDecl(Node): name: str; fields: tuple[tuple[str,TypeRef],...]
@dataclass(frozen=True)
class StructLiteral(Node): name: str; fields: tuple[tuple[str,Node],...]
@dataclass(frozen=True)
class Field(Node): target: Node; name: str
@dataclass(frozen=True)
class FieldAssign(Node): target: Node; name: str; value: Node
@dataclass(frozen=True)
class Block(Node): statements: tuple[Node,...]
@dataclass(frozen=True)
class If(Node): condition: Node; yes: Block; no: Block | None
@dataclass(frozen=True)
class While(Node): condition: Node; body: Block
@dataclass(frozen=True)
class Function(Node): name: str; params: tuple[Parameter,...]; body: Block; return_type: TypeRef | None = None
@dataclass(frozen=True)
class Return(Node): value: Node | None
@dataclass(frozen=True)
class ExprStmt(Node): expr: Node
@dataclass(frozen=True)
class Break(Node): pass
@dataclass(frozen=True)
class Continue(Node): pass

class Parser:
    PRECEDENCE={"=":1,"||":2,"&&":3,"==":4,"!=":4,"<":5,"<=":5,">":5,">=":5,"+":6,"-":6,"*":7,"/":7,"%":7}
    def __init__(self,tokens): self.t=tokens; self.i=0
    def peek(self): return self.t[self.i]
    def take(self): x=self.peek(); self.i+=1; return x
    def accept(self,k):
        if self.peek().kind==k: return self.take()
        return None
    def expect(self,k):
        x=self.accept(k)
        if x is None: raise YError(f"expected {k}, got {self.peek().kind}",self.peek())
        return x
    def parse(self):
        xs=[]
        while self.peek().kind!="EOF": xs.append(self.statement())
        return Block(tuple(xs))
    def block(self):
        self.expect("{"); xs=[]
        while self.peek().kind not in ("}","EOF"): xs.append(self.statement())
        self.expect("}"); return Block(tuple(xs))
    def type_ref(self):
        name=self.expect("IDENT").value
        suffixes=[]
        while True:
            if self.accept("["):
                self.expect("]"); suffixes.append("[]")
            elif self.accept("?"): suffixes.append("?")
            else: break
        return TypeRef(name,tuple(suffixes))
    def statement(self):
        start = self.peek()
        node = self._statement()
        if isinstance(node, Node) and node.token is None:
            object.__setattr__(node, 'token', start)
        return node
    def _statement(self):
        k=self.peek().kind
        if k in ("LET","VAR"):
            mutable=self.take().kind=="VAR"; name=self.expect("IDENT").value
            annotation=self.type_ref() if self.accept(":") else None
            self.expect("="); value=self.expr(); self.expect(";")
            return Binding(name,mutable,value,annotation)
        if k=="STRUCT":
            self.take(); name=self.expect("IDENT").value; self.expect("{"); fields=[]
            while self.peek().kind not in ("}","EOF"):
                field_name=self.expect("IDENT").value; self.expect(":"); field_type=self.type_ref()
                fields.append((field_name,field_type))
                if not self.accept(","): self.accept(";")
            self.expect("}"); return StructDecl(name,tuple(fields))
        if k=="FN":
            self.take(); name=self.expect("IDENT").value; self.expect("("); ps=[]
            if self.peek().kind!=")":
                pname=self.expect("IDENT").value
                ptype=self.type_ref() if self.accept(":") else None
                ps.append(Parameter(pname,ptype))
                while self.accept(","):
                    pname=self.expect("IDENT").value
                    ptype=self.type_ref() if self.accept(":") else None
                    ps.append(Parameter(pname,ptype))
            self.expect(")")
            result=self.type_ref() if self.accept("->") else None
            body=self.block(); return Function(name,tuple(ps),body,result)
        if k=="RETURN":
            self.take(); v=None if self.peek().kind==";" else self.expr(); self.expect(";"); return Return(v)
        if k=="IF":
            self.take(); self.expect("("); cond=self.expr(); self.expect(")"); yes=self.block()
            no=None
            if self.accept("ELSE"): no=self.block() if self.peek().kind=="{" else Block((self.statement(),))
            return If(cond,yes,no)
        if k=="WHILE":
            self.take(); self.expect("("); cond=self.expr(); self.expect(")"); return While(cond,self.block())
        if k=="BREAK": self.take(); self.expect(";"); return Break()
        if k=="CONTINUE": self.take(); self.expect(";"); return Continue()
        if k=="{": return self.block()
        e=self.expr()
        if self.accept("="):
            v=self.expr(); self.expect(";")
            if isinstance(e,Name): return Assign(e.value,v)
            if isinstance(e,Index): return IndexAssign(e.target,e.index,v)
            if isinstance(e,Field): return FieldAssign(e.target,e.name,v)
            raise YError("assignment target must be a variable, array element, or struct field",self.peek())
        self.expect(";"); return ExprStmt(e)
    def expr(self,minp=1):
        start = self.peek()
        node = self._expr(minp)
        if isinstance(node, Node) and node.token is None:
            object.__setattr__(node, 'token', start)
        return node
    def _expr(self,minp=1):
        left=self.prefix()
        while self.peek().kind in self.PRECEDENCE and self.PRECEDENCE[self.peek().kind]>=minp:
            op=self.take().kind; p=self.PRECEDENCE[op]
            right=self.expr(p if op=="=" else p+1)
            if op=="=":
                if isinstance(left,Name): left=Assign(left.value,right)
                elif isinstance(left,Index): left=IndexAssign(left.target,left.index,right)
                elif isinstance(left,Field): left=FieldAssign(left.target,left.name,right)
                else: raise YError("assignment target must be a name, array element, or struct field",self.peek())
            else: left=Binary(op,left,right)
        return left
    def prefix(self):
        t=self.take(); k=t.kind
        if k=="INT": x=Literal(int(t.value))
        elif k=="STRING": x=Literal(t.value)
        elif k=="TRUE": x=Literal(True)
        elif k=="FALSE": x=Literal(False)
        elif k=="NULL": x=Literal(None)
        elif k=="IDENT": x=Name(t.value)
        elif k=="[":
            items=[]
            if self.peek().kind!="]":
                items.append(self.expr())
                while self.accept(","):
                    if self.peek().kind=="]": break
                    items.append(self.expr())
            self.expect("]"); x=ArrayLiteral(tuple(items))
        elif k in ("!","-"): x=Unary(k,self.expr(8))
        elif k=="(": x=self.expr(); self.expect(")")
        else: raise YError(f"expected expression, got {k}",t)
        while True:
            if self.accept("."):
                x=Field(x,self.expect("IDENT").value)
            elif isinstance(x,Name) and self.accept("{"):
                fields=[]
                if self.peek().kind!="}":
                    while True:
                        field_name=self.expect("IDENT").value; self.expect(":"); fields.append((field_name,self.expr()))
                        if not self.accept(","): break
                self.expect("}"); x=StructLiteral(x.value,tuple(fields))
            elif self.accept("("):
                args=[]
                if self.peek().kind!=")":
                    args.append(self.expr())
                    while self.accept(","): args.append(self.expr())
                self.expect(")"); x=Call(x,tuple(args))
            elif self.accept("["):
                index=self.expr(); self.expect("]"); x=Index(x,index)
            else: break
        return x

class YStruct:
    def __init__(self,name,fields): self.name=name; self.fields=fields

class Scope:
    def __init__(self,parent=None): self.parent=parent; self.values={}
    def define(self,n,v,m):
        if n in self.values: raise YError(f"duplicate declaration '{n}'")
        self.values[n]=[v,m]
    def cell(self,n):
        if n in self.values: return self.values[n]
        if self.parent: return self.parent.cell(n)
        raise YError(f"unknown name '{n}'")
    def get(self,n): return self.cell(n)[0]
    def set(self,n,v):
        c=self.cell(n)
        if not c[1]: raise YError(f"cannot assign immutable binding '{n}'")
        c[0]=v

class _Return(Exception):
    def __init__(self,v): self.value=v
class _Break(Exception): pass
class _Continue(Exception): pass

class YFunction:
    def __init__(self,node,closure,vm): self.node=node; self.closure=closure; self.vm=vm
    def __call__(self,args):
        if len(args)!=len(self.node.params): raise YError(f"{self.node.name} expects {len(self.node.params)} arguments, got {len(args)}")
        s=Scope(self.closure)
        for p,v in zip(self.node.params,args): s.define(p.name,v,False)
        try: self.vm.run_block(self.node.body,s)
        except _Return as r: return r.value
        return None

class VM:
    def __init__(self): self.output=[]
    def run(self,tree):
        s=Scope(); s.define("print",lambda *xs:self.output.append("".join(map(self.display,xs))),False)
        s.define("len",lambda value: len(value.encode("utf-8")),False)
        self.run_block(tree,s); return "".join(self.output)
    def display(self,x): return "null" if x is None else ("true" if x is True else "false" if x is False else str(x))
    def run_block(self,b,s):
        for st in b.statements: self.stmt(st,s)
    def stmt(self,n,s):
        if isinstance(n,Binding): s.define(n.name,self.eval(n.value,s),n.mutable)
        elif isinstance(n,Assign): s.set(n.name,self.eval(n.value,s))
        elif isinstance(n,Function): s.define(n.name,YFunction(n,s,self),False)
        elif isinstance(n,StructDecl): s.define(n.name,("struct",n.name),False)
        elif isinstance(n,FieldAssign):
            target=self.eval(n.target,s)
            if not isinstance(target,YStruct): raise YError("field assignment requires a struct")
            if n.name not in target.fields: raise YError(f"struct '{target.name}' has no field '{n.name}'")
            target.fields[n.name]=self.eval(n.value,s)
        elif isinstance(n,IndexAssign): self.eval(n,s)
        elif isinstance(n,ExprStmt):
            if isinstance(n.expr,(Assign,IndexAssign,FieldAssign)): self.stmt(n.expr,s)
            else: self.eval(n.expr,s)
        elif isinstance(n,Block): self.run_block(n,Scope(s))
        elif isinstance(n,Return): raise _Return(None if n.value is None else self.eval(n.value,s))
        elif isinstance(n,If):
            condition=self.eval(n.condition,s)
            if not isinstance(condition,bool): raise YError("if condition must be bool")
            branch=n.yes if condition else n.no
            if branch: self.run_block(branch,Scope(s))
        elif isinstance(n,While):
            while True:
                c=self.eval(n.condition,s)
                if not isinstance(c,bool): raise YError("while condition must be bool")
                if not c: break
                try: self.run_block(n.body,Scope(s))
                except _Continue: continue
                except _Break: break
        elif isinstance(n,Break): raise _Break()
        elif isinstance(n,Continue): raise _Continue()
        else: raise YError(f"unsupported statement {type(n).__name__}")
    def eval(self,n,s):
        if isinstance(n,Literal): return n.value
        if isinstance(n,Name): return s.get(n.value)
        if isinstance(n,Unary):
            v=self.eval(n.expr,s)
            if n.op=="!" and isinstance(v,bool): return not v
            if n.op=="-" and isinstance(v,int) and not isinstance(v,bool): return -v
            raise YError(f"invalid operand for unary {n.op}")
        if isinstance(n,Binary):
            a=self.eval(n.left,s)
            if n.op=="&&":
                if not isinstance(a,bool): raise YError("&& requires bool operands")
                return a and self.require_bool(self.eval(n.right,s))
            if n.op=="||":
                if not isinstance(a,bool): raise YError("|| requires bool operands")
                return a or self.require_bool(self.eval(n.right,s))
            b=self.eval(n.right,s)
            if n.op in ("+","-","*","/","%"):
                if type(a) not in (int,str) or type(b) is not type(a) or (n.op!="+" and type(a) is str): raise YError(f"invalid operands for {n.op}")
                if n.op=="+": return a+b
                if n.op=="-": return a-b
                if n.op=="*": return a*b
                if b==0: raise YError("division by zero")
                return a//b if n.op=="/" else a%b
            if n.op in ("==","!="): return a==b if n.op=="==" else a!=b
            if type(a) is not type(b) or type(a) not in (int,str): raise YError(f"invalid operands for {n.op}")
            return {"<":a<b,"<=":a<=b,">":a>b,">=":a>=b}[n.op]
        if isinstance(n,StructLiteral):
            descriptor=s.get(n.name)
            if not (isinstance(descriptor,tuple) and descriptor[0]=="struct"): raise YError(f"'{n.name}' is not a struct type")
            return YStruct(n.name,{name:self.eval(value,s) for name,value in n.fields})
        if isinstance(n,Field):
            target=self.eval(n.target,s)
            if not isinstance(target,YStruct): raise YError("field access requires a struct")
            if n.name not in target.fields: raise YError(f"struct '{target.name}' has no field '{n.name}'")
            return target.fields[n.name]
        if isinstance(n,ArrayLiteral):
            return [self.eval(item,s) for item in n.items]
        if isinstance(n,Index):
            target=self.eval(n.target,s); index=self.eval(n.index,s)
            if not isinstance(target,list): raise YError("indexing requires an array")
            if type(index) is not int: raise YError("array index must be an integer")
            if index < 0 or index >= len(target): raise YError(f"array index {index} out of bounds for length {len(target)}")
            return target[index]
        if isinstance(n,IndexAssign):
            target=self.eval(n.target,s); index=self.eval(n.index,s); value=self.eval(n.value,s)
            if not isinstance(target,list): raise YError("indexed assignment requires an array")
            if type(index) is not int: raise YError("array index must be an integer")
            if index < 0 or index >= len(target): raise YError(f"array index {index} out of bounds for length {len(target)}")
            target[index]=value; return value
        if isinstance(n,Call):
            f=self.eval(n.callee,s)
            if not callable(f): raise YError("value is not callable")
            return f([self.eval(x,s) for x in n.args]) if isinstance(f,YFunction) else f(*[self.eval(x,s) for x in n.args])
        raise YError(f"unsupported expression {type(n).__name__}")
    def require_bool(self,x):
        if not isinstance(x,bool): raise YError("logical operator requires bool")
        return x

def compile_and_run(source: str) -> str:
    tree = Parser(lex(source)).parse()
    from typecheck import check_types
    check_types(tree)
    return VM().run(tree)

def main(argv=None):
    ap=argparse.ArgumentParser(prog="ycore",description="Y reference core interpreter")
    ap.add_argument("file",help="Y source file")
    ap.add_argument("--check",action="store_true",help="lex and parse without executing")
    ns=ap.parse_args(argv)
    try:
        source=pathlib.Path(ns.file).read_text(encoding="utf-8")
        tree=Parser(lex(source)).parse()
        from typecheck import check_types
        check_types(tree)
        if not ns.check: sys.stdout.write(VM().run(tree))
    except OSError as e:
        print(f"y[Y0002]: {e}",file=sys.stderr); return 1
    except YError as e:
        print(format_diagnostic(e, source if "source" in locals() else "", ns.file),file=sys.stderr)
        return 1
    return 0

if __name__=="__main__": raise SystemExit(main())
