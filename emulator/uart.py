"""Generate UART programs for the existing two-cycle ISA at 20 MHz."""
from pathlib import Path

CLOCK_HZ = 20_000_000
BAUDS = (9600, 19200, 115200)
FORMATS = ('8N1', '8E1', '8N2')
MAX_RECORDS = 253
FALSE_START_LIMIT = 16
FIRMWARE = Path(__file__).resolve().parents[1] / 'firmware/uart'


def bit_ticks(baud):
    """Choose the nearest whole number of system clocks per serial bit."""
    if type(baud) is not int or baud not in BAUDS:
        raise ValueError(f'baud must be one of {BAUDS}')
    return (CLOCK_HZ + baud // 2) // baud


def _render(role, framing, baud, **delays):
    if framing not in FORMATS:
        raise ValueError(f'framing must be one of {FORMATS}')
    template = (FIRMWARE / f'{role}.asm.in').read_text(encoding='utf-8')
    return template.format(framing=framing, baud=baud, limit=MAX_RECORDS + 1,
                           false_limit=FALSE_START_LIMIT, **delays)


def tx_source(framing, baud):
    """Return an assemblable core 0 program. Only lane 0 may be enabled."""
    t = bit_ticks(baud)
    stop_ticks = (2 if framing == '8N2' else 1) * t
    parity = f'OUT R3\nSLEEP {t - 4}' if framing == '8E1' else ''
    return _render('tx', framing, baud, idle=t - 20, start=t - 8, data=t - 12,
                   parity=parity, more=stop_ticks - 15, last=stop_ticks - 8)


def rx_source(framing, baud):
    """Return an assemblable core 1 program. The synchronized RX input is lane 1."""
    t = bit_ticks(baud)
    parity = ''
    if framing == '8E1':
        parity = f"""IN R4
ANDI R4, 2
XOR R5, R4
SHL R5, 7
OR R0, R5
SLEEP {t - 12}"""
    # A second stop is good only if both samples were high.
    second = f'SLEEP {t - 4}\nIN R5\nAND R4, R5' if framing == '8N2' else ''
    return _render('rx', framing, baud, center=t // 2 - 6, first=t - 14,
                   data=t - 18, parity=parity, second_stop=second)
