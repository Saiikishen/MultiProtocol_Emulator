"""Single-owner mode-0 SPI host for the two-core wrapper. See docs/host-driver.md."""
from dataclasses import dataclass
from struct import pack, unpack

from emulator.host import (Command, FETCH_BYTES, GLOBAL_CORE, HostError, Request, Status,
                           crc16, decode_response, encode_request)
from emulator.isa import decode

INFO = bytes.fromhex("01 02 20 04 02 02 08 10 00 01 00 00 00 01 00 00")
REPLY_BYTES = {
    Command.INFO: 16, Command.STATUS: 24, Command.PROGRAM_STATUS: 10,
    Command.READ_SNAPSHOT: 12, Command.READ_SNAPSHOT_EXT: 14,
    Command.MAILBOX_STATUS: 2, Command.READ_MONITOR: 24,
}


def check_range(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")


@dataclass(frozen=True)
class Program:
    """Word zero is the start of each bank. Initialize all unspecified data to zero."""
    words: tuple[int, ...]
    data: tuple[int, ...] = ()
    owner: int = 0
    open_drain: int = 0
    entry: int = 0

    def __post_init__(self):
        for key, width in (("words", 32), ("data", 16)):
            values = tuple(getattr(self, key))
            check_range(len(values), int(key == "words"), 256, f"{key} length")
            for value in values:
                check_range(value, 0, (1 << width) - 1, key)
            object.__setattr__(self, key, values)
        for word in self.words:
            decode(word)
        check_range(self.entry, 0, len(self.words) - 1, "entry")
        check_range(self.owner, 0, 255, "owner")
        check_range(self.open_drain, 0, 255, "open_drain")
        if self.open_drain & ~self.owner:
            raise ValueError("Open-drain lanes must be owned by this core")


def validate_programs(programs):
    if not programs:
        raise ValueError("Supply one or two programs")
    occupied = 0
    for core, program in programs.items():
        check_range(core, 0, 1, "core")
        if not isinstance(program, Program):
            raise ValueError("Expected a Program per core")
        if program.owner & occupied:
            raise ValueError("The cores cannot own the same GPIO")
        occupied |= program.owner


class SpiHost:
    """Use one host and one caller per device, including throughout reload."""

    def __init__(self, gpio, *, ready_polls=512):
        check_range(ready_polls, 1, 1_000_000, "ready_polls")
        self.gpio = gpio
        self.ready_polls = ready_polls
        self.sequence = 0
        self.last_diagnostics = None
        self._pending = None
        self._blocked = False

    async def _idle(self):
        await self.gpio.drive(1, 0, 0)
        await self.gpio.delay()

    async def reset(self):
        """Explicit destructive reset. Never pulse reset as a side effect of a timeout."""
        self._blocked = True
        self._pending = None
        await self._idle()
        await self.gpio.reset()
        await self._idle()
        if await self.gpio.sample() != (0, 0):
            raise RuntimeError("MISO or READY asserted after reset")
        self.sequence = 0
        self._blocked = False

    async def _window(self, tx):
        """Keep CS low for all bytes. Change MOSI with SCK low, sample while high."""
        io = self.gpio
        result = bytearray()
        try:
            for byte in tx:
                value = 0
                for shift in range(7, -1, -1):
                    bit = (byte >> shift) & 1
                    await io.drive(0, 0, bit)
                    await io.delay()
                    await io.drive(0, 1, bit)
                    await io.delay()
                    miso, _ = await io.sample()
                    value = (value << 1) | miso
                result.append(value)
        finally:
            # Also meet the low-clock hold time if sampling an input failed.
            try:
                await io.drive(0, 0, 0)
                await io.delay()
            finally:
                await self._idle()
        return bytes(result)

    async def request(self, command, core=GLOBAL_CORE, *, address=0, count=0, payload=b""):
        """Submit exactly once. A transport error blocks further commands until resolved."""
        if self._blocked:
            raise RuntimeError("Outstanding or uncertain command. Fetch the pending reply or reset")
        packet = Request(self.sequence, Command(command), core, address, count, payload)
        wire = encode_request(packet)
        self._blocked = True
        await self._idle()
        if await self.gpio.sample() != (0, 0):
            raise RuntimeError("MISO or READY already high. Resolve the prior session or reset")
        if any(await self._window(wire)):
            raise RuntimeError("Unexpected MISO during request")
        self.sequence = (self.sequence + 1) & 255
        self._pending = packet
        return await self.fetch_pending()

    async def fetch_pending(self):
        """After late READY or a short fetch, retry just the retained response."""
        packet = self._pending
        if packet is None:
            raise RuntimeError("No known pending reply")
        self._pending = None
        for _ in range(self.ready_polls):
            miso, ready = await self.gpio.sample()
            if miso:
                raise RuntimeError("MISO high while deselected")
            if ready:
                break
            await self.gpio.delay()
        else:
            self._pending = packet
            raise TimeoutError(f"No READY for {packet.command.name}. Never resend the command blindly")
        try:
            rx = await self._window(bytes(FETCH_BYTES))
        except OSError:
            # A GPIO error may have interrupted the read. Another fetch is
            # safe only if READY still indicates a retained reply.
            self._pending = packet
            raise
        if await self.gpio.sample() != (0, 0):
            raise RuntimeError("MISO or READY still high after the response window")
        end = 8 + rx[5]
        if rx[0] or end > FETCH_BYTES or any(rx[end:]):
            raise RuntimeError("Invalid SPI marker, length or padding")
        response = decode_response(rx[1:end])
        if response.seq != packet.seq:
            raise RuntimeError("Incorrect response sequence")
        size = 2 * packet.count if packet.command == Command.READ_DATA else REPLY_BYTES.get(packet.command, 0)
        if len(response.payload) != (size if response.status == Status.OK else 0):
            raise RuntimeError("Unexpected response payload length")
        self._blocked = response.status == Status.INTERNAL_ERROR
        if response.status != Status.OK:
            raise HostError(response)
        return response.payload

    async def read_data(self, core, address, count):
        check_range(core, 0, 1, "core")
        check_range(address, 0, 255, "data address")
        check_range(count, 1, 256 - address, "data count")
        result = []
        for start in range(address, address + count, 16):
            size = min(16, address + count - start)
            raw = await self.request(Command.READ_DATA, core, address=start, count=size)
            result.extend(unpack(f"<{size}H", raw))
        return result

    async def check_device(self):
        if await self.request(Command.INFO) != INFO:
            raise RuntimeError("Incompatible version or memory geometry")

    async def diagnose(self):
        """Return raw, individually frozen readings without acknowledging any record."""
        return {
            "status": [(await self.request(Command.STATUS, core)).hex() for core in (0, 1)],
            "snapshots": [(await self.request(Command.READ_SNAPSHOT_EXT, core)).hex() for core in (0, 1)],
            "mailboxes": list(await self.request(Command.MAILBOX_STATUS)),
            "monitor": (await self.request(Command.READ_MONITOR)).hex(),
        }

    async def _load(self, core, program):
        size = len(program.words)
        image = pack(f"<{size}I", *program.words)
        checksum = crc16(image)
        await self.request(Command.BEGIN_PROGRAM, core, payload=pack("<I", size))
        for start in range(0, size, 8):
            chunk = image[start * 4:(start + 8) * 4]
            await self.request(Command.WRITE_PROGRAM, core, address=start, count=len(chunk) // 4,
                               payload=chunk)
        progress = await self.request(Command.PROGRAM_STATUS, core)
        if progress != pack("<IIH", size, size, checksum):
            raise RuntimeError(f"Core {core} upload length, cursor or CRC mismatch")
        await self.request(Command.COMMIT_PROGRAM, core, payload=pack("<H", checksum))

        data = list(program.data) + [0] * (256 - len(program.data))
        for start in range(0, 256, 16):
            await self.request(Command.WRITE_DATA, core, address=start, count=16,
                               payload=pack("<16H", *data[start:start + 16]))
        if await self.read_data(core, 0, 256) != data:
            raise RuntimeError(f"Core {core} data verification failed")
        masks = bytes([program.owner, program.open_drain])
        await self.request(Command.CONFIG_PINS, core, payload=masks)
        status = await self.request(Command.STATUS, core)
        if (status[:2] != b"\0\1" or status[8:12] != pack("<I", size)
                or status[16:18] != masks or any(status[19:])):
            raise RuntimeError(f"Core {core} is not ready to start")

    async def reload(self, programs):
        """Replace a whole session. A single-core load also stops and unassigns its peer."""
        programs = dict(programs)
        validate_programs(programs)
        await self.check_device()
        await self.request(Command.ARM_MONITOR, payload=b"\0")
        for core in (0, 1):
            await self.request(Command.STOP, core)

        previous = await self.diagnose()
        self.last_diagnostics = previous
        for raw in previous["status"]:
            status = bytes.fromhex(raw)
            if status[0] or status[19]:
                raise RuntimeError("STOP did not release both cores")
        if bytes.fromhex(previous["monitor"])[23] & 2:
            raise RuntimeError("Monitor did not disarm")
        await self.request(Command.ACK_MONITOR)
        await self.request(Command.CLEAR_MAILBOXES)
        for core in (0, 1):
            await self.request(Command.ACK_SNAPSHOT, core)
            await self.request(Command.CONFIG_PINS, core, payload=bytes(2))

        for core, program in programs.items():
            await self._load(core, program)
        if len(programs) == 2:
            entries = pack("<HH", programs[0].entry, programs[1].entry)
            await self.request(Command.START_BOTH, payload=entries)
        else:
            core, program = next(iter(programs.items()))
            await self.request(Command.START, core, address=program.entry)
        return previous
