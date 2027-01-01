# Y Programming Language

**Y** is an experimental programming-language and compiler project. It began under the name **Cloud** and is intended to grow into a self-hosting language and compiler. The longer-term ambition is to build **Y OS** on top of that foundation.

> **Current status:** experimental. Y is not yet a complete, fully self-hosting language. Different compiler paths support different subsets, and passing tests do not imply full language conformance.

## Project direction

The project is being developed toward:

1. A unified lexer, parser, full grammar and typed abstract syntax tree.
2. Semantic analysis, useful diagnostics and a consistent type system.
3. Strings, arrays, structured data, modules and a standard library.
4. Native compilation for Linux and Windows.
5. A compiler increasingly implemented in Y itself.
6. Reproducible multi-stage bootstrap and verified self-hosting.
7. Reduced reliance on external compilers, with direct machine-code generation as a longer-term goal.
8. Y OS development after the compiler foundation is mature.

## Known implementation paths

- **Python-hosted frontend:** the broadest current lexer/parser and AST-oriented development path.
- **Typed and semantic frontend:** validates selected types and semantic rules.
- **IR/C backend:** lowers supported constructs through an intermediate representation and C output; GCC is a build-time dependency for this path.
- **Y-written bootstrap compiler:** compiles a restricted Y subset to C.
- **Direct ELF backend:** emits Linux x86-64 executables for a limited subset; it is not a general-purpose native backend.

These paths have different feature coverage and are not interchangeable.

## Development history

Y's early development used the name **Cloud** before the project was renamed. The work has progressed through bootstrap experiments, lexer/parser development, language and control-flow features, intermediate representation and code-generation experiments, semantic analysis, canonical AST work, and frontend immutability work.

Historical versions and source archives will be added under `archive/` only when the original artifacts can be recovered and verified. A milestone description is not a substitute for the corresponding source code, and this repository will distinguish recovered releases from retrospective notes.

## Verification

Run the tests included with the source snapshot you are using. Record the exact command, host OS, toolchain versions and output. Verify each compiler path independently; a successful test on one backend does not prove support on another.

## Contributing

When adding a feature, include:
- a minimal positive example;
- a negative test for invalid input where applicable;
- runtime/output tests where applicable;
- documentation of which compiler path supports it.

## License

No license has been selected. Until a license is added, do not assume the code is available for unrestricted reuse.

## Current engineering baseline

The working core language contract is documented in [`spec/Y_LANGUAGE_SPEC.md`](spec/Y_LANGUAGE_SPEC.md). The implementation status and evidence required before calling Y complete are tracked in [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md). These documents define the target; they do not imply that unimplemented features are already supported.
