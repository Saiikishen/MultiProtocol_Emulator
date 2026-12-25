"""Edge-driven, open-drain I2C target independent of the controller and ISA."""


class I2CTarget:
    """Resolve GPIO 0 (SCL) and GPIO 1 (SDA) with ideal pull-ups.

    nack_data indexes attempted write bytes, including the rejected byte.
    stretch_at indexes SCL releases after a low, including the extra clocks
    used for repeated START and STOP. Both indices start at zero.
    allow_early_stop permits aborts in the middle of a byte on a late clock.
    """

    def __init__(self, address, reply=b'', *, nack_address=False, nack_data=None,
                 stretch_at=None, stretch_ticks=0, allow_early_stop=False):
        if type(address) is not int or not 0 <= address < 128:
            raise ValueError('target address must be seven bits')
        if (not isinstance(reply, bytes) or type(nack_address) is not bool
                or type(allow_early_stop) is not bool):
            raise ValueError('expected bytes reply and boolean fault options')
        for index in (nack_data, stretch_at):
            if index is not None and (type(index) is not int or index < 0):
                raise ValueError('fault indices must be nonnegative integers')
        if type(stretch_ticks) is not int or stretch_ticks < 0:
            raise ValueError('stretch_ticks must be a nonnegative integer')

        self.addresses = []  # raw bytes including the direction bit
        self.writes = bytearray()
        self.read_acks = []
        self.starts = []
        self.stops = []
        self.rising_ticks = []
        self.falling_ticks = []
        self._address = address
        self._reply = reply
        self._nack_address = nack_address
        self._allow_early_stop = allow_early_stop
        self._nack_data = nack_data
        self._stretch_at = stretch_at
        self._stretch_ticks = stretch_ticks
        self._release_tick = None
        self._last_tick = None
        self._lines = 3
        self._pull_sda = False
        self._mode = 'idle'
        self._bits = self._byte = 0

    def _rise(self, sda, driving_sda):
        if self._mode in ('idle', 'ignored'):
            return
        self._bits += 1
        if self._mode == 'read':
            if self._bits == 9:
                self.read_acks.append(sda == 0)
                self._next = 'read' if sda == 0 else 'ignored'
            elif driving_sda:
                raise ValueError('controller driving SDA during target read data')
        elif self._bits == 9:
            if driving_sda:
                raise ValueError('controller driving SDA during target ACK')
        else:
            self._byte = (self._byte << 1) | sda
            if self._bits == 8:
                if self._mode == 'address':
                    self.addresses.append(self._byte)
                    accept = self._byte >> 1 == self._address and not self._nack_address
                    self._next = ('read' if self._byte & 1 else 'write') if accept else 'ignored'
                else:
                    self._next = 'ignored' if len(self.writes) == self._nack_data else 'write'
                    self.writes.append(self._byte)

    def _fall(self):
        # Only change the target's SDA driver while SCL is low.
        if self._bits == 9:
            self._bits = self._byte = 0
            self._mode = self._next
        self._pull_sda = False
        if self._mode == 'read' and self._bits < 8:
            index = len(self.read_acks)
            if index >= len(self._reply):
                raise ValueError('target reply exhausted before controller NACK')
            self._pull_sda = not (self._reply[index] & (0x80 >> self._bits))
        elif self._mode in ('address', 'write') and self._bits == 8:
            self._pull_sda = self._next != 'ignored'

    def step(self, tick, output, oe):
        """Observe one controller tick and return the resolved two-bit bus."""
        if type(tick) is not int or tick < 0 or (
                self._last_tick is not None and tick != self._last_tick + 1):
            raise ValueError('I2C ticks must be consecutive nonnegative integers')
        if any(type(x) is not int or not 0 <= x <= 255 for x in (output, oe)):
            raise ValueError('I2C output and oe must be pin bytes')
        if output & oe & 3:
            raise ValueError(f'active high drive on open-drain I2C at tick {tick}')
        self._last_tick = tick

        prev_scl, prev_sda = self._lines & 1, self._lines >> 1
        scl = int(not (oe & 1))
        if scl and not prev_scl and len(self.rising_ticks) == self._stretch_at:
            if self._release_tick is None:
                self._release_tick = tick + self._stretch_ticks
            scl = int(tick >= self._release_tick)
        if prev_scl and not scl:
            self.falling_ticks.append(tick)
            self._fall()
        sda = int(not (oe & 2 or self._pull_sda))
        if scl and not prev_scl:
            self.rising_ticks.append(tick)
            self._rise(sda, oe & 2)
        elif scl and sda != prev_sda:
            # A STOP or repeated START can follow one provisional data edge.
            if self._bits > 1 and not (sda and self._allow_early_stop):
                raise ValueError(f'SDA changed with SCL high inside a byte at tick {tick}')
            self._bits = self._byte = 0
            if sda:
                self.stops.append(tick)
                self._mode = 'idle'
            else:
                self.starts.append(tick)
                self._mode = 'address'
        self._lines = scl | (sda << 1)
        return self._lines
