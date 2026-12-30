"""Independent checks on saved recovery evidence and the unreleased barrier."""
import json
from pathlib import Path
import unittest

from emulator.host import Command
from emulator.recovery import COLLISION, LAST, RETRY_DELAY, original, peer, replacement, violation
from tools.check_recovery import read_capture, replay, setup

ROOT = Path(__file__).resolve().parents[1]


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((ROOT / "reports/day22_recovery.json").read_text(encoding="utf-8"))
        cls.capture = cls.report["capture"]

    @staticmethod
    def log(capture):
        return ("iverilog -o sim ../src/mpe_system.v\nRECOVERY " + json.dumps(capture)
                + "\nfault_recovery.fault_recovery_pins passed\nTESTS=1 PASS=1 FAIL=0 SKIP=0\n")

    def test_partial_fetch_and_all_three_records_match_the_cycle_replay(self):
        capture = read_capture(self.log(self.capture))
        self.assertEqual(replay(capture), self.report)
        self.assertEqual(self.report["pin_samples"], LAST + 1)
        self.assertEqual(self.report["retry_delay_from_collision_ticks"], 65536)
        self.assertEqual(self.report["relative_ticks_from_first_gpio"]["retry"], COLLISION + RETRY_DELAY)
        self.assertEqual(bytes.fromhex(capture["prefix"])[6:20], original(capture["first"]))

    def test_bad_payload_padding_crc_timing_or_missing_build_is_rejected(self):
        log = self.log(self.capture)
        gate = log.replace("../src/mpe_system.v", "-DGL_TEST gate_level_netlist.v")
        self.assertEqual(read_capture(gate, gates=True), self.capture)
        for bad in (gate, log + log, log.replace("SKIP=0", "SKIP=1"),
                    log.replace(" passed", " failed"), log.replace("RECOVERY ", "STREAM ")):
            with self.assertRaises(ValueError):
                read_capture(bad)
        for field in ("prefix", "retry", "peer", "replacement", "monitor", "received"):
            raw = bytearray.fromhex(self.capture[field])
            for index in range(len(raw)):
                with self.subTest(field=field, byte=index), self.assertRaises(ValueError):
                    raw[index] ^= 1
                    read_capture(self.log({**self.capture, field: raw.hex()}))
                raw[index] ^= 1
        for fields in ({"short_end": 0}, {"short_end": 24576}, {"host_commands": 28},
                       {"first": 0}, {"first": True}, {"pin_sha256": ""}):
            with self.assertRaises(ValueError):
                read_capture(self.log({**self.capture, **fields}))

    def test_unreleased_wait_exits_with_the_original_records(self):
        machine, host = setup()
        # PC 3 and PC 2 enter WAIT together six edges after the first PIN.
        for _ in range(65547):
            final = machine.tick(0x10)
        self.assertFalse(any(c.running for c in machine.cores))
        self.assertEqual(final.oe, 0)
        self.assertEqual(machine.mailbox_counts, (0, 0))
        for core, expected in enumerate((original(1), peer(1))):
            self.assertEqual(host.transact(Command.READ_SNAPSHOT_EXT, core).payload, expected)
        self.assertEqual(host.transact(Command.READ_MONITOR).payload, bytes(23) + b"\x03")

    def test_core_and_monitor_keep_valid_records_at_timestamp_zero(self):
        machine, host = setup()
        # Shorten the wait in the model and align the shared fault with rollover.
        first = 2**32 - 24
        machine.cycle = first - 1
        for tick in range(-1, 40):
            machine.tick(0x90 if tick >= 10 else 0x10)
        core = host.transact(Command.READ_SNAPSHOT_EXT, 0).payload
        monitor = host.transact(Command.READ_MONITOR).payload
        self.assertEqual(core, replacement(2**32 - COLLISION))
        self.assertEqual(monitor, violation(2**32 - COLLISION))
        self.assertEqual(core[8:12], bytes(4))
        self.assertEqual(monitor[8:12], bytes(4))
        self.assertEqual(host.transact(Command.READ_SNAPSHOT_EXT, 1).payload, peer(first))


if __name__ == "__main__":
    unittest.main()
