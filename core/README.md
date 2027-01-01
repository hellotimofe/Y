# Y Core Reference Implementation

This directory-level milestone adds an executable reference implementation of the deliberately small Y core.

## Run

```sh
python3 ycore.py examples/hello.y
python3 ycore.py examples/hello.y --check
python3 -m unittest discover -s tests -v
```

## Supported by this prototype

- UTF-8 source, identifiers, integer and string literals, line and block comments
- `let` / `var`, assignment, lexical scopes
- arithmetic, comparisons, boolean operators with short-circuiting
- functions, calls, return, if/else, while, break and continue
- a built-in `print(...)`
- a static semantic checker for inferred `int`, `string`, `bool`, `null`, and function types
- compile-time checks for condition types, operator operands, assignment consistency, function arity, return placement, and loop-control placement

## Explicit limitations

This is a reference interpreter and parser milestone, not a native compiler. Its semantic checker is an early inferred-type pass, not the final declared-type system. It does not yet implement the complete language specification, typed declarations, arrays, structs, modules, native code generation, or a Y-written compiler. The production compiler must converge on this grammar and replace the interpreter backend with typed IR and native backends.

The tests are executable regression tests, not a claim of full language conformance.
