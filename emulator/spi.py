"""Render a GPIO SPI controller for either programmable engine."""
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / 'firmware/spi/controller.asm.in'
SPI_OUTPUTS = 0x0b  # SCK, MOSI and CS_N. MISO stays an input.
MAX_BYTES = 254


def controller_source(mode, half_ticks=50, setup_ticks=50, hold_ticks=50):
    """Generate one 8-bit MSB-first profile. All intervals use core clock ticks."""
    for name, value, low, high in [('mode', mode, 0, 3), ('half_ticks', half_ticks, 40, 65535),
                                   ('setup_ticks', setup_ticks, 6, 65535),
                                   ('hold_ticks', hold_ticks, 20, 65535)]:
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f'{name} must be an integer in {low}..{high}')
    idle, phase = divmod(mode, 2)
    launch = idle ^ phase
    # With phase zero, preload MOSI and bypass the first launch instruction.
    # The last bit then needs one more clock transition back to idle.
    level = ('LOW', 'HIGH')
    trailing = '' if phase else f'SLEEP {half_ticks - 20}\nPIN 0, {level[idle]}'
    return TEMPLATE.read_text(encoding='ascii').format(
        mode=mode, half=half_ticks, setup=setup_ticks, hold=hold_ticks,
        launch=launch, sample_level=level[1 - launch], idle_bus=8 | idle,
        initial_bits=8 if phase else 7, preload='' if phase else 'OR R6, R5',
        first='shift' if phase else 'sample', guard=half_ticks - 4, select=setup_ticks - 6,
        to_sample=half_ticks - 8, same_byte=half_ticks - 26, next_byte=half_ticks - 39,
        trailing=trailing, deselect=hold_ticks - (20 if phase else 4))
