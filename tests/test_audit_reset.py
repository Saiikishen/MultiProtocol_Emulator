"""Small flattened CMOS5L fixtures for the reset distribution audit."""
import unittest

from tools.audit_reset import topology


NETLIST = r"""
sg13cmos5l_dfrbpq_1 sync0 (.CLK(clk), .D(one), .Q(\system_i.reset_release[0] ));
sg13cmos5l_dlygate4sd3_1 hold0 (.A(\system_i.reset_release[0] ), .X(between));
sg13cmos5l_dfrbpq_1 sync1 (.CLK(clk), .D(between), .Q(rst_n));
sg13cmos5l_buf_4 tree_root (.A(rst_n), .X(branch));
sg13cmos5l_dlygate4sd3_1 hold1 (.A(branch), .X(delayed_reset));
sg13cmos5l_dfrbpq_1 payload0 (.CLK(clk), .RESET_B(branch), .D(d), .Q(data[0]));
sg13cmos5l_dfrbpq_1 payload1 (.CLK(clk), .RESET_B(delayed_reset), .D(d), .Q(data[1]));
sg13cmos5l_dlygate4sd3_1 hold2 (.A(data[0]), .X(delayed_data));
"""


class TestResetTopology(unittest.TestCase):
    def test_distinguish_reset_and_data_delays(self):
        result = topology(NETLIST)
        self.assertEqual(result["max_branch_fanout"], 2)
        self.assertEqual(result["direct_standard_cell_loads"], 1)
        self.assertEqual(result["buffer_stages_to_async_pins"], [1, 2])
        self.assertEqual(result["hold_cells_total"], 3)
        self.assertEqual(result["hold_cells_between_release_flops"], 1)
        self.assertEqual(result["hold_cells_in_distribution_tree"], 1)
        self.assertEqual(result["top_five_direct_q_groups"]["data"], 1)

    def test_broken_chain_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "second-stage"):
            topology(NETLIST.replace(".D(between)", ".D(other)"))

    def test_missing_endpoints(self):
        with self.assertRaisesRegex(ValueError, "No asynchronous"):
            topology(NETLIST.replace(".RESET_B(", ".B("))
