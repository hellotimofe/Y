"""Command-line driver for the experimental Linux x86-64 Y native compiler."""
from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile

from compiler import compile_executable_to_nasm
from ycore import YError


def build(source_path: pathlib.Path, output_path: pathlib.Path, *,
          entry_point: str = "main", allocated: bool = False,
          assembly_only: bool = False) -> None:
    source = source_path.read_text(encoding="utf-8")
    assembly = compile_executable_to_nasm(
        source, entry_point=entry_point, allocated=allocated
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if assembly_only:
        output_path.write_text(assembly, encoding="utf-8")
        return

    nasm = shutil.which("nasm")
    linker = shutil.which("ld")
    if not nasm:
        raise RuntimeError("NASM was not found; install NASM to build native executables")
    if not linker:
        raise RuntimeError("GNU ld was not found; install binutils to link native executables")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="y-build-") as temp:
        object_path = pathlib.Path(temp) / "program.o"
        assembled = subprocess.run(
            [nasm, "-f", "elf64", str(_write_temp_assembly(temp, assembly)),
             "-o", str(object_path)],
            text=True, capture_output=True, check=False,
        )
        if assembled.returncode:
            raise RuntimeError("NASM failed:\n" + assembled.stderr.strip())
        linked = subprocess.run(
            [linker, "-o", str(output_path), str(object_path)],
            text=True, capture_output=True, check=False,
        )
        if linked.returncode:
            raise RuntimeError("GNU ld failed:\n" + linked.stderr.strip())


def _write_temp_assembly(directory: str, assembly: str) -> pathlib.Path:
    path = pathlib.Path(directory) / "program.asm"
    path.write_text(assembly, encoding="utf-8")
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="ycc",
        description="Compile the supported Y subset to a Linux x86-64 executable.",
    )
    parser.add_argument("source", type=pathlib.Path, help="input .y source file")
    parser.add_argument("-o", "--output", type=pathlib.Path,
                        help="output executable or assembly file")
    parser.add_argument("--entry", default="main",
                        help="zero-argument Y entry function (default: main)")
    parser.add_argument("--allocated", action="store_true",
                        help="use the experimental physical-register backend")
    parser.add_argument("--emit-asm", action="store_true",
                        help="write NASM assembly instead of linking an executable")
    args = parser.parse_args(argv)

    default_suffix = ".asm" if args.emit_asm else ""
    output = args.output or args.source.with_suffix(default_suffix)
    try:
        build(args.source, output, entry_point=args.entry,
              allocated=args.allocated, assembly_only=args.emit_asm)
    except (OSError, UnicodeError, ValueError, YError, RuntimeError) as error:
        print(f"ycc: error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
