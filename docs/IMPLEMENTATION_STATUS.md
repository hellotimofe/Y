# Y Implementation Status

**Baseline:** retained Y v7.7 source snapshot, indexed in `docs/SOURCE_INDEX.md`.
**Status:** experimental; not complete or fully self-hosting.

## Verified project facts

The repository history records a v7.7 archive integrity manifest and a fresh verification record. The retained archive is a separate artifact; the Git repository currently contains the source index and project documentation rather than all 214 extracted archive files as ordinary Git text files.

The source index identifies these modules in the retained archive:
- `frontend.py`, `typed_frontend.py`, `semantic.py`, `ast_model.py`
- `ir_backend.py`, `native_backend.py`, `unified_backend.py`, `yc.py`
- `y-elf64.py`, `y-elf64-flow.py`
- `bootstrap/`, `tests/`, `examples/`, `assembly/`, `editor/vscode-y/`, `os/`

## Completion gates

Y is complete only when all gates below are implemented and reproducibly verified. A documentation milestone is not an implementation milestone.

| Gate | Required evidence | Current status |
|---|---|---|
| One grammar | Grammar-driven parser and positive/negative tests for every production | Not verified |
| Canonical typed AST | Immutable AST for all grammar forms, source spans, typed side tables | Partial / not verified end-to-end |
| Semantic analysis | Name resolution, type checking, control-flow and return analysis | Partial |
| Runtime and standard library | Strings, arrays, structured data, I/O, memory and error behavior | Incomplete |
| IR | Typed, target-independent IR with verifier | Initial scalar IR plus basic-block CFG lowering and verifier; arrays/structs and native lowering pending |
| Linux backend | Full supported language lowering and executable tests | Partial |
| Windows backend | Native Windows executable generation and Windows CI execution | Not verified |
| Y-written compiler | Frontend, semantic analysis and codegen implemented in Y | Incomplete |
| Bootstrap | Reproducible stage0 → stage1 → stage2 with identical outputs | Restricted subset only |
| Direct machine code | General backend without GCC for the supported language | Incomplete |
| Release quality | Fuzzing, diagnostics, docs, packaging, compatibility and performance suite | Incomplete |

## Required next engineering sequence

1. Recover and check in the exact v7.7 source snapshot (or a verified source-only extraction) so implementation work is against the real compiler rather than reconstructed guesses.
2. Make the canonical AST the sole frontend/backend contract. Add an AST schema version and round-trip serialization tests.
3. Finish parser coverage against the working grammar in `spec/Y_LANGUAGE_SPEC.md`.
4. Move all type and symbol resolution into one semantic pass; add stable diagnostic codes and negative tests.
5. Add a typed IR verifier before any backend runs.
6. Implement strings and arrays in the runtime and every backend that advertises them.
7. Expand Y bootstrap stages in dependency order: lexer, parser, AST, semantic analysis, IR, backend.
8. Verify Linux and Windows independently, then publish feature-by-feature conformance reports.
9. Only claim self-hosting after the Y-written compiler builds itself in at least two consecutive clean stages and generated outputs are reproducible.

## Performance and development throughput

Measure compiler throughput and language runtime performance separately:
- compiler throughput: clean build time, incremental rebuild time, test-suite time, and time to implement a feature;
- runtime performance: compile identical workloads with equivalent optimization settings and compare output correctness before timing;
- track median and p95 across repeated runs, with host/toolchain details.

Do not publish speedup claims without reproducible benchmark data.


## 2027-01-01 executable core milestone

Added `core/ycore.py`, an executable reference lexer, parser, AST, and interpreter for a deliberately restricted subset. Added regression tests in `core/tests/test_ycore.py`, a hello example, usage notes, and GitHub Actions workflow `.github/workflows/y-core.yml`.

This milestone provides a concrete executable grammar path for arithmetic, strings, bindings, assignment, functions, conditionals, loops, and basic output. It is **not** the canonical typed frontend, a native compiler, or a self-hosting implementation. CI has been configured but its hosted run result must be observed before describing the tests as passing.


## Static semantic-analysis milestone

Added `core/typecheck.py` as an initial static semantic pass over the reference AST. It infers the current core's `int`, `string`, `bool`, `null`, and function types, and rejects invalid conditions, mismatched assignments/operators, incorrect function arity, returns outside functions, and loop-control statements outside loops. The CLI now runs this pass before execution, and regression coverage was expanded.

This is deliberately not marked as completion of the production type system: Y still needs explicit type annotations, the full declared type model, typed AST nodes, richer diagnostics, and semantic analysis for arrays, structs, modules, and native compilation. CI is being used to verify the new pass; a commit being pushed is not itself evidence that its workflow passed.


## Explicit scalar type milestone

The reference core AST and parser now accept optional type annotations on bindings, typed function parameters, and function result annotations. The initial semantic pass maps `i32`, `i64`, and `u8` to the current integer runtime category, `str` to string, and validates declared initializer, argument, and return types. Existing unannotated examples remain accepted for transition compatibility.

This is not yet the full canonical typed AST. Array and optional type suffixes are parsed but deliberately rejected by semantic analysis until their runtime and IR semantics exist. End offsets, control-flow return completeness, richer diagnostic spans, and full typed IR remain open work.


## Array core milestone

The reference core now parses homogeneous array literals, supports explicit array annotations such as `i32[]`, reads elements with `items[index]`, and mutates elements with `items[index] = value`. Static checks enforce a consistent element type and integer indices; runtime checks reject non-array indexing and out-of-range indices. Array element mutation is permitted even when the binding itself is declared with `let`: immutability currently prevents rebinding the variable, not mutation of the referenced collection.

This is reference-interpreter functionality, not yet a native array ABI or production memory model. Empty array literals require an explicit annotation but currently need a follow-up inference rule to initialize them safely. Multidimensional arrays are expressible through nested array types/literals, but comprehensive nested-array tests and native lowering are still pending.


## Struct core milestone

The reference core now supports named struct declarations, typed struct initializers, field reads, and field mutation. The semantic checker verifies declared field types, rejects duplicate declarations/fields, and checks that struct initializers provide exactly the declared fields. Struct values currently use a simple reference-runtime object representation; canonical layout, memory ownership, constructors, serialization, and native backend lowering remain future work.


## Source-aware diagnostic milestone

The reference core now assigns stable diagnostic identifiers to syntax/lexing failures (Y0001) and semantic-analysis failures (Y2001), and the CLI renders a source excerpt with a caret when the lexer or parser can identify a token location. File I/O failures use Y0002. At this stage, semantic errors did not yet claim a line/column; the subsequent AST source-location milestone below adds start-token locations. This is a first diagnostic foundation, not the final diagnostic taxonomy.


## AST source locations

AST nodes now retain their starting token (line and column). The type checker preserves the active node context while recursively checking expressions and statements, allowing semantic errors to carry the relevant node's starting location. The CLI therefore renders caret diagnostics for both syntax and common semantic errors. Current spans are start-token locations only; end offsets, precise field-name spans, and richer multi-label diagnostics are not implemented yet.


## Initial typed IR milestone

Added `core/ir.py` with immutable IR expression, instruction, block, function, and program records. The lowering pass first runs the reference semantic checker, then lowers scalar expressions, bindings, assignment, calls, functions, returns, and structured if/while control flow. The verifier checks IR instruction shapes, operand arity, supported scalar types, duplicate function names, and loop-control placement.

This is an initial target-independent representation, not a native backend or complete typed IR. Arrays and structs are deliberately rejected by this lowering slice because their storage, layout, and ABI contracts are not yet defined. The IR still needs explicit basic-block/terminator semantics, symbol IDs, complete type identity, source spans, optimization passes, and backend integration. Tests are in `core/tests/test_ir.py`.


## Basic-block control-flow milestone

Added `core/cfg.py`, which lowers the initial structured IR into explicit basic blocks with branch, jump, return, and unreachable terminators. Conditional branches, loop headers, loop exits, back-edges, `break`, and `continue` are represented with block IDs. A CFG verifier checks unique block IDs, entry existence, terminator shape, boolean branch conditions, and valid branch targets. Tests are in `core/tests/test_cfg.py`.

This is a control-flow foundation, not SSA: values are still named variables and expressions, and there are no phi nodes, dominance checks, liveness analysis, register allocation, or machine-code emission. The CFG currently provides the structure needed for later optimization and backend work.


## CFG analysis milestone

Added `core/cfg_analysis.py` with predecessor/successor construction, entry reachability, iterative dominator-set calculation, immediate dominators, and dominance-frontier computation. Unreachable blocks are kept distinguishable and receive empty dominator sets. Tests cover branch merges, loop-header dominance, unreachable merge blocks after fully terminating branches, and the expected dominance frontiers for branch and loop joins.

Added `core/ssa.py` with a first SSA construction-planning pass. It collects scalar variable definition sites (including function parameters) and places phi nodes using the iterated dominance-frontier algorithm. A verifier recomputes and checks the plan. Tests cover straight-line code, branch merges, loop-carried values, parameters, and deliberately invalid plans. This milestone computes phi placement only: it does not yet rename uses/definitions into unique SSA versions or emit executable phi operands.


## SSA value construction milestone

The SSA prototype now includes a conversion pass for the current scalar CFG slice. It assigns unique versions to parameters, bindings, and assignments; rewrites variable reads to versioned values; and emits phi nodes with explicit incoming values keyed by predecessor block. The pass uses the existing dominator tree and iterated-dominance-frontier plan.

The implementation remains experimental and name-based. Lexical symbol IDs, full type-preserving SSA values, robust validation of all use-def dominance relationships, unreachable-block semantics, and native backend consumption are still required. Arrays and structs remain outside this scalar IR path. CI tests are being added for straight-line renaming, branch merges, and loop-carried values; do not treat this milestone as complete until the hosted test suite passes.


### SSA verifier hardening

The SSA verifier now checks unique definitions, ordinary-use definition-before-use, cross-block dominance, phi predecessor coverage, and availability of each phi input on its incoming edge. Negative regression tests exercise use-before-definition and undefined phi inputs.

The SSA implementation remains experimental and name-based. Lexical symbol IDs, explicit unreachable-block semantics, complete type preservation, and native backend consumption remain open. Arrays and structs are outside this scalar SSA path. The earlier SSA conversion commit passed hosted CI; the verifier-hardening commits still need their own hosted run.


### First optimization pass

Added `core/optimizer.py with a conservative scalar SSA optimizer. It folds integer arithmetic supported by the pass, string concatenation, comparisons, boolean operations, and unary negation/not when operands are literal constants. It also propagates known constants within a basic block. It deliberately does not fold division, infer constants across control-flow joins, or remove instructions, so potentially side-effecting operations are preserved. Regression tests are in `core/tests/test_optimizer.py`.

This is the first optimization slice, not a complete optimization pipeline. Global constant propagation, dead-code elimination, copy propagation, range analysis, and native backend integration remain open. Hosted CI must confirm the new tests before this pass is marked verified.


The initial optimizer regression suite passed in GitHub Actions run 53201839488 (commit `522680a`). This verifies the current tests for arithmetic folding, local constant propagation, boolean branch-condition folding, and preservation of side-effecting instructions. It does not establish full optimizer correctness or language-wide optimization coverage.


### Cross-block SSA constant propagation

The scalar optimizer now discovers constants across basic blocks by iterating SSA definitions to a fixed point. It propagates constants through a phi only when every incoming edge is already known to carry the same typed literal. This supports constant values at branch joins while conservatively leaving unknown and loop-carried values unchanged. All instructions remain in place, so this milestone does not add dead-code elimination or remove side effects. Regression coverage includes a branch merge whose two paths assign the same value.


### SSA copy propagation

Added a conservative copy-propagation pass for SSA. It resolves chains created by simple scalar `let`/`store` copies and phi nodes whose incoming edges resolve to the same SSA value. The pass rewrites expression uses only: it does not remove definitions or instructions, and validates the resulting SSA function. A regression test checks that a copied local is read through its original SSA value. This is not dead-code elimination.



### Edge-sensitive SSA liveness analysis

Added `core/liveness.py` with backwards data-flow liveness for the scalar SSA representation. The analysis reports per-block live-in/live-out, use and definition sets, phi definitions, and predecessor-edge phi uses. Phi operands are deliberately treated as edge uses rather than ordinary uses in the destination block, which is required for correct later register allocation and dead-code elimination. Unreachable blocks receive empty liveness sets. Regression tests cover loop-carried values and branch-merge phi edges. This is analysis only; dead-code elimination and register allocation are not yet implemented.


### Conservative SSA dead-code elimination

Added `core/dce.py` with iterative dead-code elimination driven by the edge-sensitive SSA liveness analysis. It removes unused pure `let`/`store` definitions and dead phi nodes, then repeats analysis so newly unused definitions can also be removed. Calls and `eval` instructions are preserved. Division and other potentially trapping operations are conservatively retained even when their result is unused. Unreachable blocks are preserved. Regression tests cover dead chains, live values, side effects, potentially trapping division, and unused branch phis. This remains a scalar SSA optimization prototype, not a complete optimizer or native backend.


### Combined scalar SSA optimization pipeline

Added `optimize_pipeline(function, source, max_iterations=8)` to run constant folding/propagation, SSA copy propagation, and conservative dead-code elimination repeatedly until the SSA function stabilizes or the iteration bound is reached. The pipeline verifies SSA at each pass boundary through the individual passes and before returning. It is an initial scalar pipeline; it does not yet include inlining, loop optimizations, register allocation, or native code generation.


### Target-independent SSA register allocation

Added `core/regalloc.py` with a deterministic greedy graph-colouring allocator over the scalar SSA representation. It builds an interference graph from block live-in/live-out sets and instruction program points, accounting for phi results at block entry and phi inputs through edge-sensitive liveness. The allocator assigns abstract register numbers within a caller-supplied register budget and reports values that cannot be coloured as spills.

This is an allocation analysis milestone only: spill locations, spill loads/stores, target-specific register constraints, calling conventions, register classes, and machine instruction selection are not implemented. The current greedy colouring is a simple deterministic baseline, not an optimal allocator. Regression tests cover ordinary live values, constrained register budgets, branch phi values, and invalid budgets. Hosted CI status must be checked separately before marking the tests verified.


Register-allocation regression tests initially exposed a gap: blocks containing only block-local values can have empty live-in/live-out sets while still requiring interference analysis at instruction points. The allocator was corrected to use CFG reachability rather than treating empty boundary sets as unreachable. The corrected implementation and all core regression tests passed GitHub Actions run 53203422176 (run #88). This verifies the current test suite, not a complete native backend or spill-code implementation.


### Spill-slot layout planning

Extended the experimental register allocator with `layout_spills()`, which assigns deterministic, aligned, non-overlapping stack-frame slots to values classified as spills. It supports per-value size/alignment overrides and rounds the total frame allocation to a requested stack alignment. Offsets are abstract frame-base offsets. This does not yet generate spill loads/stores, rewrite SSA instructions, or implement a target ABI, stack-frame prologue/epilogue, or machine code.


### Target-independent machine IR foundation

Added core/machine_ir.py with explicit virtual-register, immediate, memory, instruction, block, and terminator records. Its verifier checks register bounds and types, supported instruction forms and arities, memory operand constraints, branch conditions, and CFG target validity. Tests are in core/tests/test_machine_ir.py.

This is a typed representation foundation, not yet an SSA-to-machine lowering pass or native backend. The next steps are SSA expression/instruction selection into this IR, explicit phi parallel-copy resolution, spill load/store insertion using the existing spill layout, and then target-specific x86-64 lowering and ABI handling.


### SSA-to-machine lowering milestone

Added `core/machine_lowering.py` and regression coverage. The pass lowers the supported scalar SSA subset into virtual-register machine IR, including constants, scalar arithmetic/comparisons, unary operators, calls, branches, returns, and explicit phi records. It verifies the resulting machine function. Short-circuit boolean operators are intentionally rejected pending CFG expansion so evaluation order and side effects are not silently changed. This does not yet resolve phis into parallel copies, materialize spills, implement a target ABI, or emit native instructions.


### Machine phi resolution milestone

Added `core/machine_phis.py` with edge-specific parallel-copy scheduling. It removes machine phi nodes, places copies on single-successor predecessor blocks, splits multi-successor edges to preserve conditional execution, and breaks parallel-copy cycles using a fresh virtual register. Tests cover simple edges, critical-edge splitting, identity copies, cycles and invalid predecessor sets. GitHub Actions run #103 passed. Run #104 also passed the full core-test and hello-example steps for the combined test commit. Spill-code insertion and target instruction selection remain outstanding.


### Machine spill insertion milestone

Added `core/machine_spills.py`. It lays out deterministic aligned frame-relative slots and rewrites spilled machine virtual-register uses/definitions into explicit abstract loads/stores. It handles spilled address base/index registers and saves incoming spilled parameters in a synthetic entry prologue, avoiding reinitialization if the original CFG entry has a backedge. The pass requires phi resolution first. GitHub Actions run #110 passed the complete core regression suite and hello example. This is abstract machine-IR spill materialization only: frame setup, physical register assignment and target instruction emission remain outstanding.


### Initial x86-64 backend milestone

Added `core/x86_64.py`, a NASM Intel-syntax emitter for a restricted System V AMD64 integer/bool subset. It emits function prologues/epilogues, stack homes for virtual registers, parameter moves, arithmetic/comparison/unary instructions, 64-bit loads/stores, direct calls with up to six register arguments, branches, and returns. Frame-relative spill operands map to rbp-relative addresses. The implementation intentionally uses stack homes instead of claiming physical register allocation. It rejects strings, indirect calls, and unsupported argument counts. GitHub Actions run #115 passed the full Python regression suite and hello example. The workflow does not yet invoke NASM or execute emitted native code; assembler/linker integration, runtime support, strings, full ABI coverage and optimized register allocation remain open.


The x86-64 emitter reserves separate stack regions for virtual-register homes and negative-displacement spill slots, preventing the two storage classes from aliasing. Regression coverage verifies the adjusted rbp-relative offsets. The full Python suite and hello example passed in GitHub Actions run #118.


### End-to-end source-to-NASM driver

`compiler.py` exposes `compile_function_to_nasm(source, function_name)`. It parses and type-checks Y source, lowers to typed IR and CFG, converts and optimizes SSA, lowers to machine IR, resolves machine phis, and emits NASM through the current x86-64 subset. It compiles one named function per call; top-level executable code is not silently included. Current backend restrictions still apply (notably integer/bool-oriented native operations and no string runtime). Regression tests cover a typed arithmetic function, a control-flow merge requiring phi resolution, missing function diagnostics, and rejection of unsupported string return output. GitHub Actions run #121 completed its core regression and hello-example steps successfully.


### NASM assembler integration

The CI workflow now installs NASM and runs `test_nasm_integration.py`. That test compiles a Y function containing arithmetic and a control-flow merge through the full source-to-NASM pipeline, assembles the generated output with `nasm -f elf64`, and verifies a non-empty ELF64 object file is produced. GitHub Actions run #124 passed, including NASM installation, the full Python test suite (including the real assembler test), and the Hello Y check. This validates assembly syntax and object generation; it does not yet link or execute the generated object.


### Native execution smoke test

The NASM integration test now goes beyond object generation: CI appends a small freestanding Linux `_start` wrapper, assembles the generated Y function, links it with GNU `ld`, executes the resulting ELF64 program, and checks its exit status. The test calls a compiled Y function with two integer arguments and verifies the computed result (7 * 3 + 4 = 25). GitHub Actions run #126 passed the full regression suite, NASM installation, native assemble/link/execute integration test, and Hello Y check. This is a narrow Linux x86-64 smoke test, not yet a general executable driver or complete ABI/runtime.


### Expanded native execution regression coverage

Expanded `core/tests/test_nasm_integration.py` from one arithmetic smoke test to three native execution tests. In addition to the existing conditional arithmetic function, CI now attempts to compile, assemble, link and execute a loop that carries values across a back-edge phi, plus signed division and remainder cases. The tests check results through freestanding Linux process exit status. This increases coverage of CFG lowering, phi resolution and x86-64 arithmetic, but remains a narrow Linux x86-64 validation slice. The new GitHub Actions run is pending at the time of this documentation update; no passing result is claimed yet.


### Native signed division semantic correction

Fixed a native-backend semantic mismatch: x86-64 `idiv` truncates toward zero, whereas Y's reference evaluator uses floor division. The emitter now adjusts quotient and remainder when operand signs differ and the remainder is non-zero. Native regression assertions now check `-29 / 5 == -6` and `-29 % 5 == 1`. The fix is committed; its CI run is pending.


## Machine-level register allocation planning

Added `core/machine_regalloc.py` with machine-IR live-in/live-out analysis, interference graph construction, deterministic greedy colouring, and explicit spill reporting. Address registers are included in memory-operand liveness. This is an allocation-plan milestone only: the current x86-64 emitter still uses stack homes, and the plan is not yet integrated. ABI call-clobber rules, callee-saved register preservation, physical register mapping, and allocation-aware spill emission remain incomplete.


### System V register mapping plan

The machine allocator now has an explicit mapping from abstract colours to the five System V AMD64 callee-saved general-purpose registers (`rbx`, `r12`–`r15`). This avoids assigning live-across-call values to caller-clobbered registers in the proposed mapping. The plan reports which callee-saved registers would need preservation. No physical-register code emission or save/restore sequence is integrated yet; the existing emitter remains stack-home based.


The machine allocation planner also now verifies that every graph value is either assigned a valid colour or explicitly spilled, and that no interfering pair shares a colour. Interference construction was strengthened to connect simultaneously live values at instruction boundaries, including multiple operands.


## Allocation-aware x86-64 emission prototype

Added `emit_x86_64_nasm_allocated` and `compile_function_to_allocated_nasm`. The new path consumes the machine allocation plan, uses System V callee-saved registers, saves/restores registers it uses, and pads the stack to preserve call alignment. Binary operations use reserved `rax` as a scratch to handle legal colour sharing with dying operands. This is an early scalar prototype: spill materialization, memory operations, division/modulo, and broader ABI/type support are not yet integrated. The original stack-home emitter remains the fallback.


A freestanding Linux integration test now assembles, links, and executes a Y function compiled through `compile_function_to_allocated_nasm`, checking the computed result. This verifies the first allocation-aware arithmetic path end to end; broader allocated control flow, spills, memory operations, and division still need coverage/support.

### Allocated native division and remainder

Extended the allocation-aware System V x86-64 emitter to support integer division and modulo. It uses reserved scratch registers for the architectural `rax`/`rdx` division sequence while allocated values remain in callee-saved registers. It also applies Y's floor-division correction when the signed operands have opposite signs and the remainder is non-zero. Added freestanding Linux native execution coverage for allocated quotient and remainder functions with negative operands. The corresponding GitHub Actions runs are pending; this feature must not be considered CI-verified until those runs complete successfully. The allocated path still rejects spills and memory operations, and broader ABI edge cases (including division overflow and divide-by-zero trap policy) need explicit language-level specification and tests.

### Allocation-aware native memory operations

Extended the allocated System V x86-64 emitter with 64-bit register-indirect loads and stores. Pointer parameters are now accepted and moved from the appropriate incoming argument register; memory operands can use allocated base and index registers with supported x86 scale factors and displacements. Added a freestanding Linux integration test that constructs machine IR, writes through a pointer, reads the value back, and executes the generated assembly. The allocated emitter deliberately rejects frame-relative memory operands and spills until stack-frame layout and spill allocation are integrated. CI for this addition is pending; no verification claim is made until the hosted run succeeds.

The allocated native integration suite also now exercises nested direct calls between separately compiled Y functions. This checks argument-register setup, return-value transfer, callee-saved register preservation, and call-site stack alignment in the allocated path. The memory-operation and nested-call test additions are awaiting hosted CI confirmation.

### Allocation-aware spill materialization

The allocation-aware x86-64 emitter now invokes the existing machine spill-rewriting pass when the initial five-register allocation reports spills. It re-runs allocation on the rewritten machine IR, reserves an aligned stack-frame area below saved callee registers, and emits frame-relative spill loads/stores. A native integration test deliberately creates register pressure, assembles and links the emitted function, and checks its result at runtime. This is a first spill integration slice: if the rewritten function still exceeds the register budget, emission rejects it rather than silently miscompiling. Hosted CI is pending.

Spill-slot layout now accepts a cumulative frame offset so repeated materialization rounds cannot overlap earlier slots. The allocated emitter reserves stack space for both spills it inserts and frame-relative spill operands materialized by an earlier pass. Native integration coverage exercises a pre-materialized spill through assembly, linking, and execution; a unit test verifies cumulative slots remain disjoint. Automatic spill rewriting is bounded to eight rounds and fails explicitly if register pressure remains unsatisfied (for example, a call requiring more simultaneously live arguments than the current five-register allocation can support). Hosted CI for these changes is pending.


### Hosted verification update — 2027-01-02

The allocation-aware native backend and spill-layout changes described above are now covered by successful GitHub Actions runs:

- Run 53272521064 (commit `1a12302c`) passed.
- Run 53272529063 (commit `a46420f4`) passed.

These runs validate the repository's complete configured Python regression suite, NASM assembly/link/execute integration tests, and Hello Y example for their respective commits. In particular, the native suite exercises allocated arithmetic, signed floor division/remainder, nested direct calls, register-indirect memory access, and a pre-materialized spill. The cumulative spill-slot layout test also passed.

Earlier runs in the same rapid commit sequence failed before these successful commits; the two successful runs above are the authoritative results for the later revisions. This does not establish general spill convergence, arbitrary call-argument support, a complete System V ABI, Windows native code generation, or full language self-hosting. The allocated emitter still has a bounded eight-round spill-rewrite loop and explicitly rejects unresolved register pressure.

## Whole-program native compilation milestone

Added `compile_program_to_nasm(source, allocated=False)` to compile every function in one Y source unit through the existing frontend, CFG, SSA, optimizer, machine lowering, phi resolution, and NASM emission stages. This lets functions in the same source unit call one another without separately compiling and concatenating each function. The optional allocated path selects the allocation-aware emitter.

The integration suite now includes a native executable test where one compiled Y function calls another and the linked program returns the expected result. This is still a function-only translation unit: it does not yet provide a complete executable entry point, module/import system, runtime/standard library, or full-language coverage. CI must pass before this milestone is considered verified.


## Linux executable entry-point milestone

Added `compile_executable_to_nasm(source, entry_point="main", allocated=False)`. It compiles the complete function translation unit and appends a freestanding Linux x86-64 `_start` stub. The entry function must take no parameters and return either an integer (`i32`/`i64`, used as the process exit status) or `void` (exit status zero). Invalid or missing entry functions are rejected explicitly. This creates a directly linkable executable entry point without a C runtime; it is Linux-specific and does not add command-line arguments, standard I/O, startup initialization, or a Windows PE entry point.

Added native integration tests for integer-returning and void entry functions, plus a negative test for parameterized entry functions. The implementation and tests are committed; hosted CI verification is pending.


### Linux executable-entry and command-line driver update

The executable-entry generator and whole-program compiler now have native integration coverage. The first void-entry test exposed a frontend semantic rule: an explicit bare `return;` is currently typed as null rather than void. The test now uses an empty `void` function body, which follows the existing implicit-void-return convention. This is a test correction, not a claim that bare void returns are supported.

Added `core/ycc.py`, a command-line driver for the experimental Linux x86-64 subset. It accepts a `.y` file, entry-function override, output path, optional allocated backend, and `--emit-asm` mode. The default path assembles with NASM and links a freestanding executable with GNU `ld`; no C compiler or C runtime is invoked. Added end-to-end CLI tests that build and run a Y program, emit assembly, and report missing input files. The CLI and its tests are committed; the latest hosted CI run must pass before this workflow is considered verified.

Example (from the repository root):

```sh
python core/ycc.py core/examples/program.y -o build/program
./build/program
```

The command-line driver is Linux x86-64 only. It does not yet provide standard I/O, command-line arguments to Y `main`, module linking, debug information, Windows PE output, or a complete runtime. The allocated backend remains experimental.


### Hosted verification — Linux executable and CLI milestone

GitHub Actions run 53274399243 completed successfully at commit `33e2feecaab02b552ec81016d6b79f101ea9adc2`. The complete configured Python regression suite passed, including NASM assemble/link/execute integration and the new `ycc.py` command-line tests. The CLI test builds a Y source file into a native Linux executable and verifies that running it returns the expected process status (42); it also checks assembly-only output and missing-file diagnostics.

This confirms the tested Linux integer-returning executable path and the current CLI regression cases. It does not expand the supported Y language subset or establish Windows support, general-purpose I/O, or self-hosting.


### Void-return semantic correction

Corrected the reference type checker so a bare `return;` has type `void`, rather than the internal `null` literal category. This aligns explicit bare returns with the language's existing implicit-void-return convention and allows explicitly void functions to use early returns. Added regression tests for both explicitly declared and inferred void functions. Hosted verification for this correction passed in GitHub Actions run 53274477194 (commit `770d394dd937a3fc7ce158a2169efc3f99b1111a`).


### Freestanding Linux integer-output runtime

Added a native `print` runtime helper for Linux x86-64 executables. It formats one signed integer into decimal text and writes it, followed by a newline, using the Linux `write` syscall. It does not invoke GCC, libc, or `printf`. The first end-to-end integration test compiles and executes `print(-2048)` and checks stdout exactly. The native compiler explicitly rejects unsupported argument counts and non-integer arguments rather than silently ignoring them. This is intentionally narrow: strings, booleans, multiple values, formatting, buffered I/O, and Windows output are not implemented.

GitHub Actions run 53275300090 passed at commit `0bdf23ba79594bc6cb6b1678991e3d0b1212db92`, including the full regression suite and the real NASM assemble/link/execute test. The follow-up validation that rejects multi-argument native print calls is committed separately and awaits its own hosted CI result.

### Freestanding Linux string-literal output

Added native emission for string constants in the stack-home x86-64 backend. Each literal is encoded as UTF-8 bytes in a read-only data section, and the generated code loads its address into the string value's stack home. Native `print("...")` calls are routed to a freestanding `print_string` helper, which scans the NUL-terminated literal and writes it plus a newline using Linux `write` syscalls. This path does not use GCC, libc, or `printf`.

An end-to-end NASM/link/execute regression test checks exact stdout for `print("Hello, Y!")`. GitHub Actions run 53275997372 passed at commit `2f26ffb103c604434ae0fa8770a869cb93ae367e`.

This is deliberately limited to string literals and simple copies through the stack-home backend. General string concatenation, interpolation, mutable strings, string parameters/returns, allocation, embedded-NUL-safe length tracking, and Windows output are not implemented. The allocated-register backend does not yet support string values.

### Freestanding native string concatenation prototype

The stack-home x86-64 emitter now lowers the machine `concat` operation into a call to `y_string_concat`. The freestanding Linux helper measures both NUL-terminated operands, requests page-rounded writable storage with the Linux `mmap` syscall, copies both byte sequences, and appends a NUL terminator. The resulting pointer can be stored in a Y string variable, concatenated again, and passed to native `print`.

An end-to-end regression test covers chained concatenation, an empty operand, and exact printed output. This is an initial process-lifetime allocation model: each concatenation maps a new page and there is no garbage collector or deallocator yet. Strings are still NUL-terminated rather than length-carrying, so embedded NUL bytes are not safely represented. Allocation overflow or mmap failure exits with status 70; structured runtime error handling is still needed. The allocated-register backend does not yet support string concatenation.

The concatenation runtime now checks length addition and page-rounding for unsigned overflow before calling `mmap`. If the requested mapping fails, the freestanding runtime exits with status 70 instead of returning a null pointer that could later be dereferenced. Regression coverage checks that these guards are present in emitted executable assembly; an actual forced kernel allocation failure is not currently injected by the test suite.


### Native string equality and inequality

The Linux x86-64 stack-home backend now compares string contents for `==` and `!=`, rather than comparing string pointer addresses. The emitter calls a freestanding `y_string_equal` helper that walks both NUL-terminated byte sequences and returns a boolean; inequality inverts that result. This supports comparisons between literals, copied string values, and concatenation results. An end-to-end regression test assembles, links, and executes a Y program that checks equal literals, unequal strings, and a concatenated string against a literal, then verifies exact output.

This remains an interim NUL-terminated representation: embedded NUL bytes are not representable safely, comparisons are byte-wise (UTF-8 byte equality, not Unicode normalization), and the allocated-register backend still does not support string values. GitHub Actions run 53276974460 passed at commit `4a0b707e228131b1566d4f95c9a691114c80a058`, including the full configured Python regression suite, NASM assembly/link/execute tests, and the Hello Y example.


### String byte-length intrinsic

Added a typed `len(string)` builtin to the reference type checker and interpreter, the typed IR, and the Linux x86-64 executable backend. It returns the number of UTF-8 bytes before the first NUL terminator. The native helper scans the current NUL-terminated representation and returns the byte count in the integer return register. Regression coverage checks ASCII, a multibyte UTF-8 character, concatenated strings, the empty string, wrong argument types, and wrong arity.

This is a deliberately compatible stepping stone toward length-carrying strings, not the final representation: embedded NUL bytes still terminate the scan early, and the runtime does not yet store a length in each string value. The builtin is supported in the reference interpreter and the freestanding Linux executable path; the allocated-register backend and Windows backend are not covered.


Hosted verification: GitHub Actions run 53277510929 passed at commit `53b13abcaf0ddd88967063075572a46e2dc476e2`. The run completed the configured Python regression suite, NASM assemble/link/execute tests, and Hello Y example successfully.

## Length-prefixed native string milestone

The Linux x86-64 stack-home backend now emits native string literals as an 8-byte UTF-8 byte-length header followed by the exact payload bytes and a trailing zero sentinel. The freestanding runtime reads the stored length for `len`, compares strings by length and payload bytes, prints the exact payload length (including embedded NUL bytes), and concatenates using explicit lengths. Concatenation returns a descriptor allocated with Linux `mmap`.

Regression coverage has been added for embedded-NUL strings in the native executable path (length, concatenation, equality, and output) and the reference interpreter's byte-length behavior. These changes have been committed, but hosted CI for this descriptor migration has not yet been observed; do not treat the new tests as passing until a run succeeds.

Current limitations: this representation is implemented only in the stack-home Linux x86-64 emitter. The allocated-register emitter does not yet support strings; Windows support, a stable cross-platform string ABI, and reclamation of concatenation allocations are still incomplete. The stack-home Linux backend now passes string arguments and returns string pointers through the System V register convention; an end-to-end test covers nested calls, concatenation, embedded NUL, length, output, and equality. This does not establish support for strings in the allocated-register backend or on Windows.

### Hosted verification — length-prefixed strings and string function ABI

GitHub Actions run 53295420702 passed at commit `5f0c05c67312fead666f328e0442320e29d8dbfc`. The run executed the configured regression suite, including NASM assembly, linking, and native execution. It verifies the stack-home Linux backend's descriptor literals and string-return compilation alongside the earlier embedded-NUL native integration test. The end-to-end string function argument/return test is included in this passing revision.

This verification is limited to the Linux x86-64 stack-home backend and the tested subset. It does not verify the allocated-register emitter, Windows, full language conformance, memory reclamation, or self-hosting.

### Allocated-register native string support

The experimental System V AMD64 allocated-register emitter now handles the same length-prefixed string descriptor representation as the stack-home emitter for the tested subset. It emits immutable UTF-8 string descriptors into read-only data, keeps descriptor pointers in allocated callee-saved registers, and supports string function parameters/returns, concatenation, equality/inequality, and calls to the freestanding `len` and `print` helpers. Helper calls are safe for allocated values because the allocator maps live values to callee-saved registers and the emitter preserves the registers it uses.

An end-to-end Linux executable regression test covers an embedded-NUL string passed into and returned from a function, concatenation with a multibyte UTF-8 character, byte-length reporting, exact output, and string equality. GitHub Actions run 53295788307 passed at commit `a264c3eb5f0cc1889ce88adbaecb19eb0c097a2a`, including the configured regression suite and native NASM assemble/link/execute tests.

Limitations remain: this is an experimental Linux x86-64 backend, not a stable cross-platform ABI. The string representation is a pointer to an 8-byte byte-length header followed by payload bytes. Concatenation uses process-lifetime `mmap` allocations with no reclamation. Windows native code generation, full string support across all Y features, and self-hosting are not established by this milestone.

### Native string arena allocation

Replaced the one-mapping-per-concatenation implementation with a process-lifetime arena allocator in the Linux x86-64 runtime. The runtime maintains a current arena cursor and remaining capacity in zero-initialized `.bss` state. It reuses free space for subsequent concatenations and maps a new arena only when the current one cannot fit the next descriptor. New arenas are at least 64 KiB and are rounded up to page boundaries; larger individual strings receive a correspondingly larger mapping. Existing arenas are deliberately kept mapped so every previously returned string descriptor remains valid.

The allocator checks payload-length addition, descriptor-size addition, and page-rounding overflow, and exits with status 70 if mapping fails. A native integration test repeatedly concatenates 12,000 bytes through a function call, forcing multiple arena allocations, then checks the final byte length. The configured GitHub Actions run 53296571284 passed at commit `bd7a1aa1ee21944e64f0863ebc882c84550db01f`, including the complete regression suite, NASM assembly/link/execute tests, and Hello Y check.

This reduces mapping frequency but does not reclaim memory: all arena mappings remain live until process exit. There is no garbage collector, reference counting, explicit free, or thread-safe allocator state. This is a single-threaded process-lifetime arena strategy, not a general-purpose memory manager.


### Reliable native string output

The freestanding Linux x86-64 `print_string` runtime now handles partial writes instead of assuming one `write` syscall consumes the complete string. It advances the buffer pointer and remaining byte count after each successful short write, retries when Linux returns `EINTR` (`-4`), and exits with status 74 on a zero-byte write or another write error rather than silently truncating output. The trailing newline is emitted through the same retry-safe loop.

A native integration test assembles, links, and executes a 70,000-byte string literal, checks exact stdout, and verifies the retry/partial-write paths are present in emitted assembly. GitHub Actions run 53296912473 passed at commit `dcce2bb2bb63b7cc760be5eb61a7e08b0bcaacda`; the configured regression suite and Hello Y executable check both succeeded.

This hardens string output for the Linux runtime only. Integer `print` still uses its earlier single-write implementation, and the runtime does not yet expose structured I/O errors to Y code.

### Native integer division guards

Both Linux x86-64 emitters now check integer division and remainder operands before executing `idiv`. A zero divisor terminates the process with exit status **73**, avoiding an uncontrolled CPU divide exception. The signed 64-bit overflow case (`INT64_MIN / -1`) terminates with status **72**, matching the language's checked-arithmetic direction rather than allowing the processor exception. The guards are emitted by both the stack-home and experimental allocated-register backends.

The reference interpreter continues to report division by zero as a `YError`; the current freestanding native runtime has no structured exception channel, so the native backend uses process exit statuses as an interim observable contract. Regression coverage assembles, links, and executes a zero-divisor program through both backends and checks status 73.

This does not yet provide catchable runtime errors, source-positioned native diagnostics, or general checked-overflow guards for addition, subtraction, and multiplication. The signed 64-bit division-overflow guard is defensive for the native machine operation; the current frontend's integer-width and range enforcement remains a separate limitation.

### Checked native signed arithmetic

The Linux x86-64 stack-home and experimental allocated-register emitters emit x86 overflow-flag checks after signed integer addition, subtraction, multiplication, and negation. The failure path exits with status **72**. Structural regression tests verify that all four operations emit the guard in both backends.

**Important limitation discovered during runtime testing:** the frontend currently maps declared `i32`, `i64`, and `u8` to one internal `int` type. The native integer parameter ABI also sign-extends 32-bit argument registers. Consequently, the earlier runtime tests that supplied 64-bit boundary values to `i64` parameters were invalid: the values were truncated before the arithmetic. Those runtime assertions have been removed rather than treating their failure as proof of correct 64-bit overflow handling.

The guards currently check the signed 64-bit machine operation, but the language's declared integer-width semantics are not preserved end-to-end. Correct next work is to carry integer width and signedness through semantic analysis, IR, machine IR, parameter/return ABI handling, and instruction selection, then add runtime boundary tests for each declared integer type. The reference interpreter's arbitrary-precision Python integers also need to follow the same checked model. There is no catchable overflow exception yet; native failures terminate the process with status 72.
