"""Exercise the SPI driver's recovery policy against the byte-accurate endpoint."""
import unittest

from emulator.assembler import assemble
from emulator.host import (Command, FrameError, HostEndpoint, HostError, Response, Status,
                           decode_request, decode_response, encode_response)
from emulator.model import Machine
from tools.spi_host import INFO, Program, SpiHost


def reply(response):
    return (b"\0" + encode_response(response)).ljust(40, b"\0")


class Link:
    """Substitute complete CS windows, leaving the host's request/fetch logic intact."""

    def __init__(self, **geometry):
        self.device = HostEndpoint(Machine(**geometry))
        self.host = SpiHost(self, ready_polls=3)
        self.host._window = self.window
        self.requests = []
        self.fetches = []
        self.hide_ready = False
        self.interrupt = None
        self.filter = lambda request, wire: wire

    async def drive(self, cs, sck, mosi):
        if (cs, sck, mosi) != (1, 0, 0):
            raise AssertionError("Expected idle between windows")

    async def reset(self):
        self.device.reset()

    async def delay(self):
        pass

    async def sample(self):
        return 0, int(self.device.ready and not self.hide_ready)

    async def window(self, tx):
        if tx[0]:
            self.requests.append(decode_request(tx))
            return self.device.exchange(tx)
        self.fetches.append(tx)
        if self.interrupt is not None:
            self.device.exchange(tx[:self.interrupt])
            self.interrupt = None
            raise OSError("GPIO read interrupted")
        return self.filter(self.requests[-1], self.device.exchange(tx))


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_late_ready_then_interrupted_fetch_never_repeats_write(self):
        bus = Link()
        bus.hide_ready = True
        with self.assertRaises(TimeoutError):
            await bus.host.request(Command.BEGIN_PROGRAM, 0, payload=(1).to_bytes(4, "little"))
        self.assertEqual(bus.fetches, [])
        with self.assertRaises(RuntimeError):
            await bus.host.request(Command.INFO)
        bus.hide_ready = False
        bus.interrupt = 39
        with self.assertRaises(OSError):
            await bus.host.fetch_pending()
        self.assertTrue(bus.device.ready)
        self.assertEqual(await bus.host.fetch_pending(), b"")
        self.assertEqual(bus.fetches, [bytes(40), bytes(40)])
        self.assertFalse(bus.device.ready)
        self.assertEqual(await bus.host.request(Command.INFO), INFO)
        self.assertEqual([(r.seq, r.command) for r in bus.requests],
                         [(0, Command.BEGIN_PROGRAM), (1, Command.INFO)])

    async def test_lost_reply_after_complete_fetch_requires_explicit_reset(self):
        bus = Link()
        bus.interrupt = 40
        with self.assertRaises(OSError):
            await bus.host.request(Command.STOP, 1)
        with self.assertRaises(TimeoutError):
            await bus.host.fetch_pending()
        with self.assertRaises(RuntimeError):
            await bus.host.request(Command.INFO)
        self.assertEqual(len(bus.requests), 1)
        self.assertEqual(len(bus.fetches), 1)
        await bus.host.reset()
        self.assertEqual(await bus.host.request(Command.INFO), INFO)

    async def test_untrusted_replies_block_further_requests(self):
        good = reply(Response(0, Status.OK, INFO))
        cases = {
            "marker": (b"\1" + good[1:], RuntimeError),
            "padding": (good[:-1] + b"\1", RuntimeError),
            "crc": (good[:22] + bytes([good[22] ^ 1]) + good[23:], FrameError),
            "sequence": (reply(Response(1, Status.OK, INFO)), RuntimeError),
            "short_info": (reply(Response(0, Status.OK, INFO[:-1])), RuntimeError),
            "error_payload": (reply(Response(0, Status.BAD_CORE, b"x")), RuntimeError),
            "downstream_fault": (reply(Response(0, Status.INTERNAL_ERROR)), HostError),
        }
        for name, (wire, error) in cases.items():
            with self.subTest(name=name):
                bus = Link()
                bus.filter = lambda req, raw: wire
                with self.assertRaises(error):
                    await bus.host.request(Command.INFO)
                with self.assertRaises(RuntimeError):
                    await bus.host.request(Command.INFO)
                self.assertEqual(len(bus.requests), 1)

    async def test_valid_rejection_releases_link_and_sequence_wraps(self):
        bus = Link()
        bus.host.sequence = 255
        with self.assertRaises(HostError) as exc:
            await bus.host.request(Command.START, 0)
        self.assertEqual(exc.exception.status, Status.NO_PROGRAM)
        self.assertEqual(await bus.host.request(Command.INFO), INFO)
        self.assertEqual([r.seq for r in bus.requests], [255, 0])


class ReloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_preflight_failure_leaves_both_cores_untouched(self):
        bus = Link(data_words=128)
        program = Program(assemble("HALT"), owner=1)
        with self.assertRaises(ValueError):
            await bus.host.reload({0: program, 1: program})
        with self.assertRaises(ValueError):
            await bus.host.read_data(0, 240, 17)
        self.assertEqual(bus.requests, [])
        with self.assertRaisesRegex(RuntimeError, "geometry"):
            await bus.host.reload({0: program})
        self.assertEqual([r.command for r in bus.requests], [Command.INFO])

    async def test_second_core_verification_failure_starts_neither_core(self):
        program = Program(assemble("NOP\n" * 8 + "HALT"), data=[0x1234])
        for command, failure in ((Command.PROGRAM_STATUS, "CRC"), (Command.READ_DATA, "data verification")):
            def corrupt(request, wire):
                if request.core != 1 or request.command != command:
                    return wire
                raw = decode_response(wire[1:8 + wire[5]])
                payload = raw.payload[:-1] + bytes([raw.payload[-1] ^ 1])
                return reply(Response(raw.seq, raw.status, payload))

            with self.subTest(command=command):
                bus = Link()
                bus.filter = corrupt
                bus.device.machine.mailboxes[0].append(42)
                with self.assertRaisesRegex(RuntimeError, failure):
                    await bus.host.reload({0: program, 1: program})
                self.assertEqual(bus.host.last_diagnostics["mailboxes"], [1, 0])
                self.assertFalse(any(r.command in (Command.START, Command.START_BOTH) for r in bus.requests))
                self.assertFalse(any(c.running for c in bus.device.machine.cores))
                self.assertTrue(bus.device.machine.cores[0].program_valid)
                self.assertEqual(bus.device.machine.cores[1].program_valid, command == Command.READ_DATA)


if __name__ == "__main__":
    unittest.main()
