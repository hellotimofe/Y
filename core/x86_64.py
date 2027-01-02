"""Initial System V x86-64 NASM emitter for the integer machine-IR subset.

This deliberately uses stack homes for all virtual registers. It is a correctness-
first instruction-selection milestone, not an optimizing physical-register allocator.
"""
from __future__ import annotations

from machine_ir import (
    Immediate, MachineFunction, MemoryOperand, VirtualRegister,
    verify_machine_function,
)


ARG_REGISTERS = ("rdi", "rsi", "rdx", "rcx", "r8", "r9")


class X64EmitError(ValueError):
    pass


def emit_x86_64_nasm(function: MachineFunction) -> str:
    """Emit NASM Intel-syntax assembly using the System V AMD64 calling convention.

    Supported: integer/bool constants, copies, arithmetic, comparisons, unary
    negation/not, frame-relative or register-indirect 64-bit loads/stores,
    direct calls with register and stack-passed integer arguments, branches and returns.
    The stack-home emitter uses length-prefixed string descriptors; indirect
    calls and string support in the allocated-register emitter remain unsupported.
    """
    verify_machine_function(function)
    if function.return_type not in {"int", "bool", "string", "void"}:
        raise X64EmitError("x86-64 prototype supports int, bool, string, and void returns")
    for reg in function.params:
        if reg.type_name not in {"int", "bool", "string"}:
            raise X64EmitError("x86-64 prototype supports only integer, boolean, and string parameters")

    count = function.virtual_register_count

    # Virtual-register homes occupy the first region below rbp. The spill pass
    # uses negative base-less displacements; place that region below all homes
    # so spill slots cannot alias virtual-register storage.
    spill_extent = 0
    for block in function.blocks:
        for instruction in block.instructions:
            for operand in instruction.operands:
                if isinstance(operand, MemoryOperand) and operand.base is None and operand.index is None:
                    if operand.displacement < 0:
                        spill_extent = max(spill_extent, abs(operand.displacement))
    frame_size = ((count * 8 + spill_extent + 15) // 16) * 16
    lines = ["bits 64", "default rel", f"global {function.name}", f"{function.name}:"]
    lines += ["    push rbp", "    mov rbp, rsp"]
    if frame_size:
        lines.append(f"    sub rsp, {frame_size}")

    string_data = []
    def slot(reg):
        if reg.type_name not in {"int", "bool", "ptr", "string"}:
            raise X64EmitError(f"unsupported register type '{reg.type_name}'")
        return f"[rbp - {(reg.id + 1) * 8}]"

    for index, param in enumerate(function.params):
        if index >= len(ARG_REGISTERS):
            raise X64EmitError("more than six parameters are not supported yet")
        if param.type_name == "int":
            # The Y integer ABI value is consumed as a signed 32-bit scalar.
            # Upper argument-register bits are not a reliable sign extension.
            lines.append(f"    movsxd rax, {ARG_REGISTERS[index].replace('r', 'e') if ARG_REGISTERS[index] not in {'r8', 'r9'} else ('r8d' if ARG_REGISTERS[index] == 'r8' else 'r9d')}")
            lines.append(f"    mov {slot(param)}, rax")
        elif param.type_name == "bool":
            source = {"rdi":"dil", "rsi":"sil", "rdx":"dl", "rcx":"cl", "r8":"r8b", "r9":"r9b"}[ARG_REGISTERS[index]]
            lines.append(f"    movzx eax, {source}")
            lines.append(f"    mov {slot(param)}, rax")
        else:
            lines.append(f"    mov rax, {ARG_REGISTERS[index]}")
            lines.append(f"    mov {slot(param)}, rax")

    def load(reg, target="rax"):
        lines.append(f"    mov {target}, {slot(reg)}")

    def store(reg, source="rax"):
        lines.append(f"    mov {slot(reg)}, {source}")

    def memory_address(mem):
        if not isinstance(mem, MemoryOperand):
            raise X64EmitError("expected memory operand")
        if mem.size != 8:
            raise X64EmitError("only 8-byte memory operations are supported")
        parts = []
        if mem.base is not None:
            load(mem.base, "r10")
            parts.append("r10")
        if mem.index is not None:
            load(mem.index, "r11")
            parts.append(f"r11*{mem.scale}")
        if not parts:
            # The spill pass defines base-less displacements relative to rbp.
            if mem.displacement < 0:
                expression = f"rbp - {count * 8 + abs(mem.displacement)}"
            else:
                expression = f"rbp + {mem.displacement}"
        else:
            expression = " + ".join(parts)
            if mem.displacement < 0:
                expression += f" - {abs(mem.displacement)}"
            elif mem.displacement > 0:
                expression += f" + {mem.displacement}"
        return f"[{expression}]"

    for block in function.blocks:
        lines.append(f".L{function.name}_{block.id}:")
        for ins in block.instructions:
            op, args = ins.opcode, ins.operands
            if op == "const":
                dst, value = args
                if not isinstance(value, Immediate):
                    raise X64EmitError("constant instruction requires an immediate")
                if value.type_name in {"int", "bool"}:
                    lines.append(f"    mov rax, {int(value.value)}")
                    store(dst)
                elif value.type_name == "string":
                    label = f".L{function.name}_str_{dst.id}"
                    encoded = value.value.encode("utf-8")
                    byte_values = ", ".join(str(byte) for byte in encoded + bytes([0]))
                    string_data.append(f"{label}: dq {len(encoded)}")
                    string_data.append(f"    db {byte_values}")
                    lines.append(f"    lea rax, [rel {label}]")
                    store(dst)
                else:
                    raise X64EmitError("unsupported constant type")
            elif op in {"copy", "move"}:
                dst, src = args
                if not isinstance(src, VirtualRegister):
                    raise X64EmitError("copy source must be a virtual register")
                load(src)
                store(dst)
            elif op == "concat":
                dst, left, right = args
                if not isinstance(left, VirtualRegister) or not isinstance(right, VirtualRegister):
                    raise X64EmitError("string concatenation operands must be virtual registers")
                load(left, "rdi")
                load(right, "rsi")
                lines.append("    call y_string_concat")
                store(dst)
            elif op in {"add", "sub", "mul", "div", "mod",
                        "eq", "ne", "lt", "le", "gt", "ge"}:
                dst, left, right = args
                load(left)
                if isinstance(right, VirtualRegister):
                    lines.append(f"    mov r11, {slot(right)}")
                elif isinstance(right, Immediate) and right.type_name == "int":
                    lines.append(f"    mov r11, {int(right.value)}")
                else:
                    raise X64EmitError(f"unsupported right operand for {op}")
                if op in {"eq", "ne"} and left.type_name == "string" and right.type_name == "string":
                    lines.append("    mov rdi, rax")
                    lines.append("    mov rsi, r11")
                    lines.append("    call y_string_equal")
                    if op == "ne":
                        lines.append("    xor eax, 1")
                elif op == "add":
                    label = f".L{function.name}_overflow_{block.id}_{len(lines)}"
                    lines += ["    add rax, r11", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                elif op == "sub":
                    label = f".L{function.name}_overflow_{block.id}_{len(lines)}"
                    lines += ["    sub rax, r11", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                elif op == "mul":
                    label = f".L{function.name}_overflow_{block.id}_{len(lines)}"
                    lines += ["    imul rax, r11", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                elif op in {"div", "mod"}:
                    # Y follows floor-division semantics (like the reference
                    # interpreter), while x86 idiv truncates toward zero.
                    # Correct the quotient and remainder when signs differ.
                    label = f".L{function.name}_floor_{block.id}_{len(lines)}"
                    lines += [
                        "    test r11, r11",
                        f"    jnz .L{function.name}_div_nonzero_{block.id}_{len(lines)}",
                        "    mov eax, 60",
                        "    mov edi, 73",
                        "    syscall",
                        "    ud2",
                        f".L{function.name}_div_nonzero_{block.id}_{len(lines)}:",
                        "    mov r10, -9223372036854775808",
                        "    cmp rax, r10",
                        f"    jne .L{function.name}_div_safe_{block.id}_{len(lines)}",
                        "    cmp r11, -1",
                        f"    jne .L{function.name}_div_safe_{block.id}_{len(lines)}",
                        "    mov eax, 60",
                        "    mov edi, 72",
                        "    syscall",
                        "    ud2",
                        f".L{function.name}_div_safe_{block.id}_{len(lines)}:",
                        "    cqo",
                        "    idiv r11",
                        "    test rdx, rdx",
                        f"    jz {label}_done",
                        f"    js {label}_negative_remainder",
                        "    test r11, r11",
                        f"    jns {label}_done",
                        f"    jmp {label}_adjust",
                        f"{label}_negative_remainder:",
                        "    test r11, r11",
                        f"    js {label}_done",
                        f"{label}_adjust:",
                        "    dec rax",
                        "    add rdx, r11",
                        f"{label}_done:",
                    ]
                    if op == "mod":
                        lines.append("    mov rax, rdx")
                else:
                    condition = {"eq":"e", "ne":"ne", "lt":"l",
                                 "le":"le", "gt":"g", "ge":"ge"}[op]
                    lines += ["    cmp rax, r11", f"    set{condition} al", "    movzx rax, al"]
                store(dst)
            elif op in {"neg", "not"}:
                dst, src = args
                load(src)
                if op == "neg":
                    label = f".L{function.name}_neg_overflow_{block.id}_{len(lines)}"
                    lines += ["    neg rax", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                else:
                    lines.append("    test rax, rax")
                    lines.append("    sete al")
                    lines.append("    movzx rax, al")
                store(dst)
            elif op == "load":
                dst, mem = args
                address = memory_address(mem)
                lines.append(f"    mov rax, {address}")
                store(dst)
            elif op == "store":
                mem, src = args
                address = memory_address(mem)
                if isinstance(src, VirtualRegister):
                    load(src)
                elif isinstance(src, Immediate) and src.type_name in {"int", "bool"}:
                    lines.append(f"    mov rax, {int(src.value)}")
                else:
                    raise X64EmitError("unsupported store value")
                lines.append(f"    mov {address}, rax")
            elif op == "call":
                callee, destination, *arguments = args
                if not isinstance(callee, str):
                    raise X64EmitError("indirect calls are not supported")
                if len(arguments) > len(ARG_REGISTERS):
                    raise X64EmitError("calls with more than six arguments are not supported")
                for index, argument in enumerate(arguments):
                    if not isinstance(argument, VirtualRegister):
                        raise X64EmitError("call arguments must be virtual registers")
                    load(argument, ARG_REGISTERS[index])
                lines.append(f"    call {callee}")
                if destination is not None:
                    store(destination)
            else:
                raise X64EmitError(f"unsupported x86-64 instruction '{op}'")

        term = block.terminator
        if term.opcode == "jump":
            lines.append(f"    jmp .L{function.name}_{term.targets[0]}")
        elif term.opcode == "branch":
            load(term.operands[0])
            lines.append("    test rax, rax")
            lines.append(f"    jnz .L{function.name}_{term.targets[0]}")
            lines.append(f"    jmp .L{function.name}_{term.targets[1]}")
        elif term.opcode == "return":
            if term.operands:
                value = term.operands[0]
                if not isinstance(value, VirtualRegister):
                    raise X64EmitError("return value must be a virtual register")
                load(value)
            lines += ["    mov rsp, rbp", "    pop rbp", "    ret"]
        elif term.opcode == "unreachable":
            lines.append("    ud2")
        else:
            raise X64EmitError(f"unsupported terminator '{term.opcode}'")

    if string_data:
        lines += ["section .rodata", *string_data, "section .text"]
    return "\n".join(lines) + "\n"



def emit_x86_64_nasm_allocated(function: MachineFunction) -> str:
    """Emit allocated System V x86-64 code for scalar and descriptor strings.

    Supports integer/bool operations, length-prefixed string literals, string
    concatenation and equality helpers, direct calls, register/stack arguments,
    register-indirect memory operations, and materialized spills. The stack-home
    emitter remains the broader fallback for unsupported machine operations.
    """
    from machine_regalloc import allocate_machine_registers, map_allocation_to_sysv
    from machine_spills import insert_machine_spills

    verify_machine_function(function)
    allocation = allocate_machine_registers(function, register_count=5)
    spill_frame_size = 0
    spill_rounds = 0
    while allocation.spills and spill_rounds < 8:
        spill_result = insert_machine_spills(
            function, allocation.spills, stack_alignment=16,
            base_offset=spill_frame_size,
        )
        function = spill_result.function
        spill_frame_size = spill_result.frame_size
        allocation = allocate_machine_registers(function, register_count=5)
        spill_rounds += 1
    if allocation.spills:
        raise X64EmitError("spill rewriting did not converge within eight rounds")
    # Also honor spill slots materialized by an earlier machine-IR pass.
    frame_extent = spill_frame_size
    for block in function.blocks:
        for instruction in block.instructions:
            for operand in instruction.operands:
                if (isinstance(operand, MemoryOperand) and operand.base is None
                        and operand.index is None and operand.displacement < 0):
                    frame_extent = max(frame_extent, abs(operand.displacement))
        for operand in block.terminator.operands:
            if (isinstance(operand, MemoryOperand) and operand.base is None
                    and operand.index is None and operand.displacement < 0):
                frame_extent = max(frame_extent, abs(operand.displacement))
    spill_frame_size = ((frame_extent + 15) // 16) * 16
    plan = map_allocation_to_sysv(allocation)
    registers = plan.physical_registers

    def phys(value):
        try:
            return registers[value]
        except KeyError as exc:
            raise X64EmitError(f"virtual register {value.id} has no physical allocation") from exc

    lines = ["bits 64", "default rel", f"global {function.name}", f"{function.name}:"]
    lines += ["    push rbp", "    mov rbp, rsp"]
    for reg in plan.used_callee_saved:
        lines.append(f"    push {reg}")
    # SysV requires rsp to be 16-byte aligned immediately before CALL.
    padding = 8 if len(plan.used_callee_saved) % 2 else 0
    stack_adjustment = spill_frame_size + padding
    if stack_adjustment:
        lines.append(f"    sub rsp, {stack_adjustment}")

    for index, param in enumerate(function.params):
        # Unused parameters have no allocated virtual register and need no
        # incoming-value move; their ABI positions are still counted by index.
        if param not in registers:
            continue
        if index < len(ARG_REGISTERS):
            source = ARG_REGISTERS[index]
            if param.type_name == "int":
                source32 = {"rdi":"edi", "rsi":"esi", "rdx":"edx",
                            "rcx":"ecx", "r8":"r8d", "r9":"r9d"}[source]
                lines.append(f"    movsxd rax, {source32}")
            elif param.type_name == "bool":
                source8 = {"rdi":"dil", "rsi":"sil", "rdx":"dl",
                           "rcx":"cl", "r8":"r8b", "r9":"r9b"}[source]
                lines.append(f"    movzx eax, {source8}")
            elif param.type_name in {"ptr", "string"}:
                lines.append(f"    mov rax, {source}")
            else:
                raise X64EmitError("allocated emitter supports integer/bool/pointer/string parameters")
        else:
            # At function entry, [rbp+16] is the first stack-passed argument.
            stack_offset = 16 + (index - len(ARG_REGISTERS)) * 8
            lines.append(f"    mov rax, [rbp + {stack_offset}]")
            if param.type_name == "int":
                lines.append("    movsxd rax, eax")
            elif param.type_name == "bool":
                lines.append("    movzx eax, al")
            elif param.type_name not in {"ptr", "string"}:
                raise X64EmitError("allocated emitter supports integer/bool/pointer/string parameters")
        lines.append(f"    mov {phys(param)}, rax")

    def memory_address(mem):
        if not isinstance(mem, MemoryOperand) or mem.size != 8:
            raise X64EmitError("allocated memory operations require an 8-byte memory operand")
        if mem.base is None and mem.index is None:
            if mem.displacement >= 0:
                raise X64EmitError("frame-relative spill operands require a negative displacement")
            # Spill slots are below saved callee registers in the rbp frame.
            offset = len(plan.used_callee_saved) * 8 + abs(mem.displacement)
            return f"[rbp - {offset}]"
        parts = []
        if mem.base is not None:
            parts.append(phys(mem.base))
        if mem.index is not None:
            parts.append(f"{phys(mem.index)}*{mem.scale}")
        expression = " + ".join(parts)
        if mem.displacement < 0:
            expression += f" - {abs(mem.displacement)}"
        elif mem.displacement > 0:
            expression += f" + {mem.displacement}"
        return f"[{expression}]"

    string_data = []
    for block in function.blocks:
        lines.append(f".L{function.name}_{block.id}:")
        for ins in block.instructions:
            op, args = ins.opcode, ins.operands
            if op == "const":
                dst, value = args
                if not isinstance(value, Immediate):
                    raise X64EmitError("allocated constant requires an immediate")
                if value.type_name in {"int", "bool"}:
                    lines.append(f"    mov {phys(dst)}, {int(value.value)}")
                elif value.type_name == "string":
                    label = f".L{function.name}_allocated_str_{dst.id}"
                    encoded = value.value.encode("utf-8")
                    byte_values = ", ".join(str(byte) for byte in encoded + bytes([0]))
                    string_data.append(f"{label}: dq {len(encoded)}")
                    string_data.append(f"    db {byte_values}")
                    lines.append(f"    lea {phys(dst)}, [rel {label}]")
                else:
                    raise X64EmitError(f"allocated emitter does not support {value.type_name} constants")
            elif op in {"copy", "move"}:
                dst, src = args
                if not isinstance(src, VirtualRegister):
                    raise X64EmitError("copy source must be a virtual register")
                lines.append(f"    mov {phys(dst)}, {phys(src)}")
            elif op == "concat":
                dst, left, right = args
                if not isinstance(left, VirtualRegister) or not isinstance(right, VirtualRegister):
                    raise X64EmitError("string concatenation operands must be virtual registers")
                lines += [f"    mov rdi, {phys(left)}", f"    mov rsi, {phys(right)}",
                          "    call y_string_concat", f"    mov {phys(dst)}, rax"]
            elif op in {"add", "sub", "mul", "div", "mod",
                        "eq", "ne", "lt", "le", "gt", "ge"}:
                dst, left, right = args
                target = phys(dst)
                if isinstance(right, VirtualRegister):
                    rhs = phys(right)
                elif isinstance(right, Immediate) and right.type_name == "int":
                    rhs = str(int(right.value))
                else:
                    raise X64EmitError(f"unsupported right operand for {op}")
                # Allocated values live only in callee-saved registers, so
                # reserved caller-saved scratch registers are safe around calls.
                string_comparison = (op in {"eq", "ne"} and left.type_name == "string"
                                     and isinstance(right, VirtualRegister)
                                     and right.type_name == "string")
                if string_comparison:
                    lines += [f"    mov rdi, {phys(left)}", f"    mov rsi, {phys(right)}",
                              "    call y_string_equal"]
                    if op == "ne":
                        lines.append("    xor eax, 1")
                else:
                    lines.append(f"    mov rax, {phys(left)}")
                if op in {"div", "mod"}:
                    lines.append(f"    mov r11, {rhs}")
                    label = f".L{function.name}_allocated_floor_{block.id}_{len(lines)}"
                    lines += [
                        "    test r11, r11",
                        f"    jnz .L{function.name}_allocated_div_nonzero_{block.id}_{len(lines)}",
                        "    mov eax, 60", "    mov edi, 73", "    syscall", "    ud2",
                        f".L{function.name}_allocated_div_nonzero_{block.id}_{len(lines)}:",
                        "    mov r10, -9223372036854775808",
                        "    cmp rax, r10",
                        f"    jne .L{function.name}_allocated_div_safe_{block.id}_{len(lines)}",
                        "    cmp r11, -1",
                        f"    jne .L{function.name}_allocated_div_safe_{block.id}_{len(lines)}",
                        "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                        f".L{function.name}_allocated_div_safe_{block.id}_{len(lines)}:",
                        "    cqo", "    idiv r11", "    test rdx, rdx",
                        f"    jz {label}_done", f"    js {label}_negative_remainder",
                        "    test r11, r11", f"    jns {label}_done",
                        f"    jmp {label}_adjust", f"{label}_negative_remainder:",
                        "    test r11, r11", f"    js {label}_done",
                        f"{label}_adjust:", "    dec rax", "    add rdx, r11",
                        f"{label}_done:",
                    ]
                    if op == "mod":
                        lines.append("    mov rax, rdx")
                elif string_comparison:
                    pass
                elif op == "add":
                    label = f".L{function.name}_allocated_overflow_{block.id}_{len(lines)}"
                    lines += [f"    add rax, {rhs}", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                elif op == "sub":
                    label = f".L{function.name}_allocated_overflow_{block.id}_{len(lines)}"
                    lines += [f"    sub rax, {rhs}", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                elif op == "mul":
                    label = f".L{function.name}_allocated_overflow_{block.id}_{len(lines)}"
                    lines += [f"    imul rax, {rhs}", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                else:
                    condition = {"eq":"e", "ne":"ne", "lt":"l",
                                 "le":"le", "gt":"g", "ge":"ge"}[op]
                    lines += [f"    cmp rax, {rhs}",
                              f"    set{condition} al", "    movzx eax, al"]
                lines.append(f"    mov {target}, rax")
            elif op in {"neg", "not"}:
                dst, src = args
                target = phys(dst)
                if target != phys(src):
                    lines.append(f"    mov {target}, {phys(src)}")
                if op == "neg":
                    label = f".L{function.name}_allocated_neg_overflow_{block.id}_{len(lines)}"
                    lines += [f"    neg {target}", f"    jo {label}_fail", f"    jmp {label}_done",
                              f"{label}_fail:", "    mov eax, 60", "    mov edi, 72", "    syscall", "    ud2",
                              f"{label}_done:"]
                else:
                    lines += [f"    test {target}, {target}", "    sete al",
                              "    movzx eax, al", f"    mov {target}, rax"]
            elif op == "load":
                dst, mem = args
                lines.append(f"    mov rax, {memory_address(mem)}")
                lines.append(f"    mov {phys(dst)}, rax")
            elif op == "store":
                mem, value = args
                address = memory_address(mem)
                if isinstance(value, VirtualRegister):
                    lines.append(f"    mov rax, {phys(value)}")
                elif isinstance(value, Immediate) and value.type_name in {"int", "bool"}:
                    lines.append(f"    mov rax, {int(value.value)}")
                else:
                    raise X64EmitError("allocated store supports integer/bool values")
                lines.append(f"    mov {address}, rax")
            elif op == "call":
                callee, destination, *arguments = args
                if not isinstance(callee, str):
                    raise X64EmitError("indirect calls are not supported")
                for argument in arguments:
                    if not isinstance(argument, VirtualRegister):
                        raise X64EmitError("call arguments must be virtual registers")
                stack_arguments = arguments[len(ARG_REGISTERS):]
                stack_bytes = ((len(stack_arguments) * 8 + 15) // 16) * 16
                if stack_bytes:
                    lines.append(f"    sub rsp, {stack_bytes}")
                    for index, argument in enumerate(stack_arguments):
                        lines.append(f"    mov rax, {phys(argument)}")
                        lines.append(f"    mov [rsp + {index * 8}], rax")
                for index, argument in enumerate(arguments[:len(ARG_REGISTERS)]):
                    lines.append(f"    mov {ARG_REGISTERS[index]}, {phys(argument)}")
                lines.append(f"    call {callee}")
                if stack_bytes:
                    lines.append(f"    add rsp, {stack_bytes}")
                if destination is not None:
                    lines.append(f"    mov {phys(destination)}, rax")
            else:
                raise X64EmitError(f"allocated emitter does not support '{op}'")

        term = block.terminator
        if term.opcode == "jump":
            lines.append(f"    jmp .L{function.name}_{term.targets[0]}")
        elif term.opcode == "branch":
            condition = phys(term.operands[0])
            lines += [f"    test {condition}, {condition}",
                      f"    jnz .L{function.name}_{term.targets[0]}",
                      f"    jmp .L{function.name}_{term.targets[1]}"]
        elif term.opcode == "return":
            if term.operands:
                lines.append(f"    mov rax, {phys(term.operands[0])}")
            if stack_adjustment:
                lines.append(f"    add rsp, {stack_adjustment}")
            for reg in reversed(plan.used_callee_saved):
                lines.append(f"    pop {reg}")
            lines += ["    mov rsp, rbp", "    pop rbp", "    ret"]
        elif term.opcode == "unreachable":
            lines.append("    ud2")
        else:
            raise X64EmitError(f"unsupported terminator '{term.opcode}'")
    if string_data:
        lines += ["section .rodata", *string_data, "section .text"]
    return "\n".join(lines) + "\n"
