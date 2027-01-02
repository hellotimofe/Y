"""End-to-end source-to-NASM driver for the supported integer Y subset.

This composes the existing verified compiler stages. It intentionally compiles
one named Y function at a time; top-level executable statements and unsupported
types are not silently omitted or guessed.
"""
from __future__ import annotations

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
        resolved_machine = resolve_machine_phis(machine_function)
        assembly.append(emitter(resolved_machine))
    return "\\n".join(assembly)
