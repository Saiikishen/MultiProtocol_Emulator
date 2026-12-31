"""Exercise CLI configuration and run control with the byte-transaction oracle."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from emulator.host import Command, HostEndpoint, decode_request
from emulator.model import Machine
from tools.mpe_host import ROOT, main, read_config
from tools.spi_host import SpiHost

EXAMPLE = str(ROOT / "firmware/host/bit_count.json")
PINS = "--chip /dev/gpiochip0 --pins 11 12 13 14 15".split()


def cli(*args):
    output, errors = StringIO(), StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        code = main(args)
    return code, output.getvalue(), errors.getvalue()


class ConfigurationTests(unittest.TestCase):
    def test_check_and_invalid_load_never_request_gpio(self):
        with patch("tools.mpe_host.LinuxGPIO") as gpio:
            code, out, _ = cli("check", EXAMPLE)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["1"]["crc16"], "140d")
            for read in (["0", "0", "1"], ["1", "255", "2"]):
                self.assertEqual(cli("load", EXAMPLE, *PINS, "--reset", "16", "--read", *read)[0], 1)
            gpio.assert_not_called()

    def test_import_hex_and_reject_ambiguous_or_invalid_input(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            image = path.with_name("program.hex")
            image.write_text("01000000\n")
            path.with_name("data.hex").write_text("0080\nffff\n")
            path.write_text('{"0":{"program":"program.hex","data":"data.hex"}}')
            self.assertEqual(read_config(path)[0].data, (128, 65535))
            for invalid in ("ffffffff", "0100000", "01000000\n" * 257, ""):
                image.write_text(invalid)
                with self.assertRaises(ValueError):
                    read_config(path)
            image.write_text("01000000\n")
            for extra in ('"owner":1,"owner":2', '"entry":1', '"open_drain":1',
                          '"owenr":1', '"data":[65536]', '"data":[false]'):
                path.write_text('{"0":{"program":"program.hex",' + extra + '}}')
                with self.assertRaises(ValueError):
                    read_config(path)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = HostEndpoint(Machine())
        self.resets = 0
        self.commands = []

    async def drive(self, cs, sck, mosi):
        self.assertEqual((cs, sck, mosi), (1, 0, 0))

    async def delay(self):
        pass

    async def reset(self):
        self.endpoint.reset()
        self.resets += 1

    async def sample(self):
        return 0, int(self.endpoint.ready)

    async def exchange(self, wire):
        if wire[0]:
            self.commands.append(decode_request(wire).command)
        reply = self.endpoint.exchange(wire)
        if wire[0] and self.commands[-1] == Command.START:
            for _ in range(1000):
                self.endpoint.machine.tick(0)
        return reply

    def test_load_read_inspect_and_stop(self):
        with patch("tools.mpe_host.LinuxGPIO", return_value=nullcontext(self)), \
                patch.object(SpiHost, "_window", self.exchange):
            code, out, err = cli("load", EXAMPLE, *PINS, "--reset", "16", "--read", "1", "255", "1")
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(json.loads(out)["read"]["words"], [17])
            self.assertEqual(self.commands.count(Command.START), 1)
            self.commands.clear()
            self.assertEqual(cli("inspect", *PINS)[0], 0)
            self.assertLessEqual(set(self.commands), {Command.INFO, Command.STATUS, Command.READ_SNAPSHOT_EXT,
                                                      Command.MAILBOX_STATUS, Command.READ_MONITOR})
            self.assertEqual(cli("stop", *PINS)[0], 0)
            self.assertEqual(self.commands.count(Command.STOP), 2)
            self.assertEqual(self.resets, 1)


if __name__ == "__main__":
    unittest.main()
