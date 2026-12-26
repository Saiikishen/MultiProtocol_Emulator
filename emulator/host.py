"""Byte-level host contract; this is not an SPI edge, CDC or RTL model.

Each exchange represents one complete CS window. Commands execute between
machine ticks. Upload storage represents the invalid program bank being
replaced, not an additional image bank promised by the hardware architecture.
"""
from dataclasses import dataclass, field
from enum import IntEnum
import struct

from .model import PHASE_CODES
from .timing_monitor import RuleConfig


VERSION = 1
MAX_PAYLOAD = 32
FETCH_BYTES = 40
GLOBAL_CORE = 0xff


class Command(IntEnum):
    INFO = 0x00
    STATUS = 0x01
    BEGIN_PROGRAM = 0x10
    WRITE_PROGRAM = 0x11
    COMMIT_PROGRAM = 0x12
    PROGRAM_STATUS = 0x13
    WRITE_DATA = 0x20
    READ_DATA = 0x21
    CONFIG_PINS = 0x30
    START = 0x31
    STOP = 0x32
    START_BOTH = 0x33
    READ_SNAPSHOT = 0x40
    ACK_SNAPSHOT = 0x41
    READ_SNAPSHOT_EXT = 0x42
    MAILBOX_STATUS = 0x50
    CLEAR_MAILBOXES = 0x51
    CONFIG_MONITOR = 0x60
    ARM_MONITOR = 0x61
    READ_MONITOR = 0x62
    ACK_MONITOR = 0x63


class Status(IntEnum):
    OK = 0
    BAD_FRAME = 1
    BAD_CRC = 2
    BAD_COMMAND = 3
    BAD_CORE = 4
    BAD_FIELDS = 5
    CORE_RUNNING = 6
    ADDRESS_RANGE = 7
    BAD_COUNT = 8
    NO_UPLOAD = 9
    UPLOAD_ORDER = 10
    UPLOAD_INCOMPLETE = 11
    IMAGE_CRC = 12
    NO_PROGRAM = 13
    PIN_CONFLICT = 14
    UNINITIALIZED_DATA = 15
    INTERNAL_ERROR = 16  # RTL adapter/control failure; requires reset/reload.


WAIT_CODES = {None: 0, 'EVENT': 1, 'TIMEOUT': 2}
CAUSE_CODES = {'WAIT_TIMEOUT': 1, 'PC_RANGE': 2, 'ILLEGAL_ENCODING': 3,
               'DATA_RANGE': 4, 'OPEN_DRAIN_HIGH': 5, 'PIN_OWNERSHIP': 6,
               'MEMORY_RESPONSE': 7, 'MAILBOX_FULL': 8, 'MAILBOX_EMPTY': 9}


@dataclass(frozen=True)
class Request:
    seq: int
    command: int
    core: int = GLOBAL_CORE
    address: int = 0
    count: int = 0
    payload: bytes = b''


@dataclass(frozen=True)
class Response:
    seq: int
    status: Status
    payload: bytes = b''


class FrameError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class HostError(RuntimeError):
    """The endpoint returned a non-OK response to a host-client command."""

    def __init__(self, response):
        self.response = response
        self.status = response.status
        super().__init__(f'{response.status.name} (sequence {response.seq})')


class _CommandError(Exception):
    def __init__(self, status):
        self.status = status


def _uint(value, bits, name):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 1 << bits:
        raise ValueError(f'{name} must be an unsigned {bits}-bit integer')
    return value


def _bytes(value):
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError('wire data must be bytes-like')
    return bytes(value)


def encode_monitor_config(config: RuleConfig) -> bytes:
    """Encode the twelve-byte CONFIG_MONITOR payload. Disabled limits are zero."""
    if not isinstance(config, RuleConfig):
        raise TypeError('expected RuleConfig')
    pins = config.pin_a | (config.pin_b << 3) | (config.start_level << 6) | (config.response_level << 7)
    enabled = ((config.width is not None) | ((config.window is not None) << 1)
               | ((config.deadline is not None) << 2))
    if not enabled:
        raise ValueError('enable at least one monitor rule')
    return struct.pack('<BB5H', pins, enabled | (config.i2c << 3),
                       *(config.width or (0, 0)), *(config.window or (0, 0)), config.deadline or 0)


def decode_monitor_config(payload: bytes) -> RuleConfig:
    """Validate all bound pairs before discarding disabled settings."""
    payload = _bytes(payload)
    if len(payload) != 12:
        raise ValueError('CONFIG_MONITOR requires twelve bytes')
    pins, flags, wmin, wmax, tmin, tmax, deadline = struct.unpack('<BB5H', payload)
    if flags & 0xf0 or not flags & 7:
        raise ValueError('invalid monitor enable or reserved bits')
    if wmin > wmax or tmin > tmax:
        raise ValueError('monitor minimum exceeds maximum')
    return RuleConfig(pin_a=pins & 7, pin_b=(pins >> 3) & 7, start_level=(pins >> 6) & 1,
                      response_level=pins >> 7, i2c=bool(flags & 8),
                      width=(wmin, wmax) if flags & 1 else None,
                      window=(tmin, tmax) if flags & 2 else None,
                      deadline=deadline if flags & 4 else None)


def _monitor_payload(machine):
    """Freeze the saved sample and the two live flags in a single response."""
    flags = (machine.monitor_config is not None) | (machine.monitor_armed << 1)
    saved = machine.monitor_record.snapshot
    if saved is None:
        return bytes(23) + bytes([flags])
    return struct.pack('<4B4I4B', 1, saved.rule, saved.hits, saved.pins,
                       saved.interval, saved.timestamp, saved.pc & 0x1ffff, saved.pc >> 17,
                       saved.phase, saved.running, saved.mailbox_counts, flags)


def _crc16(data, initial):
    value = initial
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0xa001 if value & 1 else 0)
    return value


def crc16(data):
    """Reflected CRC-16, polynomial A001, initial FFFF, no final XOR."""
    return _crc16(_bytes(data), 0xffff)


def _with_crc(body):
    return body + crc16(body).to_bytes(2, 'little')


def encode_request(request):
    payload = _bytes(request.payload)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('payload exceeds 32 bytes')
    for name in ('seq', 'command', 'core', 'count'):
        _uint(getattr(request, name), 8, name)
    _uint(request.address, 16, 'address')
    header = bytes([0xa5, VERSION, request.seq, request.command, request.core])
    header += request.address.to_bytes(2, 'little')
    return _with_crc(header + bytes([request.count, len(payload)]) + payload)


def decode_request(frame):
    frame = _bytes(frame)
    if len(frame) < 11 or frame[:2] != bytes([0xa5, VERSION]):
        raise FrameError(Status.BAD_FRAME, 'invalid request header')
    length = frame[8]
    if length > MAX_PAYLOAD or len(frame) != 11 + length:
        raise FrameError(Status.BAD_FRAME, 'invalid request length')
    if crc16(frame[:-2]) != int.from_bytes(frame[-2:], 'little'):
        raise FrameError(Status.BAD_CRC, 'request CRC mismatch')
    return Request(frame[2], frame[3], frame[4], int.from_bytes(frame[5:7], 'little'),
                   frame[7], frame[9:-2])


def encode_response(response):
    payload = _bytes(response.payload)
    _uint(response.seq, 8, 'seq')
    _uint(response.status, 8, 'status')
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('payload exceeds 32 bytes')
    return _with_crc(bytes([0x5a, VERSION, response.seq, response.status, len(payload)]) + payload)


def decode_response(frame):
    frame = _bytes(frame)
    if len(frame) < 7 or frame[:2] != bytes([0x5a, VERSION]):
        raise FrameError(Status.BAD_FRAME, 'invalid response header')
    if frame[4] > MAX_PAYLOAD or len(frame) != 7 + frame[4]:
        raise FrameError(Status.BAD_FRAME, 'invalid response length')
    if crc16(frame[:-2]) != int.from_bytes(frame[-2:], 'little'):
        raise FrameError(Status.BAD_CRC, 'response CRC mismatch')
    try:
        status = Status(frame[3])
    except ValueError as exc:
        raise FrameError(Status.BAD_FRAME, 'unknown response status') from exc
    return Response(frame[2], status, frame[5:-2])


@dataclass
class _Upload:
    expected: int
    words: list = field(default_factory=list)
    crc: int = 0xffff


def _require(condition, status=Status.BAD_FIELDS):
    if not condition:
        raise _CommandError(status)


def _shape(request, payload_length=0, *, address=False, count=False):
    _require(len(request.payload) == payload_length)
    _require(address or request.address == 0)
    _require(count or request.count == 0)


class HostEndpoint:
    """Single-command mailbox over CS-framed request and response exchanges."""

    def __init__(self, machine):
        self.machine = machine
        self._pending = None
        self._uploads = [None, None]

    @property
    def ready(self):
        return self._pending is not None

    def reset(self):
        self.machine.reset()
        self._pending = None
        self._uploads = [None, None]

    def exchange(self, mosi):
        """Return one MISO byte per MOSI byte, then deassert conceptual CS.

        A response fetch starts with MOSI=00 and is exactly 40 bytes long.
        Short/long fetches leave the captured response available for replay.
        """
        mosi = _bytes(mosi)
        if not mosi:
            if not self.ready:
                self._pending = Response(0xff, Status.BAD_FRAME)
            return b''
        if self.ready:
            if mosi[0] != 0:
                return bytes(len(mosi))
            wire = b'\x00' + encode_response(self._pending).ljust(39, b'\x00')
            result = wire[:len(mosi)].ljust(len(mosi), b'\x00')
            if len(mosi) == FETCH_BYTES:
                self._pending = None
            return result
        if mosi[0] == 0:
            return bytes(len(mosi))
        sequence = mosi[2] if len(mosi) > 2 else 0xff
        try:
            request = decode_request(mosi)
            payload = self._dispatch(request)
            self._pending = Response(sequence, Status.OK, payload)
        except (FrameError, _CommandError) as exc:
            self._pending = Response(sequence, exc.status)
        return bytes(len(mosi))

    def _dispatch(self, request):
        try:
            command = Command(request.command)
        except ValueError as exc:
            raise _CommandError(Status.BAD_COMMAND) from exc
        machine = self.machine
        if command in (Command.INFO, Command.START_BOTH, Command.MAILBOX_STATUS,
                       Command.CLEAR_MAILBOXES, Command.CONFIG_MONITOR, Command.ARM_MONITOR,
                       Command.READ_MONITOR, Command.ACK_MONITOR):
            _require(request.core == GLOBAL_CORE, Status.BAD_CORE)
        else:
            _require(request.core in (0, 1), Status.BAD_CORE)
        if command == Command.INFO:
            _shape(request)
            return bytes([VERSION, 2, MAX_PAYLOAD, 4, 2, 2, 8, 16]) + \
                machine.program_words.to_bytes(4, 'little') + machine.data_words.to_bytes(4, 'little')
        if command == Command.CONFIG_MONITOR:
            _shape(request, 12)
            _require(not machine.monitor_armed)
            try:
                machine.monitor_config = decode_monitor_config(request.payload)
            except ValueError as exc:
                raise _CommandError(Status.BAD_FIELDS) from exc
            return b''
        if command == Command.ARM_MONITOR:
            _shape(request, 1)
            _require(request.payload[0] in (0, 1))
            _require(not request.payload[0] or machine.monitor_config is not None)
            machine.arm_monitor(bool(request.payload[0]))
            return b''
        if command == Command.READ_MONITOR:
            _shape(request)
            return _monitor_payload(machine)
        if command == Command.ACK_MONITOR:
            _shape(request)
            machine.monitor_record.reset()
            return b''
        if command == Command.MAILBOX_STATUS:
            _shape(request)
            # Capture both counts now, including for a delayed or retried fetch.
            return bytes(machine.mailbox_counts)
        if command == Command.CLEAR_MAILBOXES:
            _shape(request)
            _require(not any(core.running for core in machine.cores), Status.CORE_RUNNING)
            machine.clear_mailboxes()
            return b''
        if command == Command.START_BOTH:
            _shape(request, 4)
            entries = [int.from_bytes(request.payload[i:i + 2], 'little') for i in (0, 2)]
            for index, entry in enumerate(entries):
                self._validate_start(index, entry)
            for index, entry in enumerate(entries):
                machine.start(index, entry)
            return b''
        index = request.core
        core = machine.cores[index]
        upload = self._uploads[index]
        if command == Command.STATUS:
            _shape(request)
            return bytes([core.running, core.program_valid, PHASE_CODES[core.phase],
                          WAIT_CODES[core.wait_result]]) + \
                core.pc.to_bytes(4, 'little') + len(core.program).to_bytes(4, 'little') + \
                (machine.cycle & 0xffffffff).to_bytes(4, 'little') + \
                bytes([core.owner_mask, core.open_drain_mask, core.out, core.oe,
                       upload is not None, core.snapshot is not None, 0, 0])
        if command == Command.PROGRAM_STATUS:
            _shape(request)
            if upload is None:
                return bytes(8) + b'\xff\xff'
            return upload.expected.to_bytes(4, 'little') + len(upload.words).to_bytes(4, 'little') + \
                upload.crc.to_bytes(2, 'little')
        if command in (Command.READ_SNAPSHOT, Command.READ_SNAPSHOT_EXT):
            _shape(request)
            snapshot = core.snapshot
            extended = command == Command.READ_SNAPSHOT_EXT
            if snapshot is None:
                return bytes(14 if extended else 12)
            record = (bytes([1, CAUSE_CODES[snapshot.cause], snapshot.source, snapshot.pins])
                      + snapshot.pc.to_bytes(4, 'little') + snapshot.timestamp.to_bytes(4, 'little'))
            return record + bytes(snapshot.mailbox_counts) if extended else record
        if command == Command.ACK_SNAPSHOT:
            _shape(request)
            machine.acknowledge(index)
            return b''
        if command == Command.STOP:
            _shape(request)
            machine.stop(index)
            return b''
        _require(not core.running, Status.CORE_RUNNING)
        if command == Command.BEGIN_PROGRAM:
            _shape(request, 4)
            expected = int.from_bytes(request.payload, 'little')
            _require(1 <= expected <= machine.program_words, Status.BAD_COUNT)
            machine.stop(index)
            core.program_valid = False
            core.program = ()
            self._uploads[index] = _Upload(expected)
        elif command == Command.WRITE_PROGRAM:
            _require(1 <= request.count <= 8, Status.BAD_COUNT)
            _shape(request, 4 * request.count, address=True, count=True)
            _require(upload is not None, Status.NO_UPLOAD)
            _require(request.address == len(upload.words), Status.UPLOAD_ORDER)
            _require(request.address + request.count <= upload.expected, Status.ADDRESS_RANGE)
            words = [int.from_bytes(request.payload[i:i + 4], 'little')
                     for i in range(0, len(request.payload), 4)]
            upload.words.extend(words)
            upload.crc = _crc16(request.payload, upload.crc)
        elif command == Command.COMMIT_PROGRAM:
            _shape(request, 2)
            _require(upload is not None, Status.NO_UPLOAD)
            _require(len(upload.words) == upload.expected, Status.UPLOAD_INCOMPLETE)
            _require(int.from_bytes(request.payload, 'little') == upload.crc, Status.IMAGE_CRC)
            machine.load(index, upload.words)
            self._uploads[index] = None
        elif command in (Command.WRITE_DATA, Command.READ_DATA):
            _require(1 <= request.count <= 16, Status.BAD_COUNT)
            length = 2 * request.count if command == Command.WRITE_DATA else 0
            _shape(request, length, address=True, count=True)
            _require(request.address + request.count <= machine.data_words, Status.ADDRESS_RANGE)
            if command == Command.READ_DATA:
                values = core.data[request.address:request.address + request.count]
                _require(all(value is not None for value in values), Status.UNINITIALIZED_DATA)
                return b''.join(value.to_bytes(2, 'little') for value in values)
            values = [int.from_bytes(request.payload[i:i + 2], 'little')
                      for i in range(0, len(request.payload), 2)]
            core.data[request.address:request.address + request.count] = values
        elif command == Command.CONFIG_PINS:
            _shape(request, 2)
            owner, open_drain = request.payload
            _require(not (open_drain & ~owner))
            _require(not (owner & machine.cores[1 - index].owner_mask), Status.PIN_CONFLICT)
            machine.configure_pins(index, owner, open_drain)
        elif command == Command.START:
            _shape(request, address=True)
            self._validate_start(index, request.address)
            machine.start(index, request.address)
        else:
            raise _CommandError(Status.BAD_COMMAND)
        return b''

    def _validate_start(self, index, entry):
        core = self.machine.cores[index]
        _require(not core.running, Status.CORE_RUNNING)
        _require(core.program_valid, Status.NO_PROGRAM)
        _require(0 <= entry < len(core.program), Status.ADDRESS_RANGE)


class HostClient:
    """Synchronous example host; no retries, timing model or sequence deduplication."""

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.sequence = 0

    def transact(self, command, core=GLOBAL_CORE, address=0, count=0, payload=b''):
        if self.endpoint.ready:
            raise RuntimeError('endpoint has an unread response')
        request = Request(self.sequence, command, core, address, count, payload)
        frame = encode_request(request)
        self.endpoint.exchange(frame)
        self.sequence = (self.sequence + 1) & 0xff
        if not self.endpoint.ready:
            raise RuntimeError('endpoint did not produce a response')
        wire = self.endpoint.exchange(bytes(FETCH_BYTES))[1:]
        response = decode_response(wire[:7 + wire[4]])
        if response.seq != request.seq:
            raise RuntimeError('response sequence does not match request')
        if response.status != Status.OK:
            raise HostError(response)
        return response

    def load_program(self, core, words):
        """Validate a complete image locally, then upload in at most 8-word chunks."""
        words = tuple(words)
        if not 1 <= len(words) <= self.endpoint.machine.program_words:
            raise ValueError('image length is outside program capacity')
        for word in words:
            _uint(word, 32, 'program word')
        image = b''.join(word.to_bytes(4, 'little') for word in words)
        self.transact(Command.BEGIN_PROGRAM, core, payload=len(words).to_bytes(4, 'little'))
        for address in range(0, len(words), 8):
            chunk = image[address * 4:(address + 8) * 4]
            self.transact(Command.WRITE_PROGRAM, core, address, len(chunk) // 4, chunk)
        return self.transact(Command.COMMIT_PROGRAM, core, payload=crc16(image).to_bytes(2, 'little'))
