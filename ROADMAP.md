# Y Compiler Roadmap

## Phase A — Unified language frontend
- [ ] Publish a single formal grammar.
- [ ] Unify lexer and parser entry points.
- [ ] Complete expression and statement AST coverage.
- [ ] Preserve source spans on every AST node.
- [ ] Add parser recovery and actionable diagnostics.

## Phase B — Typed semantics
- [ ] Define primitive, aggregate, function and reference types.
- [ ] Implement lexical scopes and symbol resolution in the canonical AST pass.
- [ ] Add type inference only where rules are explicit.
- [ ] Validate function calls, returns, mutability and control flow.
- [ ] Add negative tests for every semantic rule.

## Phase C — Runtime and standard library
- [ ] Specify string representation and ownership.
- [ ] Implement mutable string operations.
- [ ] Complete dynamic arrays and bounds checks.
- [ ] Add records/structs and aggregate initialization.
- [ ] Specify I/O, modules, errors and memory management.

## Phase D — Native backends
- [ ] Make the IR independent of the C backend.
- [ ] Expand Linux x86-64 code generation beyond the current limited subset.
- [ ] Design and implement a Windows-native backend.
- [ ] Test ABI, stack layout, calls, data layout and executable startup.
- [ ] Keep backend feature matrices and conformance tests.

## Phase E — Self-hosting
- [ ] Port the lexer to Y.
- [ ] Port the parser and AST representation to Y.
- [ ] Port semantic analysis and IR generation to Y.
- [ ] Generate a compiler with the previous compiler generation.
- [ ] Verify repeatable bootstrap generations and compare outputs.
- [ ] Remove Python and GCC dependencies only after replacement paths are proven.

## Phase F — Y OS
Y OS begins after the language and compiler can reliably build and test the system components required by the OS. Earlier OS concepts and starter experiments are preserved as historical work, not as a claim of a complete operating system.
