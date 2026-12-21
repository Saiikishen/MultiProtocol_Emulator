"""Two-pass assembler for the provisional v0.1 protocol-engine ISA.

Usage: python -m emulator.assembler SOURCE -o OUTPUT [--format hex|bin]
Hex output is one 32-bit word per line; binary output is little-endian.
Neither output format defines the eventual hardware loader protocol.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
import tempfile

from .isa import NOARG, REG, REGIMM, REGREG, REGTARGET, TARGET, Opcode, encode


class AssemblyError(ValueError):
    """An invalid source program, with its source line when applicable."""


_LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_NUMBER = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+)\Z")
_REGISTER = re.compile(r"[rR]([0-7])\Z")


def _fail(line: int, message: str):
    raise AssemblyError(f"line {line}: {message}")


def _number(token: str, line: int) -> int:
    if not _NUMBER.fullmatch(token):
        _fail(line, f"expected a decimal, hexadecimal or binary integer; got {token!r}")
    unsigned = token.lstrip("+-")
    base = 16 if unsigned.lower().startswith("0x") else 2 if unsigned.lower().startswith("0b") else 10
    try:
        return int(token, base)
    except ValueError:
        _fail(line, "integer literal is too large to parse")


def _bounded(token: str, line: int, minimum: int, maximum: int, description: str) -> int:
    value = _number(token, line)
    if not minimum <= value <= maximum:
        _fail(line, f"{description} must be in {minimum}..{maximum}; got {value}")
    return value


def _register(token: str, line: int) -> int:
    match = _REGISTER.fullmatch(token)
    if not match:
        _fail(line, f"expected register R0..R7; got {token!r}")
    return int(match.group(1))


def assemble(source: str, capacity: int = 256) -> list[int]:
    """Assemble a complete image or raise AssemblyError; labels are case-sensitive.

    Mnemonics, registers and named pin levels are case-insensitive. Commas
    separate operands. '#' and ';' begin comments. No expressions or directives
    are evaluated. Numeric branch targets and labels must address this image.
    """
    if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 65536:
        raise AssemblyError("capacity must be an integer in 1..65536 words")
    if not isinstance(source, str):
        raise AssemblyError("source must be text")

    labels: dict[str, int] = {}
    records: list[tuple[int, Opcode, list[str]]] = []
    for line, original in enumerate(source.splitlines(), start=1):
        body = re.split(r"[#;]", original, maxsplit=1)[0].strip()
        while match := _LABEL.match(body):
            label = match.group(1)
            if label in labels:
                _fail(line, f"duplicate label {label!r}")
            labels[label] = len(records)
            body = body[match.end():].strip()
        if not body:
            continue
        if ":" in body:
            _fail(line, "invalid label syntax")
        parts = body.split(None, 1)
        try:
            op = Opcode[parts[0].upper()]
        except KeyError:
            _fail(line, f"unknown instruction {parts[0]!r}")
        operands = [item.strip() for item in parts[1].split(",")] if len(parts) == 2 else []
        if any(not item for item in operands):
            _fail(line, "empty operand")
        records.append((line, op, operands))
        if len(records) > capacity:
            _fail(line, f"program exceeds capacity of {capacity} words")
    if not records:
        _fail(1, "program is empty")

    def target(token: str, line: int) -> int:
        if _IDENTIFIER.fullmatch(token):
            if token not in labels:
                _fail(line, f"unknown label {token!r}")
            address = labels[token]
        else:
            address = _number(token, line)
        if not 0 <= address < len(records):
            _fail(line, f"branch target {address} is outside the {len(records)}-word image")
        return address

    words = []
    for line, op, operands in records:
        expected = (0 if op in NOARG else 1 if op in REG or op in TARGET or op == Opcode.SLEEP
                    else 3 if op in (Opcode.WAIT, Opcode.BLTU) else 2)
        if len(operands) != expected:
            _fail(line, f"{op.name} expects {expected} operand(s), got {len(operands)}")
        a = b = imm = 0
        if op in REGIMM:
            a = _register(operands[0], line)
            minimum = -32768 if op == Opcode.ADDI else 0
            maximum = 15 if op in (Opcode.SHL, Opcode.SHR) else 65535
            field = "timeout" if op in (Opcode.SEND, Opcode.RECV) else "immediate"
            imm = _bounded(operands[1], line, minimum, maximum, field) & 65535
        elif op in REGREG:
            a, b = (_register(value, line) for value in operands)
        elif op in REG:
            a = _register(operands[0], line)
        elif op in TARGET:
            imm = target(operands[0], line)
        elif op in REGTARGET:
            a = _register(operands[0], line)
            imm = target(operands[1], line)
        elif op == Opcode.SLEEP:
            imm = _bounded(operands[0], line, 0, 65535, "delay")
        elif op in (Opcode.WAIT, Opcode.PIN):
            a = _bounded(operands[0], line, 0, 7, "pin")
            levels = {"LOW": 0, "HIGH": 1}
            if op == Opcode.PIN:
                levels["Z"] = 2
            level = operands[1].upper()
            b = levels[level] if level in levels else _bounded(operands[1], line, 0, len(levels) - 1, "pin level")
            if op == Opcode.WAIT:
                imm = _bounded(operands[2], line, 0, 65535, "timeout")
        elif op == Opcode.BLTU:
            a, b = (_register(value, line) for value in operands[:2])
            imm = target(operands[2], line)
        try:
            words.append(encode(op, a, b, imm))
        except ValueError as error:
            _fail(line, str(error))
    return words


def _write_output(path: Path, data: bytes):
    """Replace only after a complete write, including when source/output coincide."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--format", choices=("hex", "bin"), default="hex")
    parser.add_argument("--capacity", type=int, default=256)
    args = parser.parse_args(argv)
    try:
        words = assemble(args.source.read_text(encoding="utf-8"), args.capacity)
        data = (b"".join(word.to_bytes(4, "little") for word in words) if args.format == "bin"
                else "".join(f"{word:08x}\n" for word in words).encode("ascii"))
        _write_output(args.output, data)
    except (AssemblyError, OSError, UnicodeError) as error:
        print(f"Assembly failed: {error}", file=sys.stderr)
        return 1
    print(f"Assembled {len(words)} words ({len(words) * 4} bytes; {len(words)}/{args.capacity} slots used).",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
