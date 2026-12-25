"""Synthetic SPI traces independent of the assembler, firmware and CPU model."""
import unittest

from emulator.spi_target import SpiTarget


def trace(mode):
    # Three ticks per half clock. Select at 5, edges 10,13,...,103,
    # deselect at 107 and release at 110. First and last bits are set.
    idle = 1 if mode in (2, 3) else 0
    preload = mode in (0, 2)
    bits = [int(bit) for bit in '1001011010000011']
    samples = [(0, 0)] * 2 + [(8 | idle, 11)] * 3
    samples.extend([(idle | (2 if preload else 0), 11)] * 5)
    for index, bit in enumerate(bits):
        samples.extend([((1 - idle) | (bit << 1), 11)] * 3)
        if preload and index < 15:
            bit = bits[index + 1]
        samples.extend([(idle | (bit << 1), 11)] * (4 if index == 15 else 3))
    return samples + [(8 | idle, 11)] * 3 + [(0, 0)] * 2


def feed(target, samples):
    for tick, (out, oe) in enumerate(samples):
        target.observe(tick, out, oe)
    return target.finish()


class SpiTargetTests(unittest.TestCase):
    def test_bidirectional_edges_in_all_modes(self):
        for mode in range(4):
            with self.subTest(mode=mode):
                target = SpiTarget(mode, b'\xd1\x2b', 3, 5, 4)
                sampled = []
                # The external reference samples replies before observing each
                # leading (0,2) or trailing (1,3) edge. Toggle unrelated GPIOs.
                for tick, (out, oe) in enumerate(trace(mode)):
                    if tick in range(10 if mode in (0, 2) else 13, 104, 6):
                        sampled.append(str(target.miso))
                    target.observe(tick + 20, out | ((tick & 15) << 4), oe | 0xf0)
                self.assertEqual(''.join(sampled), '1101000100101011')
                self.assertEqual(target.finish(), b'\x96\x83')
                self.assertEqual(target.edge_ticks, list(range(30, 124, 3)))
                self.assertEqual((target.enabled_tick, target.selected_tick,
                                  target.deselected_tick, target.released_tick), (22, 25, 127, 130))

    def test_reject_glitches_bad_phases_and_early_or_late_boundaries(self):
        for mode in range(4):
            sample = 10 if mode in (0, 2) else 13
            mutations = [(2, 1, 'idle SCK'), (4, 8, 'CS_N'), (5, 8, 'CS_N'),
                         (9, 1, 'SCK edge'), (10, 1, 'SCK edge'),
                         (55, 1, 'SCK edge'), (58, 8, 'CS_N'),
                         (103, 1, 'SCK edge'), (104, 1, 'SCK edge'),
                         (106, 8, 'CS_N'), (107, 8, 'CS_N'), (108, 1, 'idle SCK'),
                         (sample, 2, 'MOSI'), (sample + 90, 2, 'MOSI'),
                         (7, 2, 'MOSI'), (105, 2, 'MOSI')]
            for tick, mask, message in mutations:
                with self.subTest(mode=mode, tick=tick, mask=mask):
                    samples = trace(mode)
                    out, oe = samples[tick]
                    samples[tick] = out ^ mask, oe
                    with self.assertRaisesRegex(ValueError, message):
                        feed(SpiTarget(mode, bytes(2), 3, 5, 4), samples)

    def test_release_ownership_and_complete_capture_required(self):
        for tick, oe in [(0, 4), (25, 15), (15, 3), (109, 0), (110, 11), (111, 11)]:
            with self.subTest(tick=tick, oe=oe):
                samples = trace(0)
                samples[tick] = samples[tick][0], oe
                with self.assertRaises(ValueError):
                    feed(SpiTarget(0, bytes(2), 3, 5, 4), samples)
        for length in (0, 5, 56, 107, 110):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                feed(SpiTarget(2, bytes(2), 3, 5, 4), trace(2)[:length])
        for size in (1, 3):
            with self.assertRaises(ValueError):
                feed(SpiTarget(3, bytes(size), 3, 5, 4), trace(3))

    def test_invalid_configuration_and_missing_samples(self):
        for args in ((4, b'a', 1, 1, 1), (True, b'a', 1, 1, 1),
                     (0, b'', 1, 1, 1), (0, 4, 1, 1, 1), (1, b'a', 0, 1, 1),
                     (2, b'a', 1, 1.5, 1), (3, b'a', 1, 1, -1)):
            with self.assertRaises(ValueError):
                SpiTarget(*args)
        for invalid in (0, 2):
            target = SpiTarget(0, b'a', 3, 5, 4)
            target.observe(0, 0, 0)
            with self.assertRaisesRegex(ValueError, 'consecutive'):
                target.observe(invalid, 0, 0)
