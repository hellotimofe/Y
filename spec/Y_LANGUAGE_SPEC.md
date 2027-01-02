# Y Language Specification — Working Core

**Status:** normative design baseline for implementation; not a claim that every feature is implemented.
**Version:** 0.8 draft

This document establishes one coherent language contract so the Python-hosted frontend, typed AST, IR/C backend, direct native backend, and Y-written bootstrap compiler can converge on the same syntax and semantics.

## 1. Design principles

- One source language and one grammar; backends may support documented subsets.
- UTF-8 source, deterministic lexing, explicit source spans, stable diagnostics.
- Static types, lexical scope, explicit mutability, predictable evaluation order.
- No implicit conversion that can silently lose information.
- The canonical AST is the boundary between parsing, semantic analysis, optimization, and code generation.
- Unsupported features must fail with a clear diagnostic, never silently compile differently.

## 2. Source layout

A source file is UTF-8 text. A program consists of zero or more top-level declarations. Semicolons terminate simple statements; a newline may terminate a statement only where the grammar makes the boundary unambiguous. Braces delimit blocks.

Comments:
- `// ...` line comment
- `/* ... */` block comment; nesting is not required in the first release

Identifiers use ASCII letters or underscore initially, followed by ASCII letters, digits, or underscore. Unicode identifiers are deferred; Unicode string contents are supported.

## 3. Lexical tokens

Keywords:
`let`, `var`, `fn`, `return`, `if`, `else`, `while`, `for`, `in`, `break`, `continue`, `true`, `false`, `null`, `struct`, `enum`, `import`, `as`.

Punctuation:
`(` `)` `{` `}` `[` `]` `,` `:` `;` `.` `->`.

Operators, from lowest to highest precedence:
1. `=` (right-associative assignment; statement context only)
2. `||`
3. `&&`
4. `==` `!=`
5. `<` `<=` `>` `>=`
6. `+` `-`
7. `*` `/` `%`
8. unary `!` `-`
9. calls and indexing

Integer literals are decimal in the core. Hexadecimal and binary literals may be added without changing decimal semantics. String escapes include `\\n`, `\\r`, `\\t`, `\\0`, `\\\\`, and `\"`. Interpolated strings use `${expression}`; interpolation expressions are evaluated left-to-right.

## 4. Types

Core types:
- `i32`, `i64`: signed integers
- `u8`: unsigned byte
- `bool`
- `str`: immutable UTF-8 string value
- `void`: function result only
- `T[]`: dynamically sized array of T
- `T?`: optional T

Type inference is permitted for local bindings when an initializer exists. Integer literals are inferred as `i32` when representable, otherwise `i64`; an explicit annotation controls the target type. Integer overflow behavior must be defined per operation and target; the initial safe profile traps on checked overflow. No implicit bool/integer conversion is allowed.

## 5. Grammar (EBNF)

```ebnf
program       = { declaration } ;
declaration   = function_decl | struct_decl | enum_decl | statement ;
function_decl = "fn", identifier, "(", [ parameters ], ")", [ "->", type ], block ;
parameters    = parameter, { ",", parameter } ;
parameter     = identifier, ":", type ;
struct_decl   = "struct", identifier, "{", [ fields ], "}" ;
fields        = field, { ",", field }, [ "," ] ;
field         = identifier, ":", type ;
enum_decl     = "enum", identifier, "{", identifier, { ",", identifier }, [ "," ], "}" ;
statement     = binding | assignment | return_stmt | if_stmt | while_stmt
              | break_stmt | continue_stmt | expr_stmt | block ;
binding       = ("let" | "var"), identifier, [ ":", type ], "=", expression, ";" ;
assignment    = expression, "=", expression, ";" ;
return_stmt   = "return", [ expression ], ";" ;
if_stmt       = "if", "(", expression, ")", block, [ "else", (block | if_stmt) ] ;
while_stmt    = "while", "(", expression, ")", block ;
break_stmt    = "break", ";" ;
continue_stmt = "continue", ";" ;
expr_stmt     = expression, ";" ;
block         = "{", { statement | declaration }, "}" ;
type          = identifier, { "[]" | "?" } ;
expression    = logical_or ;
logical_or    = logical_and, { "||", logical_and } ;
logical_and   = equality, { "&&", equality } ;
equality      = comparison, { ("==" | "!="), comparison } ;
comparison    = term, { ("<" | "<=" | ">" | ">="), term } ;
term          = factor, { ("+" | "-"), factor } ;
factor        = unary, { ("*" | "/" | "%"), unary } ;
unary         = { "!" | "-" }, postfix ;
postfix       = primary, { call_suffix | index_suffix | member_suffix } ;
call_suffix   = "(", [ arguments ], ")" ;
index_suffix  = "[", expression, "]" ;
member_suffix = ".", identifier ;
arguments     = expression, { ",", expression } ;
primary       = integer | string | "true" | "false" | "null"
              | identifier | "(", expression, ")" ;
```

This grammar is intentionally a stable core. Array literals, `for/in`, imports, closures, generics, pattern matching, exceptions, and concurrency require separate versioned grammar additions and tests.

## 6. Binding and mutability

- `let` creates an immutable binding; reassignment is a semantic error.
- `var` creates a mutable binding.
- Names resolve to the nearest enclosing lexical scope.
- A binding is visible from its declaration onward; use-before-declaration is an error.
- Duplicate names in the same scope are errors. Shadowing an outer scope is allowed.
- Function parameters are immutable unless a future parameter-mutability syntax is introduced.

## 7. Functions and control flow

Functions have typed parameters and a declared or inferred return type. A function with no value return has type `void`. All reachable paths in a non-void function must return a value of the declared type. `break` and `continue` are valid only inside loops. Conditions must have type `bool`. Logical operators short-circuit. Operands are evaluated left-to-right.

## 8. Strings and arrays

Strings are immutable UTF-8 values. `len(value)` returns the UTF-8 byte length, not the Unicode scalar count; Unicode scalar iteration is a separate API and is not implemented in the current core. Indexing returns a byte only if explicitly specified by a future API. Concatenation creates a new string. Interpolation converts only values with a defined display representation. The Linux x86-64 stack-home prototype represents each native string as a pointer to an 8-byte UTF-8 byte-length header followed immediately by its payload bytes (and a trailing zero sentinel for debugging/compatibility). Native length, equality, concatenation, and printing use the stored byte length, so embedded NUL bytes are preserved. This is an implementation detail, not a promised public ABI. The allocated-register emitter, Windows backend, and complete string parameter/return ABI are not yet implemented; concatenation allocations currently live until process exit.

Arrays are homogeneous, mutable containers in the initial runtime design. Indexes are integer values; bounds checks are mandatory in the safe profile. Array allocation and mutation must be explicit in the runtime/IR contract.

## 9. Semantic analysis

The semantic pass must:
1. Build lexical scopes and a symbol table.
2. Resolve identifiers and function calls.
3. Assign a type to every expression and declaration.
4. Validate operator operand types and function signatures.
5. Check mutability, return completeness, loop-control placement, and entry-point rules.
6. Produce structured diagnostics with file, start/end line and column, stable code, and message.

No backend should independently reinterpret source-level types.

## 10. Canonical AST contract

Every node carries a source span. Required node families:
- declarations: Function, Parameter, Binding, Struct, Enum
- statements: Block, Assignment, Return, If, While, Break, Continue, ExpressionStatement
- expressions: Integer, String, Boolean, Null, Name, Unary, Binary, Call, Index, Member
- type nodes: NamedType, ArrayType, OptionalType

AST nodes are immutable after construction. Semantic information (resolved symbol, inferred type, constant value) is stored in side tables keyed by stable node identity or in a distinct typed-AST layer; parsing must not mutate syntax nodes.

## 11. Backend contract

Backends consume typed AST or typed IR, never raw token streams. Each backend publishes a feature capability table. A backend must reject unsupported typed nodes before writing output. The C backend must escape strings and identifiers safely. The direct ELF backend must document its ABI, supported types, calling convention, memory model, and syscall surface.

## 12. Diagnostics and conformance

Diagnostics have stable codes (for example `E1001` syntax, `E2001` unknown name, `E2002` type mismatch, `E2003` immutable assignment, `E3001` unsupported backend feature). Tests must cover positive programs, negative programs, exact diagnostics, and backend output. Conformance is reported per feature and backend, not as a single unqualified pass.

## 13. Compatibility policy

Grammar and semantic changes are versioned. A release may not silently change operator precedence, mutability, integer width, string encoding, or evaluation order. Experimental syntax is marked as such and must not be relied on by stable programs.
