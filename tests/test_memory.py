"""Boundary and provenance checks for the Day 3 capacity decision."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.report_memory import PDK_REVISION, capacity_plan, example_capacity, report


def example(program=1, count=0, highest=None):
    return {'example': 'fixture', 'program_words': program,
            'initialized_data_words': count,
            'highest_initialized_data_address': highest}


class MemoryCapacityTests(unittest.TestCase):
    def test_exact_macro_boundary_and_padding(self):
        plan = capacity_plan()
        self.assertTrue(plan['capacity_ok'])
        self.assertEqual(plan['logical_storage_bytes'], 3072)
        self.assertEqual(plan['physical_storage_bits'] // 8, 4096)
        self.assertEqual(plan['unused_bits_in_allocated_words'] // 8, 1024)
        self.assertEqual(plan['data_window_inclusive'], [256, 511])
        self.assertEqual(plan['spare_physical_words_per_core'], 0)

    def test_growth_by_one_word_does_not_fit(self):
        for sizes in ({'program_words': 257}, {'data_words': 257}):
            with self.subTest(sizes=sizes):
                plan = capacity_plan(**sizes)
                self.assertFalse(plan['capacity_ok'])
                self.assertEqual(plan['word_shortfall_per_core'], 1)

    def test_more_narrow_words_do_not_satisfy_single_access_instruction(self):
        plan = capacity_plan(macro_words=1024, macro_width=16)
        self.assertFalse(plan['capacity_ok'])
        self.assertEqual(plan['width_shortfall_bits'], 16)
        self.assertEqual(plan['word_shortfall_per_core'], 0)

    def test_bigger_macro_reserves_words_without_growing_logical_contract(self):
        plan = capacity_plan(macro_words=1024)
        self.assertTrue(plan['capacity_ok'])
        self.assertEqual(plan['spare_physical_words_per_core'], 512)
        self.assertEqual(plan['logical_storage_bytes'], 3072)
        self.assertEqual(plan['physical_macros'], 2)

    def test_invalid_dimensions_rejected(self):
        for value in (0, -1, 1.5, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    capacity_plan(data_words=value)

    def test_exact_program_boundary_and_overflow(self):
        self.assertTrue(example_capacity(example(program=256), 256, 256)['fits_current_fixture'])
        result = example_capacity(example(program=257), 256, 256)
        self.assertFalse(result['fits_current_fixture'])
        self.assertEqual(result['program_shortfall_words'], 1)
        self.assertFalse(result['full_protocol_capacity_proven'])

    def test_sparse_result_address_not_occupied_count_controls_fit(self):
        sparse = example(program=22, count=8, highest=255)
        self.assertTrue(example_capacity(sparse, 256, 256)['fits_current_fixture'])
        result = example_capacity(sparse, 256, 255)
        self.assertFalse(result['fits_current_fixture'])
        self.assertEqual(result['data_span_shortfall_words'], 1)
        self.assertEqual(result['initialized_data_words'], 8)

    def test_empty_and_inconsistent_data_images(self):
        self.assertEqual(example_capacity(example(), 1, 1)['data_address_span_words'], 0)
        for count, highest in ((0, 0), (1, None), (2, 0), (1, -1), (-1, None)):
            with self.subTest(count=count, highest=highest):
                with self.assertRaises(ValueError):
                    example_capacity(example(count=count, highest=highest), 256, 256)


class MemoryProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for directory in ('reports', 'emulator', 'tools'):
            (self.root / directory).mkdir()
        self.source = self.root / 'emulator/model.py'
        self.source.write_bytes(b'# deterministic fixture\n')
        (self.root / 'tools/report_memory.py').write_bytes(b'# report fixture\n')
        model = {'source_files_sha256': {
            'emulator/model.py': hashlib.sha256(self.source.read_bytes()).hexdigest()},
            'examples': [example()]}
        (self.root / 'reports/model_examples_v0.1.json').write_text(json.dumps(model), encoding='utf-8')
        self.baseline = {'pdk': {'PDK_VERSION': PDK_REVISION},
                         'metrics': {'design__die__bbox': '0 0 1724.16 710.64'},
                         'design': 'adder only', 'run_url': 'https://example.invalid/run'}
        self.write_baseline()

    def write_baseline(self):
        (self.root / 'reports/baseline_results_8x4.json').write_text(
            json.dumps(self.baseline), encoding='utf-8')

    def test_reproducible_output_does_not_claim_physical_pass(self):
        first = report(self.root)
        self.assertEqual(first, report(self.root))
        self.assertFalse(first['outline_arithmetic_only']['placement_or_timing_pass'])
        self.assertEqual(first['source_files_sha256']['emulator/model.py'],
                         hashlib.sha256(self.source.read_bytes()).hexdigest())

    def test_stale_executable_inputs_require_regenerating_example_report(self):
        self.source.write_bytes(b'# changed input\n')
        with self.assertRaisesRegex(ValueError, 'stale example report'):
            report(self.root)

    def test_alternate_report_is_hashed_and_checked(self):
        tracked = self.root / 'reports/model_examples_v0.1.json'
        alternate = self.root / 'reports/fresh_model.json'
        alternate.write_bytes(tracked.read_bytes())
        tracked.write_text('{}', encoding='utf-8')
        result = report(self.root, model_report=alternate)
        self.assertIn('reports/fresh_model.json', result['source_files_sha256'])
        self.assertNotIn('reports/model_examples_v0.1.json', result['source_files_sha256'])
        self.source.write_bytes(b'# changed since alternate report\n')
        with self.assertRaisesRegex(ValueError, 'stale example report'):
            report(self.root, model_report=alternate)

    def test_pdk_revision_drift_requires_review(self):
        self.baseline['pdk']['PDK_VERSION'] = 'another-revision'
        self.write_baseline()
        with self.assertRaisesRegex(ValueError, 'PDK changed'):
            report(self.root)


if __name__ == '__main__':
    unittest.main()
