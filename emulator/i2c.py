"""Render the 20 MHz, Standard-mode I2C firmware for either GPIO engine."""
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / 'firmware/i2c/controller.asm.in'
I2C_PINS = 0x03  # SCL and SDA, both open-drain
MAX_BYTES = 125


def controller_source(timeout=256):
    """Bound each WAIT in core ticks. One tick covers input synchronization."""
    if type(timeout) is not int or not 1 <= timeout <= 65535:
        raise ValueError('timeout must be an integer in 1..65535')
    return TEMPLATE.read_text(encoding='ascii').format(timeout=timeout)
