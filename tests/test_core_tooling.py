"""Evidence guards for differential core verification, without external tools."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emulator.assembler import assemble
from tools.run_routed_gates import passing_times, stage_inputs

from tools.run_core_rtl import inspect_structure, parse_simulation
from tools.report_memory import MACRO


class CoreEvidenceTests(unittest.TestCase):
    def test_gate_stage_includes_all_firmware_sources(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            stage_inputs(stage)
            for role in ('worker', 'client', 'failure'):
                source = stage / 'firmware/examples' / f'mailbox_{role}.asm'
                self.assertTrue(assemble(source.read_text(encoding='utf-8')))
            for role in ('tx', 'rx'):
                self.assertTrue((stage / 'firmware/uart' / f'{role}.asm.in').is_file())
            self.assertTrue((stage / 'firmware/spi/controller.asm.in').is_file())
            self.assertTrue((stage / 'firmware/i2c/controller.asm.in').is_file())

    def test_gate_evidence_requires_every_pin_test_once(self):
        with TemporaryDirectory() as directory:
            xml = Path(directory) / 'results.xml'
            mailbox = '<testcase name="test_serial_dual_core_pins" sim_time_ns="10"/>'
            uart = '<testcase name="test_uart_duplex_pins" sim_time_ns="20"/>'
            spi = '<testcase name="test_spi_controller_pins" sim_time_ns="30"/>'
            i2c = '<testcase name="test_i2c_controller_pins" sim_time_ns="40"/>'
            good = spi + uart + mailbox + i2c
            xml.write_text(f'<testsuite>{good}</testsuite>')
            self.assertEqual(sum(passing_times(xml).values()), 100)
            for body in (good.replace(mailbox, ''), good.replace(uart, ''), good.replace(spi, ''),
                         good.replace(i2c, ''), good + uart, good.replace(i2c, spi),
                         good.replace('/>', '><skipped/></testcase>', 1),
                         good.replace('/>', '><failure/></testcase>', 1)):
                xml.write_text(f'<testsuite>{body}</testsuite>')
                with self.assertRaises(ValueError):
                    passing_times(xml)

    def test_gate_optional_suites_require_their_own_single_passing_case(self):
        with TemporaryDirectory() as directory:
            xml = Path(directory) / 'results.xml'
            suites = {'wait_benchmark': 'compare_wait_pins',
                      'concurrent_stress': 'concurrent_mailbox_pins',
                      'fault_recovery': 'fault_recovery_pins'}
            for flag, name in suites.items():
                case = f'<testcase name="{name}" sim_time_ns="45"/>'
                xml.write_text(f'<testsuite>{case}</testsuite>')
                self.assertEqual(passing_times(xml, **{flag: True}), {name: 45})
                with self.assertRaises(ValueError):
                    passing_times(xml)
                for other in suites.keys() - {flag}:
                    with self.subTest(flag=flag, other=other), self.assertRaisesRegex(ValueError, 'only one'):
                        passing_times(xml, **{flag: True, other: True})
                for body in ('', case * 2, case.replace(name, 'test_uart_duplex_pins'),
                             case.replace('/>', '><skipped/></testcase>'),
                             case.replace('/>', '><failure/></testcase>')):
                    xml.write_text(f'<testsuite>{body}</testsuite>')
                    with self.subTest(flag=flag, body=body), self.assertRaises(ValueError):
                        passing_times(xml, **{flag: True})

    def test_complete_expected_cases_edges_and_opcode_coverage_are_required(self):
        manifest = {'cases': [{'name': 'arithmetic'}, {'name': 'timing'}],
                    'total_ticks': 42, 'executed_opcodes': list(range(31))}
        log = 'CASE_PASS arithmetic\nCASE_PASS timing\nCORE_RTL_PASS cases=2 ticks=42 checks=126\n'
        self.assertEqual(parse_simulation(log, manifest)['clock_edges_compared'], 42)
        for bad in ('', log + log, log.replace("checks=126", "checks=125"), log.replace('ticks=42', 'ticks=41'),
                    log.replace('CASE_PASS timing', 'CASE_PASS arithmetic'), log + 'CORE_RTL_FAIL\n'):
            with self.subTest(log=bad), self.assertRaises(RuntimeError):
                parse_simulation(bad, manifest)
        with self.assertRaisesRegex(RuntimeError, '31 ISA'):
            parse_simulation(log, {**manifest, 'executed_opcodes': list(range(30))})

    def test_two_macros_and_substantial_sequential_state_survive_synthesis(self):
        def fixture(types):
            return {'modules': {'mpe_dual_core': {'cells': {
                str(i): {'type': kind} for i, kind in enumerate(types)}}}}
        good = [MACRO, MACRO] + ['$_DFFE_PP0P_'] * 256
        self.assertEqual(inspect_structure(fixture(good))['macro_count'], 2)
        for bad in (good[1:], good[:100], good + ['$mem_v2'], good + ['$_DLATCH_P_']):
            with self.subTest(types=bad[-2:]), self.assertRaises(RuntimeError):
                inspect_structure(fixture(bad))


if __name__ == '__main__':
    unittest.main()
