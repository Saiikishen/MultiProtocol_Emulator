"""The release runner must tell an intended assertion from an infrastructure failure."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.run_regression import COCOTB_SEED, MISMATCH, check_xml, execute


class RegressionTests(unittest.TestCase):
    def test_exact_name_seed_and_nonempty_pass(self):
        suite = ('<testsuites><testsuite><property name="random_seed" value="%d"/>'
                 '<testcase name="request_ack" classname="try_handshake" sim_time_ns="4"/>'
                 '</testsuite></testsuites>') % COCOTB_SEED
        with TemporaryDirectory() as folder:
            xml = Path(folder) / "results.xml"
            xml.write_text(suite)
            check_xml(xml, "try_handshake")
            with self.assertRaises(ValueError):
                check_xml(xml, "try_handshake", fault="short_wait")
            for bad in (suite.replace("request_ack", "other"), suite.replace(str(COCOTB_SEED), "17"),
                        suite.replace('ns="4"', 'ns="0"'), suite.replace('ns="4"/>', 'ns="4"><skipped/></testcase>'),
                        suite.replace("</testsuite>", '<testcase name="request_ack"/></testsuite>')):
                xml.write_text(bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    check_xml(xml, "try_handshake")

    def test_negative_control_requires_the_expected_assertion(self):
        result = (f'<testsuite><property name="random_seed" value="{COCOTB_SEED}"/>'
                  '<testcase name="request_ack" classname="try_handshake">'
                  f'<failure error_type="AssertionError" error_msg="{MISMATCH}&#10;assert 19 == 20"/>'
                  '</testcase></testsuite>')
        with TemporaryDirectory() as folder:
            xml = Path(folder) / "results.xml"
            xml.write_text(result)
            check_xml(xml, "try_handshake", fault="short_wait")
            for wrong_control in ("no_ready", "unknown_miso"):
                with self.assertRaises(ValueError):
                    check_xml(xml, "try_handshake", fault=wrong_control)
            with self.assertRaises(ValueError):
                check_xml(xml, "try_handshake")
            for wrong in (result.replace(MISMATCH, "Expected 20 ticks, measured 18"),
                          result.replace("AssertionError", "RuntimeError"), result.replace("failure", "error")):
                xml.write_text(wrong)
                with self.assertRaises(ValueError):
                    check_xml(xml, "try_handshake", fault="short_wait")

    def test_nonzero_exit_is_fatal_even_with_a_success_message(self):
        with TemporaryDirectory() as folder:
            log = Path(folder) / "run.log"
            with self.assertRaisesRegex(RuntimeError, "exit 7"):
                execute([sys.executable, "-c", "print('PASS'); raise SystemExit(7)"], log)
            with self.assertRaisesRegex(RuntimeError, "exit 0"):
                execute([sys.executable, "-c", "pass"], log.with_name("probe.log"), negative=True)


if __name__ == "__main__":
    unittest.main()
