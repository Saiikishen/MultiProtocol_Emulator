"""Edge-driven SPI peripheral and timing checks for one controller burst."""


class SpiTarget:
    """Present MISO before each tick, then observe the controller's pins.

    GPIO 0..3 are SCK, MOSI, MISO and active-low select. Other lanes are
    independent. One byte of reply is shifted out per captured MOSI byte.
    """

    def __init__(self, mode, reply, half_ticks, setup_ticks, hold_ticks):
        if type(mode) is not int or mode not in range(4):
            raise ValueError('SPI mode must be 0..3')
        if not isinstance(reply, bytes) or not reply:
            raise ValueError('SPI target needs a nonempty bytes reply')
        if any(type(n) is not int or n < 1 for n in (half_ticks, setup_ticks, hold_ticks)):
            raise ValueError('SPI timing intervals must be positive whole ticks')

        self._idle = mode >> 1
        self._phase = mode & 1
        self._half = half_ticks
        self._first_edge = half_ticks + setup_ticks
        self._edge_count = 16 * len(reply)
        self._cs_end = self._first_edge + (self._edge_count - 1) * half_ticks + hold_ticks
        self._reply = reply
        self._received = bytearray(len(reply))
        self._samples = 0
        self._last_tick = None
        self._sck = self._idle
        self._mosi = 0
        self.miso = 0
        self.enabled_tick = self.selected_tick = self.deselected_tick = self.released_tick = None
        self.edge_ticks = []

    def _launch(self):
        # The trailing edge after the final phase-zero sample has no next bit.
        byte, bit = divmod(self._samples, 8)
        if byte < len(self._reply):
            self.miso = (self._reply[byte] >> (7 - bit)) & 1

    def observe(self, tick, output, oe):
        """Validate every cycle, including the guards around active select."""
        if type(tick) is not int or tick < 0 or (
                self._last_tick is not None and tick != self._last_tick + 1):
            raise ValueError('SPI observation ticks must be consecutive nonnegative integers')
        self._last_tick = tick
        if type(output) is not int or type(oe) is not int or not (0 <= output <= 255 and 0 <= oe <= 255):
            raise ValueError('SPI output and oe must be pin bytes')
        driven = oe & 0x0f
        if driven & 4:
            raise ValueError(f'controller driving MISO at tick {tick}')
        if self.enabled_tick is None:
            if not driven:
                return
            self.enabled_tick = tick
        elapsed = tick - self.enabled_tick
        if elapsed >= self._cs_end + self._half:
            if driven:
                raise ValueError(f'SPI pins still enabled after end guard at tick {tick}')
            if self.released_tick is None:
                self.released_tick = tick
            return
        if driven != 0x0b:
            raise ValueError(f'incomplete SPI output enables at tick {tick}')

        sck = output & 1
        mosi = (output >> 1) & 1
        selected = not (output & 8)
        if selected != (self._half <= elapsed < self._cs_end):
            raise ValueError(f'unexpected CS_N level at tick {tick}')
        if not selected:
            if sck != self._idle:
                raise ValueError(f'wrong idle SCK polarity at tick {tick}')
            if elapsed == self._cs_end:
                self.deselected_tick = tick
                self.miso = 0
            return
        if self.selected_tick is None:
            self.selected_tick = tick
            self._mosi = mosi
            if not self._phase:
                self._launch()

        edge = sck != self._sck
        index = len(self.edge_ticks)
        due = index < self._edge_count and elapsed == self._first_edge + index * self._half
        if edge != due:
            raise ValueError(f'unexpected or missing SCK edge at tick {tick}')
        leading = sck != self._idle
        sample = leading != self._phase
        if mosi != self._mosi and (not edge or sample):
            raise ValueError(f'MOSI changed outside a launch edge at tick {tick}')
        if edge:
            self.edge_ticks.append(tick)
            if sample:
                byte, bit = divmod(self._samples, 8)
                self._received[byte] |= mosi << (7 - bit)
                self._samples += 1
            else:
                self._launch()
        self._sck, self._mosi = sck, mosi

    def finish(self):
        """Return the captured controller payload after a complete release."""
        if (self.released_tick is None or self.deselected_tick is None
                or len(self.edge_ticks) != self._edge_count or self._samples != len(self._reply) * 8):
            raise ValueError('incomplete SPI burst or missing output release')
        return bytes(self._received)
