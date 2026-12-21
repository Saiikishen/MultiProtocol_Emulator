"""Independent encoding examples and rejected-input tests for the assembler."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from emulator.assembler import AssemblyError, assemble
from emulator.isa import decode


ROOT = Path(__file__).resolve().parents[1]


class AssemblerTests(unittest.TestCase):
    def test_all_instruction_encodings_against_fixed_words(self):
        source = """
            NOP
            HALT
            LDI R2, 0x1234
            MOV R3, R1
            ADD R4, R7
            ADDI R5, -1
            SUB R6, R2
            AND R1, R4
            ANDI R2, 0x00ff
            OR R7, R0
            XOR R0, R5
            XORI R6, 0xa001
            SHL R1, 15
            SHR R2, 1
            LD R3, R4
            ST R5, R6
            IN R7
            OUT R0
            DIR R1
            JMP 0
            JZ R2, 1
            JNZ R3, 2
            WAIT 4, HIGH, 0xffff
            JEV 3
            JTO 4
            SLEEP 0x1234
            ACK
            PIN 7, Z
            BLTU R5, R6, 7
            SEND R7, 0xffff
            RECV R0, 0
        """
        expected = [
            0x00000000, 0x01000000, 0x02201234, 0x03310000,
            0x04470000, 0x0550ffff, 0x06620000, 0x07140000,
            0x082000ff, 0x09700000, 0x0a050000, 0x0b60a001,
            0x0c10000f, 0x0d200001, 0x0e340000, 0x0f560000,
            0x10700000, 0x11000000, 0x12100000, 0x13000000,
            0x14200001, 0x15300002, 0x1641ffff, 0x17000003,
            0x18000004, 0x19001234, 0x1a000000, 0x1b720000,
            0x1c560007, 0x1d70ffff, 0x1e000000,
        ]
        words = assemble(source)
        self.assertEqual(words, expected)
        # All emitted words also satisfy the executable canonical ISA contract.
        for word in words:
            decode(word)

    def test_labels_comments_case_and_numbers(self):
        self.assertEqual(assemble("""
            # comments and blank lines do not occupy memory
            Start: ldi r0, 00010 ; decimal with leading zeros
            alias: again: ADDI R0, -1
            jnz r0, again
            JMP End
            End:
            halt
        """), [0x0200000a, 0x0500ffff, 0x15000001, 0x13000004, 0x01000000])
        self.assertEqual(assemble("LDI r7, +0b1010\nPIN 0, low\nWAIT 1, 1, 0\nHALT"),
                         [0x0270000a, 0x1b000000, 0x16110000, 0x01000000])
        with self.assertRaisesRegex(AssemblyError, "line 2: unknown label 'start'"):
            assemble("Start: NOP\nJMP start")

    def test_immediate_and_capacity_boundaries(self):
        self.assertEqual(assemble("ADDI R0, -32768\nADDI R1, 65535\nLDI R2, 0\nSLEEP 65535\nWAIT 7, LOW, 65535"),
                         [0x05008000, 0x0510ffff, 0x02200000, 0x1900ffff, 0x1670ffff])
        self.assertEqual(assemble("JMP 0", capacity=1), [0x13000000])
        maximum = assemble("NOP\n" * 65535 + "JMP 65535", capacity=65536)
        self.assertEqual(len(maximum), 65536)
        self.assertEqual(maximum[-1], 0x1300ffff)

    def test_invalid_programs_have_source_line(self):
        invalid = [
            "badop", "LDI R8, 1", "MOV R0, R15", "IN R00", "LDI R0",
            "NOP R0", "LDI R0 1", "LDI R0,,1", "LDI R0, 1, 2",
            "LDI R0, 65536", "LDI R0, -1", "ADDI R0, -32769",
            "ADDI R0, 65536", "SHL R1, 16", "SHR R2, -1",
            "WAIT 8, HIGH, 2", "WAIT 0, Z, 2", "WAIT 0, 2, 2",
            "WAIT 0, LOW, -1", "WAIT 0, LOW, 65536", "PIN 0, 3",
            "PIN -1, LOW", "SLEEP -1", "SLEEP 65536", "JMP missing",
            "JMP 2", "JMP -1", "JZ R0, 2", "JEV 2", "JTO 2",
            "BLTU R0, R8, 0", "BLTU R0, R1, 2", "label-with-dash: NOP",
            "SEND R8, 1", "SEND R1, -1", "SEND R0", "RECV R0, 65536",
            "RECV R8, 1", "RECV R0, 0, 1",
            "LDI R0, 1+2", "LDI R0, __import__('os')", "LDI R0, 1.0",
            "LDI R0, 0b102", "LDI R0, 0xg", "LDI R0, 1_000",
        ]
        for statement in invalid:
            with self.subTest(statement=statement):
                with self.assertRaisesRegex(AssemblyError, r"^line 2:"):
                    assemble("NOP\n" + statement)

    def test_duplicate_end_label_and_empty_images(self):
        for source, message in [
            ("same: NOP\nsame: HALT", "line 2: duplicate label"),
            ("JMP end\nend:", "line 1: branch target 1 is outside"),
            ("# nothing\n; nothing", "line 1: program is empty"),
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(AssemblyError, message):
                assemble(source)

    def test_bad_capacity_and_source_types(self):
        for capacity in (0, -1, 65537, True, False, 1.5, "256", None):
            with self.subTest(capacity=capacity), self.assertRaisesRegex(AssemblyError, "capacity"):
                assemble("HALT", capacity)
        with self.assertRaisesRegex(AssemblyError, "line 2: program exceeds capacity"):
            assemble("NOP\nHALT", 1)
        with self.assertRaisesRegex(AssemblyError, "source must be text"):
            assemble(b"HALT")

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "emulator.assembler", *map(str, args)],
                              cwd=ROOT, text=True, capture_output=True, check=False)

    def test_cli_hex_binary_and_error_preserve_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "example.asm"
            destination = directory / "image.hex"
            source.write_text("LDI R2, 0x1234\nHALT\n", encoding="utf-8")
            result = self.run_cli(source, "-o", destination, "--capacity", 2)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(destination.read_bytes(), b"02201234\n01000000\n")
            self.assertIn("2 words (8 bytes; 2/2 slots used)", result.stderr)
            result = self.run_cli(source, "-o", destination, "--format", "bin")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(destination.read_bytes(), b"\x34\x12\x20\x02\x00\x00\x00\x01")
            for invalid in ("LDI R0, 2\nBAD\n", "JMP missing", "LDI R8, 1"):
                source.write_text(invalid, encoding="utf-8")
                destination.write_bytes(b"retain existing output")
                result = self.run_cli(source, "-o", destination)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("line ", result.stderr)
                self.assertEqual(destination.read_bytes(), b"retain existing output")
            self.assertEqual(sorted(item.name for item in directory.iterdir()), ["example.asm", "image.hex"])

    def test_cli_missing_source_and_bad_capacity_create_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "missing.asm"
            destination = directory / "image.hex"
            result = self.run_cli(source, "-o", destination)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())
            source.write_text("HALT", encoding="utf-8")
            result = self.run_cli(source, "-o", destination, "--capacity", 0)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
