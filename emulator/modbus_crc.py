"""Independent CRC-16/MODBUS reference for byte-oriented RTU tests.

Frame helpers check length and CRC only. Address policy, function semantics
and inter-frame silence belong to the RTU endpoint.
"""


def _remainder(byte):
    # Divide byte * x^16 by x^16 + x^15 + x^2 + 1, highest term first.
    value = byte << 16
    while value.bit_length() > 16:
        value ^= 0x18005 << (value.bit_length() - 17)
    return value


_TABLE = tuple(_remainder(i) for i in range(256))
_REFLECT = bytes(int(f'{i:08b}'[::-1], 2) for i in range(256))


def _bytes(data):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError('expected bytes-like data')
    return bytes(data)


def crc16(data):
    """Return the numeric CRC register for any sequence of bytes."""
    # Reflect each octet to process it MSB first. The firmware shifts right
    # one bit at a time using 0xa001 and shares no computation with this table.
    value = 0xffff
    for byte in _bytes(data):
        index = (value >> 8) ^ _REFLECT[byte]
        value = ((value & 0xff) << 8) ^ _TABLE[index]
    return (_REFLECT[value & 0xff] << 8) | _REFLECT[value >> 8]


def append_crc(body):
    """Append low then high CRC bytes to an address, function and optional data."""
    body = _bytes(body)
    if not 2 <= len(body) <= 254:
        raise ValueError('RTU body must contain 2..254 bytes')
    return body + crc16(body).to_bytes(2, 'little')


def check_crc(frame):
    """Require a legal RTU length and zero remainder including the wire CRC."""
    frame = _bytes(frame)
    return 4 <= len(frame) <= 256 and crc16(frame) == 0
