"""Linux GPIO character device adapter for the mode-0 SPI host.

Use a single owner. Calls are synchronous, with the same awaitable interface
as the simulation pins. Scheduling can lengthen any interval.
"""
from time import monotonic_ns


def _hold():
    # 1 us is 20 system ticks at 20 MHz. Each SPI interval needs at least 8.
    deadline = monotonic_ns() + 1_000
    while monotonic_ns() < deadline:
        pass


class LinuxGPIO:
    """Raw levels on one gpiochip. CS and optional reset are active low."""

    def __init__(self, chip: str, *, cs: int, sck: int, mosi: int, miso: int,
                 ready: int, reset: int | None = None):
        if not isinstance(chip, str) or not chip.strip():
            raise ValueError("Supply the Linux GPIO chip device path")
        offsets = [cs, sck, mosi, miso, ready]
        if reset is not None:
            offsets.append(reset)
        if any(type(n) is not int or not 0 <= n < 2**32 for n in offsets):
            raise ValueError("GPIO offsets must be unsigned 32-bit integers")
        if len(set(offsets)) != len(offsets):
            raise ValueError("Each signal needs a distinct GPIO offset")
        self._chip = chip
        self._outputs = (cs, sck, mosi)
        self._inputs = (miso, ready)
        self._reset = reset
        self._request = None

    def __enter__(self):
        if self._request is not None:
            raise RuntimeError("GPIO lines are already in use")
        try:
            from gpiod import LineSettings, request_lines
            from gpiod.line import Direction, Value
        except ImportError as exc:
            raise RuntimeError("Linux GPIO requires 'gpiod>=2.0.2,<3'") from exc

        self._levels = (Value.INACTIVE, Value.ACTIVE)
        self._idle = dict(zip(self._outputs, (Value.ACTIVE, Value.INACTIVE, Value.INACTIVE)))
        if self._reset is not None:
            self._idle[self._reset] = Value.ACTIVE
        # Request idle levels with output direction so CS and reset start high.
        config = {n: LineSettings(direction=Direction.OUTPUT, output_value=v)
                  for n, v in self._idle.items()}
        config.update({n: LineSettings(direction=Direction.INPUT) for n in self._inputs})
        self._request = request_lines(self._chip, config=config, consumer="multiprotocol-host")
        return self

    def __exit__(self, *exc):
        lines, self._request = self._request, None
        try:
            lines.set_values(self._idle)
        finally:
            lines.release()

    def _lines(self):
        if self._request is None:
            raise RuntimeError("Open LinuxGPIO with a context manager first")
        return self._request

    async def drive(self, cs, sck, mosi):
        bits = (cs, sck, mosi)
        if any(type(b) not in (int, bool) or b not in (0, 1) for b in bits):
            raise ValueError("GPIO levels must be 0 or 1")
        self._lines().set_values({n: self._levels[b] for n, b in zip(self._outputs, bits)})

    async def sample(self):
        miso, ready = self._lines().get_values(self._inputs)
        return self._levels.index(miso), self._levels.index(ready)

    async def delay(self):
        _hold()

    async def reset(self):
        if self._reset is None:
            raise RuntimeError("Hardware reset requires a dedicated reset GPIO")
        lines = self._lines()
        lines.set_values(self._idle)
        _hold()
        try:
            lines.set_value(self._reset, self._levels[0])
            _hold()
        finally:
            lines.set_value(self._reset, self._levels[1])
        _hold()
