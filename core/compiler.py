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

    This optimized prototype accepts only the spill-free scalar subset handled
    by the allocation-aware emitter. Use compile_function_to_nasm for the wider
    stack-home backend fallback.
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
global y_string_concat
y_string_concat:
    push rbp
    mov rbp, rsp
    push r12
    push r13
    sub rsp, 16
    mov r12, rdi
    mov r13, rsi
    xor r8d, r8d
.left_length:
    cmp byte [r12 + r8], 0
    je .right_length_start
    inc r8
    jmp .left_length
.right_length_start:
    xor r9d, r9d
.right_length:
    cmp byte [r13 + r9], 0
    je .allocate
    inc r9
    jmp .right_length
.allocate:
    mov [rbp - 24], r8
    mov [rbp - 32], r9
    mov rsi, r8
    add rsi, r9
    jc .failed
    add rsi, 1
    jc .failed
    add rsi, 4095
    jc .failed
    and rsi, -4096
    xor edi, edi
    mov edx, 3
    mov r10d, 34
    mov r8, -1
    xor r9d, r9d
    mov eax, 9
    syscall
    test rax, rax
    js .failed
    mov r10, rax
    mov rdi, rax
    mov rsi, r12
    mov rcx, [rbp - 24]
    rep movsb
    mov rsi, r13
    mov rcx, [rbp - 32]
    rep movsb
    mov byte [rdi], 0
    mov rax, r10
    add rsp, 16
    pop r13
    pop r12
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
    xor eax, eax
.scan:
    cmp byte [rdi + rax], 0
    je .done
    inc rax
    jmp .scan
.done:
    ret
"""

_STRING_EQUAL_RUNTIME = r"""
global y_string_equal
y_string_equal:
    xor eax, eax
.compare:
    mov dl, [rdi]
    cmp dl, [rsi]
    jne .different
    test dl, dl
    je .equal
    inc rdi
    inc rsi
    jmp .compare
.equal:
    mov eax, 1
.different:
    ret
"""

_STRING_PRINT_RUNTIME = r"""
global print_string
print_string:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov rsi, rdi
    xor edx, edx
.length:
    cmp byte [rsi + rdx], 0
    je .write
    inc rdx
    jmp .length
.write:
    mov eax, 1
    mov edi, 1
    syscall
    mov byte [rbp - 1], 10
    lea rsi, [rbp - 1]
    mov edx, 1
    mov eax, 1
    mov edi, 1
    syscall
    mov rsp, rbp
    pop rbp
    ret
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
    jz .write
    dec rsi
    mov byte [rsi], '-'
.write:
    lea rdx, [rbp - 1]
    sub rdx, rsi
    inc rdx
    mov eax, 1
    mov edi, 1
    syscall
    mov rsp, rbp
    pop rbp
    ret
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
