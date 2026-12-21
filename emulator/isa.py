"""Canonical word encoding for the provisional v0.1 instruction set."""
from dataclasses import dataclass
from enum import IntEnum


class Opcode(IntEnum):
    NOP = 0
    HALT = 1
    LDI = 2
    MOV = 3
    ADD = 4
    ADDI = 5
    SUB = 6
    AND = 7
    ANDI = 8
    OR = 9
    XOR = 10
    XORI = 11
    SHL = 12
    SHR = 13
    LD = 14
    ST = 15
    IN = 16
    OUT = 17
    DIR = 18
    JMP = 19
    JZ = 20
    JNZ = 21
    WAIT = 22
    JEV = 23
    JTO = 24
    SLEEP = 25
    ACK = 26
    PIN = 27
    BLTU = 28
    SEND = 29
    RECV = 30


NOARG = {Opcode.NOP, Opcode.HALT, Opcode.ACK}
REGIMM = {Opcode.LDI, Opcode.ADDI, Opcode.ANDI, Opcode.XORI, Opcode.SHL, Opcode.SHR,
          Opcode.SEND, Opcode.RECV}
REGREG = {Opcode.MOV, Opcode.ADD, Opcode.SUB, Opcode.AND, Opcode.OR, Opcode.XOR, Opcode.LD, Opcode.ST}
REG = {Opcode.IN, Opcode.OUT, Opcode.DIR}
TARGET = {Opcode.JMP, Opcode.JEV, Opcode.JTO}
REGTARGET = {Opcode.JZ, Opcode.JNZ}


@dataclass(frozen=True)
class Instruction:
    op: Opcode
    a: int = 0
    b: int = 0
    imm: int = 0


def encode(op, a=0, b=0, imm=0):
    """Encode canonical fields; reject reserved bits, invalid indices or ranges."""
    if isinstance(op, bool) or not isinstance(op, int):
        raise ValueError('invalid opcode')
    op = Opcode(op)
    for name, value, limit in [('a', a, 15), ('b', b, 15), ('imm', imm, 65535)]:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= limit:
            raise ValueError(f'{name} outside 0..{limit}')
    valid = False
    if op in NOARG:
        valid = a == b == imm == 0
    elif op in REGIMM:
        valid = a < 8 and b == 0 and (op not in {Opcode.SHL, Opcode.SHR} or imm <= 15)
    elif op in REGREG:
        valid = a < 8 and b < 8 and imm == 0
    elif op in REG:
        valid = a < 8 and b == imm == 0
    elif op in TARGET or op == Opcode.SLEEP:
        valid = a == b == 0
    elif op in REGTARGET:
        valid = a < 8 and b == 0
    elif op == Opcode.WAIT:
        valid = a < 8 and b <= 1
    elif op == Opcode.PIN:
        valid = a < 8 and b <= 2 and imm == 0
    elif op == Opcode.BLTU:
        valid = a < 8 and b < 8
    if not valid:
        raise ValueError(f'invalid or reserved fields for {op.name}')
    return (int(op) << 24) | (a << 20) | (b << 16) | imm


def decode(word):
    if isinstance(word, bool) or not isinstance(word, int) or not 0 <= word <= 0xffffffff:
        raise ValueError('instruction must be an unsigned 32-bit integer')
    fields = Instruction(Opcode(word >> 24), (word >> 20) & 15, (word >> 16) & 15, word & 65535)
    encode(fields.op, fields.a, fields.b, fields.imm)
    return fields
