# Source snapshot index

The latest retained source snapshot is **Y v7.7 — Immutable Frontend**.

The original ZIP archive contains 214 files in its extracted tree, including the compiler frontend, semantic analysis, AST/IR and backend implementations, bootstrap sources, tests, examples, editor support, assembly experiments and Y OS starter files.

## Main compiler modules

| Path | Role |
|---|---|
| `frontend.py` | Lexer and structural parser |
| `typed_frontend.py` | Typed AST and semantic preflight |
| `semantic.py` | Semantic validation |
| `ast_model.py` | Canonical immutable AST interchange model |
| `ir_backend.py` | Scalar IR and C backend |
| `native_backend.py` | Native code-generation path |
| `unified_backend.py` | Unified backend orchestration |
| `yc.py` | Compiler command-line entry point |
| `y-elf64.py` / `y-elf64-flow.py` | Experimental direct Linux ELF64 paths |

## Other source areas

- `bootstrap/` — Y-written bootstrap compiler and stages.
- `tests/` — regression and feature tests.
- `examples/` — Y example programs.
- `assembly/` — assembly bootstrap experiments.
- `editor/vscode-y/` — VS Code language support.
- `os/` — early Y OS boot/kernel/linker experiments.
- `.github/workflows/` — CI workflow.

## Archive integrity

The retained archive is preserved separately from this repository's text-file commits. The extracted tree includes executable build products and PDF documents as well as source. Those binary files are intentionally not represented as ordinary text files in GitHub through the current connector.

For exact reproduction of the snapshot, use the original `Y_Language_v7.7_Immutable_Frontend.zip` archive. Do not treat this index as a substitute for that archive.
