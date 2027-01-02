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
- a static semantic checker for inferred and explicitly declared `i32`, `i64`, `u8`, `str`, `bool`, and `void` types\n- an initial target-independent scalar IR (`ir.py`) for functions, calls, assignments, returns, and structured `if`/`while` control flow, with a structural verifier
- compile-time checks for condition types, operator operands, assignment consistency, function arity, return placement, and loop-control placement

## Explicit limitations

This is a reference interpreter and parser milestone, not a native compiler. Its semantic checker is an early type pass, not the final declared-type system. Explicit scalar annotations and typed function signatures are now parsed and checked. Optional types, modules, complete return-path analysis, native code generation, and a Y-written compiler are still unimplemented. Structs currently use dynamic reference-runtime objects; layout, ownership, constructors, and native ABI lowering remain open. Arrays currently use a reference-runtime list representation; fixed-width storage, ownership, allocation strategy, and native ABI lowering remain open. The production compiler must converge on this grammar and replace the interpreter backend with complete typed IR and native backends. The current IR slice deliberately rejects arrays and structs until their storage and ABI semantics are specified.

The tests are executable regression tests, not a claim of full language conformance.


### Diagnostics

The CLI uses stable diagnostic identifiers and prints a source excerpt with a caret for lexical and syntax errors when a token location is available. Semantic errors use the stable identifier Y2001 and carry AST start-token locations where available.


AST nodes now retain their starting token, and semantic diagnostics use that token to report a source file, line, column, and caret when available. This is the first source-span layer; end positions and field-level subspans remain future work.


### Typed IR prototype

Use the initial lowering API from the core directory:

```python
from ycore import Parser, lex
from ir import lower_to_ir

tree = Parser(lex("fn square(x: i32) -> i32 { return x * x; }")).parse()
program = lower_to_ir(tree)  # semantic checks + lowering + IR verification
```

This prototype is not yet consumed by a native backend. Its verifier currently checks structural invariants and basic type/operand shape; it does not yet perform full SSA dominance, control-flow graph, or data-flow verification.


### Control-flow graph prototype

The initial IR can be lowered to explicit basic blocks:

```python
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg, verify_cfg

typed_ir = lower_to_ir(Parser(lex("var n = 0; while (n < 4) { n = n + 1; }")).parse())
cfg = lower_to_cfg(typed_ir)
verify_cfg(cfg)
```

CFG blocks have stable integer IDs and explicit `branch`, `jump`, `return`, or `unreachable` terminators. This is not yet SSA or a native backend.


### Scalar SSA optimizer prototype

The experimental SSA pipeline now has a conservative constant optimizer:

```python
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from ssa import convert_to_ssa
from optimizer import optimize_ssa

cfg = lower_to_cfg(lower_to_ir(Parser(lex(
    "let x = 2 + 3; print(x);"
)).parse())).entry
optimized = optimize_ssa(convert_to_ssa(cfg), cfg)
```

The current pass folds selected pure scalar operations and propagates constants within a single basic block. It preserves all instructions and does not yet optimize across branches or loops. The optimizer regression suite passed in GitHub Actions run 53201839488.


The SSA optimizer also propagates constants across basic blocks to a fixed point. A phi is replaced at its uses only when all incoming values are proven to be the same typed constant; uncertain loop-carried values remain untouched. The optimizer continues to preserve all instructions and side effects.


### SSA copy propagation

`propagate_copies(function, source)` rewrites uses of SSA values created by simple copies to the original value. Copy chains are resolved, and a phi is treated as a copy only when all incoming values resolve to one identical SSA value. Definitions and side-effecting instructions are retained; dead-code elimination is not part of this pass.


### SSA liveness analysis

The experimental scalar SSA layer now includes edge-sensitive backwards liveness:

```python
from liveness import analyze_liveness

live = analyze_liveness(cfg, optimized_ssa)
print(live.live_in)
print(live.live_out)
```

Phi operands are recorded as uses on their incoming predecessor edges, not as ordinary uses in the merge block. The result exposes block use/definition sets and phi definitions for later register allocation and dead-code elimination. This analysis does not itself remove instructions.



### SSA dead-code elimination

Use the conservative DCE pass after lowering to SSA:

```python
from dce import eliminate_dead_code

clean_ssa = eliminate_dead_code(optimized_ssa, cfg)
```

It removes unused pure scalar definitions and dead phi nodes iteratively. Calls and potentially trapping operations such as division are retained. Unreachable blocks are preserved. The pass validates SSA before and after transformation.


### Combined scalar optimizer

The current scalar SSA passes can be run together:

```python
from optimizer import optimize_pipeline

optimized_ssa = optimize_pipeline(ssa, cfg)
```

The pipeline repeats constant propagation, copy propagation, and conservative DCE until stable (up to a configurable iteration limit). It is experimental and does not yet generate machine code.


### Spill-slot layout (experimental)

The register allocator can now assign deterministic, aligned stack-frame slots to values it reports as spills:

```python
from regalloc import allocate_registers, layout_spills

allocation = allocate_registers(cfg, ssa, register_count=4)
spill_layout = layout_spills(allocation, stack_alignment=16)
print(spill_layout.slots)
print(spill_layout.frame_size)
```

The layout supports per-value (size, alignment) overrides. Offsets are abstract positive frame-base offsets; no target ABI has yet been selected. This is stack-slot planning only: it does not insert spill loads/stores, rewrite SSA operands, emit a frame prologue/epilogue, or establish a calling convention.


### Machine IR prototype

Added machine_ir.py as a target-independent machine-level representation with typed virtual registers, typed immediates, abstract memory operands, explicit instructions, basic blocks, and branch/return terminators. verify_machine_function() validates operand kinds, instruction arity, register ranges, memory addressing constraints, terminator shapes, and control-flow targets.

This is the machine-IR data model and verifier only. It is not yet populated from SSA, does not rewrite spills into loads/stores, and does not select or encode x86-64 instructions. Regression tests are in tests/test_machine_ir.py.


### SSA-to-machine lowering

Added machine_lowering.py to lower the currently supported scalar SSA subset into machine IR. It maps SSA values to virtual registers, lowers constants, arithmetic, comparisons, unary operations and calls, preserves CFG terminators, and carries phi inputs into explicit MachinePhi records. Short-circuit boolean operators are deliberately rejected until they are expanded into control flow; this avoids changing their side-effect semantics. Spill insertion, phi parallel-copy resolution, target ABI lowering and machine-code emission remain future work.


### Machine phi resolution

`machine_phis.py` removes explicit machine phi nodes by scheduling edge-specific parallel copies. It inserts copies in a predecessor when the edge is unambiguous, splits multi-successor predecessor edges so copies run only on the selected edge, and uses a temporary virtual register to break copy cycles. This pass requires phi inputs to match the actual CFG predecessor set. It does not yet insert spill code or emit target instructions.


### Machine spill insertion

`machine_spills.py` materializes an explicitly supplied set of spilled virtual registers. It assigns deterministic aligned frame-relative slots, reloads spilled uses into short-lived virtual registers, stores spilled definitions, rewrites spilled base/index registers inside memory operands, and saves spilled incoming parameters in a dedicated synthetic prologue block. The result reports slot layout and aligned frame size. The target backend must still establish the frame-base convention and emit the actual loads/stores; this pass does not perform machine-register allocation itself. Resolve machine phis before running it.


### Initial x86-64 NASM backend

`x86_64.py` emits NASM Intel-syntax assembly for a deliberately restricted System V AMD64 subset. It currently uses stack homes for every virtual register (a correctness-first strategy rather than physical register allocation), supports integer/boolean constants, copies, arithmetic, comparisons, unary operations, 64-bit memory loads/stores, direct calls with up to six register arguments, CFG branches, and returns. It rejects strings, indirect calls, and unsupported argument counts. Spill frame operands are interpreted as rbp-relative. The emitter has text-level regression tests; the CI workflow does not yet assemble or execute the generated NASM. A real assembler/linker integration, runtime ABI, string representation, and optimized physical register assignment remain future work.


The x86-64 emitter reserves separate stack regions for virtual-register homes and negative-displacement spill slots, preventing the two storage classes from aliasing. Regression coverage verifies the adjusted rbp-relative offsets. The full Python suite and hello example passed in GitHub Actions run #118.


### End-to-end source-to-NASM driver

`compiler.py` exposes `compile_function_to_nasm(source, function_name)`. It parses and type-checks Y source, lowers to typed IR and CFG, converts and optimizes SSA, lowers to machine IR, resolves machine phis, and emits NASM through the current x86-64 subset. It compiles one named function per call; top-level executable code is not silently included. Current backend restrictions still apply (notably integer/bool-oriented native operations and no string runtime). Regression tests cover a typed arithmetic function, a control-flow merge requiring phi resolution, missing function diagnostics, and rejection of unsupported string return output. GitHub Actions run #121 completed its core regression and hello-example steps successfully.


### NASM assembler integration

The CI workflow now installs NASM and runs `test_nasm_integration.py`. That test compiles a Y function containing arithmetic and a control-flow merge through the full source-to-NASM pipeline, assembles the generated output with `nasm -f elf64`, and verifies a non-empty ELF64 object file is produced. GitHub Actions run #124 passed, including NASM installation, the full Python test suite (including the real assembler test), and the Hello Y check. This validates assembly syntax and object generation; it does not yet link or execute the generated object.


### Native execution smoke test

The NASM integration test now goes beyond object generation: CI appends a small freestanding Linux `_start` wrapper, assembles the generated Y function, links it with GNU `ld`, executes the resulting ELF64 program, and checks its exit status. The test calls a compiled Y function with two integer arguments and verifies the computed result (7 * 3 + 4 = 25). GitHub Actions run #126 passed the full regression suite, NASM installation, native assemble/link/execute integration test, and Hello Y check. This is a narrow Linux x86-64 smoke test, not yet a general executable driver or complete ABI/runtime.


### Expanded native execution regression coverage

The Linux NASM integration suite now executes three end-to-end cases: the original arithmetic/conditional function, a loop with back-edge phi values, and signed integer division/remainder. Each case compiles Y source through the compiler pipeline, assembles and links the emitted NASM, then checks the native process exit status. The expanded suite is running in GitHub Actions; its result must be checked before treating these cases as verified. This remains a Linux x86-64 subset and does not add a general program entry point, runtime, string support, or Windows backend.


### Native signed division semantics

The x86-64 emitter now corrects the hardware `idiv` truncation result to match Y's reference semantics: integer division rounds down (floor division), and remainder follows the corresponding modulo result. When dividend and divisor signs differ and the hardware remainder is non-zero, generated code adjusts the quotient down by one and adds the divisor to the remainder. The native integration test covers `-29 / 5 == -6` and `-29 % 5 == 1`. CI verification is pending.


### Machine-level register allocation planning

Added `machine_regalloc.py` with machine-IR block liveness and deterministic interference-graph colouring. Address base/index registers count as uses, and unresolved machine phis are rejected. The allocator returns abstract colour indices and an explicit spill set; it is **not yet connected to x86-64 emission**. Call-clobber constraints, physical register names, callee-save preservation, and spill integration remain future work.


### Allocation-aware native emitter (prototype)

The compiler now exposes `compile_function_to_allocated_nasm`, which runs the same typed IR/CFG/SSA pipeline, resolves machine phis, allocates virtual registers, maps them to System V callee-saved registers, and emits a physical-register NASM prototype. The emitter saves/restores used callee-saved registers and maintains 16-byte stack alignment around calls. It currently rejects spills, memory operations, division/modulo, and unsupported types; `compile_function_to_nasm` remains the stack-home fallback.
