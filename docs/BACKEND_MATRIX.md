# Compiler Backend Feature Matrix

This matrix is intentionally conservative. It records broad implementation boundaries from the retained project notes and source snapshot, not a guarantee that every construct works in every combination.

| Capability | Python frontend / typed path | C / IR backend | Direct Linux ELF64 path | Y bootstrap |
|---|---|---|---|---|
| Lexing and structural parsing | Implemented for current subset | Consumes lowered representation | Uses bounded parser/typed AST | Restricted streaming parser |
| Integer expressions | Supported in selected paths | Supported subset | Supported subset | Limited |
| Functions and control flow | Parsed/validated subset | Supported subset | Supported subset | Restricted subset |
| Strings | Literal/interpolation work exists in frontend history | Backend support varies | Limited literal output; mutable strings unsupported | Limited |
| Arrays | Frontend and selected backend support | Partial | Limited constant/mutable integer array support | Not general |
| Records/structs | Typed record work exists | Partial | Limited record handling | Not general |
| Native executable output | Not itself a backend | Via generated C and external compiler | Linux x86-64 ELF subset | Emits C for later compilation |
| Windows-native backend | Not established | C toolchain dependent | Not implemented | Not established |
| Full self-hosting | Not achieved | Not applicable | Not achieved | Restricted bootstrap only |

## How to use this table

- "Supported subset" means only the constructs covered by the relevant implementation and tests.
- A construct accepted by the parser may still fail semantic analysis or code generation.
- The C backend's native executable build depends on a C compiler.
- The direct ELF backend is not a replacement for the full C/IR path.
- The bootstrap compiler is a restricted compiler stage, not a complete Y compiler.

Update this matrix only when source and tests demonstrate a capability on the named path.
