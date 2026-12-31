"""Exercise device line setup, raw levels and cleanup without hardware."""
from enum import Enum
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from tools.linux_gpio import LinuxGPIO


class LinuxGPIOTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pins = dict(cs=9, sck=10, mosi=4, miso=8, ready=3)
        self.direction = Enum("Direction", "INPUT OUTPUT")
        self.low, self.high = Enum("Value", "INACTIVE ACTIVE")
        self.lines = Mock(spec_set=["set_value", "set_values", "get_values", "release"])
        self.open_lines = Mock(return_value=self.lines)
        api = SimpleNamespace(LineSettings=SimpleNamespace, request_lines=self.open_lines)
        line = SimpleNamespace(Direction=self.direction, Value=type(self.low))
        self.enterContext(patch.dict("sys.modules", {"gpiod": api, "gpiod.line": line}))

    async def test_initial_idle_grouped_io_and_cleanup(self):
        gpio = LinuxGPIO("/dev/gpiochip1", **self.pins, reset=0)
        low, high = self.low, self.high
        idle = {9: high, 10: low, 4: low, 0: high}
        self.open_lines.assert_not_called()
        with gpio as pins:
            self.assertIs(pins, gpio)
            self.assertEqual(self.open_lines.call_args.args, ("/dev/gpiochip1",))
            settings = self.open_lines.call_args.kwargs["config"]
            self.assertEqual({n: s.output_value for n, s in settings.items()
                              if s.direction == self.direction.OUTPUT}, idle)
            self.assertEqual({n for n, s in settings.items() if s.direction == self.direction.INPUT},
                             {8, 3})
            self.lines.set_value.assert_not_called()
            await pins.drive(0, 1, 1)
            self.lines.set_values.assert_called_once_with({9: low, 10: high, 4: high})
            self.lines.get_values.return_value = [high, low]
            self.assertEqual(await pins.sample(), (1, 0))
            self.lines.get_values.assert_called_once_with((8, 3))
            await pins.reset()
            self.assertEqual(self.lines.method_calls[-3:],
                             [call.set_values(idle), call.set_value(0, low), call.set_value(0, high)])
        self.assertEqual(self.lines.method_calls[-2:], [call.set_values(idle), call.release()])
        with self.assertRaisesRegex(RuntimeError, "context manager"):
            await pins.sample()

    async def test_invalid_assignments_and_levels(self):
        for bad in (dict(reset=10), dict(cs=3), dict(ready=True), dict(mosi=-1), dict(miso=2**32)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                LinuxGPIO("/dev/gpiochip0", **(self.pins | bad))
        self.open_lines.assert_not_called()
        with LinuxGPIO("/dev/gpiochip0", **self.pins) as pins:
            with self.assertRaisesRegex(RuntimeError, "reset GPIO"):
                await pins.reset()
            with self.assertRaises(ValueError):
                await pins.drive(0, -1, 1)
            self.lines.set_values.assert_not_called()
        self.lines.set_values.assert_called_once_with({9: self.high, 10: self.low, 4: self.low})

    async def test_delay_waits_for_one_microsecond(self):
        with patch("tools.linux_gpio.monotonic_ns", side_effect=[13, 14, 1012, 1013]) as timer:
            await LinuxGPIO("/dev/gpiochip0", **self.pins).delay()
            self.assertEqual(timer.call_count, 4)

    async def test_reset_interruption_and_cleanup_failure(self):
        with self.assertRaisesRegex(OSError, "cleanup"):
            with LinuxGPIO("/dev/gpiochip0", **self.pins, reset=11) as gpio:
                with patch("tools.linux_gpio._hold", side_effect=[None, InterruptedError]):
                    with self.assertRaises(InterruptedError):
                        await gpio.reset()
                self.lines.set_value.assert_called_with(11, self.high)
                self.lines.set_values.side_effect = OSError("cleanup")
        self.lines.release.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
