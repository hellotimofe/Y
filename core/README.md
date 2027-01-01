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
- homogeneous array literals, `T[]` annotations, indexed reads, and indexed element mutation (including bounds checks)\n- a built-in `print(...)`
- a static semantic checker for inferred and explicitly declared `i32`, `i64`, `u8`, `str`, `bool`, and `void` types
- compile-time checks for condition types, operator operands, assignment consistency, function arity, return placement, and loop-control placement

## Explicit limitations

This is a reference interpreter and parser milestone, not a native compiler. Its semantic checker is an early type pass, not the final declared-type system. Explicit scalar annotations and typed function signatures are now parsed and checked. Optional types, modules, complete return-path analysis, native code generation, and a Y-written compiler are still unimplemented. Structs currently use dynamic reference-runtime objects; layout, ownership, constructors, and native ABI lowering remain open. Arrays currently use a reference-runtime list representation; fixed-width storage, ownership, allocation strategy, and native ABI lowering remain open. The production compiler must converge on this grammar and replace the interpreter backend with typed IR and native backends.

The tests are executable regression tests, not a claim of full language conformance.


### Diagnostics

The CLI uses stable diagnostic identifiers and prints a source excerpt with a caret for lexical and syntax errors when a token location is available. Semantic errors currently have the stable identifier Y2001 but no source span; precise semantic locations are pending source-span propagation through the AST.


AST nodes now retain their starting token, and semantic diagnostics use that token to report a source file, line, column, and caret when available. This is the first source-span layer; end positions and field-level subspans remain future work.
