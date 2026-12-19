"""Offline fixtures for OpenROAD's two congestion report formats."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from tools import plot_congestion as plot


HORIZONTAL = """violation type: Horizontal congestion
  srcs: net:bus[0] net:enable net:enable
  comment: capacity:2 usage:4 congestion:2
  bbox = (97.5, 30) - (102.5, 36.5) on Layer -
"""
VERTICAL = """violation type: Vertical congestion
  srcs:
  congestion information: capacity:0 usage:1 overflow:1
  bbox = ( 1714.4, 703.9 ) - ( 1724.16, 710.64) on Layer -
"""
TABLE = """[INFO GRT-0096] Final congestion report:
Layer     Resource   Demand   Usage (%)     Max H / Max V / Total Congestion
Metal1          0         0       0.0%           0 /  0 /  0
Metal2      10000      1200      12.0%           1 /  0 /  2
Metal3      20000      4000      20.0%           3 /  0 /  8
Metal4      10000       500       5.0%           0 /  1 /  1
Total       40000      5700     14.25%           4 /  1 / 11
"""


class CongestionTests(unittest.TestCase):
    def test_2d_excess_is_separate_from_layer_overflow(self):
        marks = plot.parse_markers(VERTICAL + HORIZONTAL)
        totals = plot.layer_totals(TABLE)
        summary = plot.summarize(marks, {}, totals)
        self.assertEqual(summary['marker_overflow_by_direction'], {'Horizontal': 2, 'Vertical': 1})
        self.assertEqual(summary['marker_overflow_by_x_strip'][0], {'x_um': [100, 200], 'overflow': 2})
        self.assertEqual(summary['marker_overflow'], 3)
        self.assertEqual(summary['final_layer_overflow']['Total'], 11)
        peak, edge = summary['regions']
        self.assertEqual(peak['bounds_um'], [100, 0, 200, 100])
        self.assertEqual(peak['top_source_net_marker_counts'], {'bus[0]': 1, 'enable': 1})
        self.assertEqual(edge['bounds_um'], [1700, 700, 1724.16, 710.64])

    def test_summary_ignores_marker_order_and_groups_by_center(self):
        a = plot.parse_markers(HORIZONTAL + VERTICAL + HORIZONTAL.replace('30)', '130)').replace('36.5)', '136.5)'))
        summary = plot.summarize(a, {}, None)
        self.assertEqual(summary, plot.summarize(a[::-1], {}, None))
        self.assertEqual([r['overflow'] for r in summary['marker_overflow_by_x_strip']], [4, 1])
        self.assertEqual([r['overflow'] for r in summary['regions']], [2, 2, 1])

    def test_reject_bad_reports(self):
        for text in ('garbage', HORIZONTAL + VERTICAL[:-12], VERTICAL.replace('1714.4', '1874'),
                     HORIZONTAL.replace('congestion:2', 'congestion:4')):
            with self.subTest(report=text), self.assertRaises(ValueError):
                plot.parse_markers(text)
        for log in ('', TABLE[:-10], TABLE.replace(' / 11', ' / 12'), TABLE.replace('Metal3', 'Metal2')):
            with self.subTest(log=log), self.assertRaises(ValueError):
                plot.layer_totals(log)

    def test_cli_map_and_source_provenance(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report, log, svg, output = [root / name for name in ('in.rpt', 'in.log', 'map.svg', 'map.json')]
            report.write_text(HORIZONTAL + VERTICAL, encoding='utf-8')
            log.write_text(TABLE, encoding='utf-8')
            argv = ['map', str(report), '--log', str(log), '--json', str(output), '--svg', str(svg)]
            with patch('sys.argv', argv):
                plot.main()
            summary = json.loads(output.read_bytes())
            self.assertEqual(set(summary['sha256']), {'report', 'config', 'log'})
            self.assertEqual(len(summary['configured_sram_boxes_um']), 2)
            labels = ''.join(ElementTree.parse(svg).getroot().itertext())
            self.assertIn('Metal3', labels)
            self.assertIn('SRAM 1', labels)

    def test_empty_report_needs_zero_overflow_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report, log = root / 'empty.rpt', root / 'route.log'
            report.write_text('', encoding='utf-8')
            log.write_text(TABLE, encoding='utf-8')
            argv = ['map', str(report), '--log', str(log), '--json', str(root / 'report.json'),
                    '--svg', str(root / 'report.svg')]
            with patch('sys.argv', argv), patch('sys.stderr'), self.assertRaises(SystemExit):
                plot.main()
            log.write_text(TABLE.replace('/  2', '/  0').replace('/  8', '/  0')
                           .replace('/  1', '/  0').replace('/ 11', '/  0'), encoding='utf-8')
            with patch('sys.argv', argv):
                plot.main()
            self.assertEqual(json.loads((root / 'report.json').read_bytes())['marker_count'], 0)


if __name__ == '__main__':
    unittest.main()
