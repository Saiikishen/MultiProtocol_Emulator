# Modbus RTU checksum reference

The [Python reference](../emulator/modbus_crc.py) builds and checks the two CRC
bytes for a complete RTU byte sequence. It covers the address, function and
data. The low CRC byte goes on the wire first. Frame length includes the two
CRC bytes and ranges from 4 to 256 bytes. See figure 12 and appendix B of the
[Modbus Serial Line Guide](https://www.modbus.org/file/secure/modbusoverserial.pdf).

Run this example in Python from the repository root.

```python
from emulator.modbus_crc import append_crc, check_crc, crc16

body = bytes.fromhex('01 03 00 00 00 0a')
assert crc16(body) == 0xcdc5
assert append_crc(body) == bytes.fromhex('01 03 00 00 00 0a c5 cd')
assert check_crc(append_crc(body))
assert not check_crc(bytes.fromhex('01 03 00 00 00 0a cd c5'))
```

The [firmware kernel](../firmware/examples/modbus_crc.asm) processes one bit at
a time, shifting right. The reference generates a byte table by polynomial
division and processes reflected octets most significant bit first. The
[tests](../tests/test_modbus_crc.py) compare both against fixed wire bytes,
including a broadcast and an exception, and flip each bit of the read request.

A passing checksum establishes length and CRC consistency only. The caller
still needs to delimit frames using silence and validate addressing, function
codes and data before acting on a request.
