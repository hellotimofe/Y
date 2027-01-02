"""End-to-end source-to-NASM driver for the supported integer Y subset.

This composes the existing verified compiler stages. It intentionally compiles
one named Y function at a time; top-level executable statements and unsupported
types are not silently omitted or guessed.
"""
from __future__ import annotations

from dataclasses import replace

from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from ssa import convert_to_ssa
from optimizer import optimize_pipeline
from machine_lowering import lower_ssa_to_machine
from machine_phis import resolve_machine_phis
from x86_64 import emit_x86_64_nasm, emit_x86_64_nasm_allocated


class YNativeCompileError(ValueError):
    """Raised when a source program cannot use the current native subset."""


def compile_function_to_nasm(source: str, function_name: str) -> str:
    """Compile one named Y function through typed IR, SSA and x86-64 NASM."""
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    if not isinstance(function_name, str) or not function_name:
        raise ValueError("function_name must be a non-empty string")

    tree = Parser(lex(source)).parse()
    typed_program = lower_to_ir(tree)
    cfg_program = lower_to_cfg(typed_program)
    matches = [function for function in cfg_program.functions
               if function.name == function_name]
    if not matches:
        raise YNativeCompileError(f"Y function '{function_name}' was not found")
    if len(matches) != 1:
        raise YNativeCompileError(f"Y function '{function_name}' is ambiguous")

    cfg_function = matches[0]
    ssa_function = convert_to_ssa(cfg_function)
    optimized_ssa = optimize_pipeline(ssa_function, cfg_function)
    machine_function = lower_ssa_to_machine(cfg_function, optimized_ssa)
    resolved_machine = resolve_machine_phis(machine_function)
    return emit_x86_64_nasm(resolved_machine)



def compile_function_to_allocated_nasm(source: str, function_name: str) -> str:
    """Compile one named Y function using physical-register allocation.

    This experimental backend supports the tested scalar and length-prefixed
    string subset, with bounded spill rewriting. Use compile_function_to_nasm
    for the wider stack-home backend fallback when an operation is unsupported.
    """
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    if not isinstance(function_name, str) or not function_name:
        raise ValueError("function_name must be a non-empty string")
    tree = Parser(lex(source)).parse()
    typed_program = lower_to_ir(tree)
    cfg_program = lower_to_cfg(typed_program)
    matches = [function for function in cfg_program.functions
               if function.name == function_name]
    if not matches:
        raise YNativeCompileError(f"Y function '{function_name}' was not found")
    if len(matches) != 1:
        raise YNativeCompileError(f"Y function '{function_name}' is ambiguous")
    cfg_function = matches[0]
    ssa_function = convert_to_ssa(cfg_function)
    optimized_ssa = optimize_pipeline(ssa_function, cfg_function)
    machine_function = lower_ssa_to_machine(cfg_function, optimized_ssa)
    resolved_machine = resolve_machine_phis(machine_function)
    return emit_x86_64_nasm_allocated(resolved_machine)


def compile_program_to_nasm(source: str, *, allocated: bool = False) -> str:
    """Compile every function in a Y source file into one NASM translation unit.

    This is a first whole-source compilation step: all functions are emitted
    together so direct calls between functions can be linked without manually
    compiling and concatenating each function. Top-level executable statements
    and unsupported language features remain rejected by the existing frontend
    and lowering stages.
    """
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    tree = Parser(lex(source)).parse()
    typed_program = lower_to_ir(tree)
    cfg_program = lower_to_cfg(typed_program)
    if not cfg_program.functions:
        raise YNativeCompileError("Y source contains no compilable functions")

    emitter = emit_x86_64_nasm_allocated if allocated else emit_x86_64_nasm
    assembly = []
    names = set()
    for cfg_function in cfg_program.functions:
        if cfg_function.name in names:
            raise YNativeCompileError(
                f"duplicate Y function '{cfg_function.name}' in native program"
            )
        names.add(cfg_function.name)
        ssa_function = convert_to_ssa(cfg_function)
        optimized_ssa = optimize_pipeline(ssa_function, cfg_function)
        machine_function = lower_ssa_to_machine(cfg_function, optimized_ssa)
        for block in machine_function.blocks:
            updated_instructions = []
            for instruction in block.instructions:
                if instruction.opcode == "call" and instruction.operands[0] == "len":
                    if len(instruction.operands) != 3 or getattr(instruction.operands[2], "type_name", None) != "string":
                        raise YNativeCompileError("native len currently accepts exactly one string argument")
                    instruction = replace(instruction, operands=("y_string_length", *instruction.operands[1:]))
                updated_instructions.append(instruction)
            block = replace(block, instructions=tuple(updated_instructions))
            machine_function = replace(
                machine_function,
                blocks=tuple(block if candidate.id == block.id else candidate
                             for candidate in machine_function.blocks),
            )
            for instruction in block.instructions:
                if instruction.opcode == "call" and instruction.operands[0] == "print":
                    arguments = instruction.operands[2:]
                    if len(arguments) != 1:
                        raise YNativeCompileError(
                            "native print currently accepts exactly one integer argument"
                        )
                    argument = arguments[0]
                    if not hasattr(argument, "type_name") or argument.type_name not in {"int", "string"}:
                        raise YNativeCompileError(
                            "native print currently accepts one integer or string argument"
                        )
                    if argument.type_name == "string":
                        updated = []
                        for item in block.instructions:
                            if item.opcode == "call" and item.operands[0] == "print":
                                args = item.operands[2:]
                                if len(args) == 1 and getattr(args[0], "type_name", None) == "string":
                                    item = replace(item, operands=("print_string", *item.operands[1:]))
                            updated.append(item)
                        block = replace(block, instructions=tuple(updated))
                        machine_function = replace(
                            machine_function,
                            blocks=tuple(block if candidate.id == block.id else candidate
                                         for candidate in machine_function.blocks),
                        )
        resolved_machine = resolve_machine_phis(machine_function)
        assembly.append(emitter(resolved_machine))
    return "\n".join(assembly)




# Freestanding Linux runtime intrinsic: print one signed integer followed by a newline.
# This helper uses only the Linux write syscall; it does not depend on libc.
_STRING_CONCAT_RUNTIME = r"""
section .bss
align 8
y_string_arena_next: resq 1
y_string_arena_remaining: resq 1
section .text

global y_string_concat
y_string_concat:
    push rbp
    mov rbp, rsp
    push rbx
    push r12
    push r13
    push r14
    push r15
    sub rsp, 24
    mov r12, rdi
    mov r13, rsi
    mov r15, [r12]
    mov rbx, [r13]

    ; required = header + payload + trailing sentinel
    mov rax, r15
    add rax, rbx
    jc .failed
    mov r14, rax
    add r14, 9
    jc .failed
    mov [rbp - 48], r14

    ; Reuse the current arena when it has enough free bytes.
    cmp qword [y_string_arena_remaining], r14
    jb .new_arena
    mov r14, [y_string_arena_next]
    mov rax, [y_string_arena_remaining]
    sub rax, [rbp - 48]
    mov [y_string_arena_remaining], rax
    mov rax, [rbp - 48]
    add [y_string_arena_next], rax
    jmp .copy

.new_arena:
    ; Allocate at least 64 KiB, rounded to whole pages. Existing arenas
    ; remain mapped so previously returned string descriptors stay valid.
    mov rsi, [rbp - 48]
    cmp rsi, 65536
    jae .round_pages
    mov esi, 65536
.round_pages:
    add rsi, 4095
    jc .failed
    and rsi, -4096
    mov [rbp - 56], rsi
    xor edi, edi
    mov edx, 3
    mov r10d, 34
    mov r8, -1
    xor r9d, r9d
    mov eax, 9
    syscall
    test rax, rax
    js .failed
    mov r14, rax
    mov rax, [rbp - 56]
    sub rax, [rbp - 48]
    mov [y_string_arena_remaining], rax
    mov rax, r14
    add rax, [rbp - 48]
    mov [y_string_arena_next], rax

.copy:
    mov rax, r15
    add rax, rbx
    mov [r14], rax
    lea rdi, [r14 + 8]
    lea rsi, [r12 + 8]
    mov rcx, r15
    rep movsb
    lea rsi, [r13 + 8]
    mov rcx, rbx
    rep movsb
    mov byte [rdi], 0
    mov rax, r14
    add rsp, 24
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    pop rbp
    ret

.failed:
    mov eax, 60
    mov edi, 70
    syscall
    ud2
"""

_STRING_LENGTH_RUNTIME = r"""
global y_string_length
y_string_length:
    mov rax, [rdi]
    ret
"""

_STRING_EQUAL_RUNTIME = r"""
global y_string_equal
y_string_equal:
    mov rax, [rdi]
    cmp rax, [rsi]
    jne .different
    lea rdi, [rdi + 8]
    lea rsi, [rsi + 8]
    mov rcx, rax
.compare:
    test rcx, rcx
    je .equal
    mov dl, [rdi]
    cmp dl, [rsi]
    jne .different
    inc rdi
    inc rsi
    dec rcx
    jmp .compare
.equal:
    mov eax, 1
    ret
.different:
    xor eax, eax
    ret
"""

_STRING_PRINT_RUNTIME = r"""
global print_string
print_string:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    lea r8, [rdi + 8]
    mov r9, [rdi]

.payload:
    test r9, r9
    jz .newline_start
    mov eax, 1
    mov edi, 1
    mov rsi, r8
    mov rdx, r9
    syscall
    cmp rax, -4
    je .payload
    test rax, rax
    jle .write_failed
    add r8, rax
    sub r9, rax
    jmp .payload

.newline_start:
    mov byte [rbp - 1], 10
    lea r8, [rbp - 1]
    mov r9d, 1
.newline:
    mov eax, 1
    mov edi, 1
    mov rsi, r8
    mov rdx, r9
    syscall
    cmp rax, -4
    je .newline
    test rax, rax
    jle .write_failed
    add r8, rax
    sub r9, rax
    jnz .newline

    mov rsp, rbp
    pop rbp
    ret

.write_failed:
    ; A zero-length write or any non-EINTR error is fatal in this
    ; freestanding runtime; never silently truncate a Y string.
    mov eax, 60
    mov edi, 74
    syscall
    ud2
"""

_INTEGER_PRINT_RUNTIME = r"""
global print
print:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    lea rsi, [rbp - 1]
    mov byte [rsi], 10
    mov rax, rdi
    xor r8d, r8d
    test rax, rax
    jns .digits
    mov r8b, 1
    neg rax
.digits:
    mov ecx, 10
.convert:
    xor edx, edx
    div rcx
    add dl, '0'
    dec rsi
    mov [rsi], dl
    test rax, rax
    jne .convert
    test r8b, r8b
    jz .write_start
    dec rsi
    mov byte [rsi], '-'
.write_start:
    lea rdx, [rbp - 1]
    sub rdx, rsi
    inc rdx
    mov r8, rsi
    mov r9, rdx
.write:
    test r9, r9
    jz .done
    mov eax, 1
    mov edi, 1
    mov rsi, r8
    mov rdx, r9
    syscall
    cmp rax, -4
    je .write
    test rax, rax
    jle .write_failed
    add r8, rax
    sub r9, rax
    jmp .write
.done:
    mov rsp, rbp
    pop rbp
    ret
.write_failed:
    mov eax, 60
    mov edi, 74
    syscall
    ud2
"""

def compile_executable_to_nasm(
    source: str, *, entry_point: str = "main", allocated: bool = False
) -> str:
    """Compile a zero-argument Y entry function into a Linux x86-64 executable.

    The generated ELF entry stub calls the selected Y function and exits via
    the Linux x86-64 syscall ABI. An integer result becomes the process exit
    status; a void result exits successfully. This is deliberately Linux-only.
    """
    if not isinstance(entry_point, str) or not entry_point:
        raise ValueError("entry_point must be a non-empty string")

    tree = Parser(lex(source)).parse()
    typed_program = lower_to_ir(tree)
    cfg_program = lower_to_cfg(typed_program)
    matches = [fn for fn in cfg_program.functions if fn.name == entry_point]
    if not matches:
        raise YNativeCompileError(
            f"entry function '{entry_point}' was not found"
        )
    if len(matches) != 1:
        raise YNativeCompileError(
            f"entry function '{entry_point}' is ambiguous"
        )
    entry = matches[0]
    if entry.params:
        raise YNativeCompileError(
            f"entry function '{entry_point}' must not take parameters"
        )
    if entry.return_type not in {"int", "void"}:
        raise YNativeCompileError(
            f"entry function '{entry_point}' must return i32/i64 or void"
        )

    assembly = compile_program_to_nasm(source, allocated=allocated)
    # print is a built-in in the frontend. Supply its initial native implementation
    # as a freestanding Linux syscall helper, without linking a C runtime.
    assembly += "\n" + _INTEGER_PRINT_RUNTIME + "\n" + _STRING_PRINT_RUNTIME + "\n" + _STRING_CONCAT_RUNTIME + "\n" + _STRING_EQUAL_RUNTIME + "\n" + _STRING_LENGTH_RUNTIME
    if entry.return_type == "int":
        exit_code = "    mov edi, eax"
    else:
        exit_code = "    xor edi, edi"
    startup = (
        "\nbits 64\ndefault rel\nglobal _start\n"
        "_start:\n"
        f"    call {entry_point}\n"
        f"{exit_code}\n"
        "    mov eax, 60\n"
        "    syscall\n"
    )
    return assembly + startup
