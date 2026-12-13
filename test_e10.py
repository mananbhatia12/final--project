import unittest

from e10.producer import TableE10Simulator, line_protocol


class TableE10Tests(unittest.TestCase):
    def test_simulator_emits_table_and_finishing_cell_metrics(self):
        simulator = TableE10Simulator(seed=42)
        fields = simulator.tick()

        self.assertIn("parts_produced", fields)
        self.assertIn("reject_count", fields)
        self.assertIn("finish_temp_c", fields)
        self.assertIn("humidity_pct", fields)
        self.assertIn("heater_output_pct", fields)
        self.assertIn("fault", fields)
        self.assertGreaterEqual(fields["humidity_pct"], 25)
        self.assertLessEqual(fields["humidity_pct"], 70)

    def test_line_protocol_encodes_types_for_influxdb(self):
        point = line_protocol({
            "parts_produced": 3,
            "finish_temp_c": 54.5,
            "operating_state": 'Finishing "active"',
        })

        self.assertIn("table_e10,line=table-line-01,source=container-simulator", point)
        self.assertIn("parts_produced=3i", point)
        self.assertIn("finish_temp_c=54.500", point)
        self.assertIn('operating_state="Finishing \\"active\\""', point)


if __name__ == "__main__":
    unittest.main()
