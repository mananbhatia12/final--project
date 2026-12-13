import random
import unittest

from prod import (
    AssemblyStation,
    Component,
    FinalInspection,
    FinishingStation,
    ProductionLine,
    Quality,
)


class ProductionLineTests(unittest.TestCase):
    def test_component_qc_rejects_defective_component(self):
        raw = Component("tabletop", 1, Quality.DEFECTIVE)
        line = ProductionLine()
        self.assertIsNone(line.qcs["tabletop"].process(raw))

    def test_assembly_requires_four_component_types(self):
        line = ProductionLine()
        parts = {
            "tabletop": Component("tabletop", 1),
            "legs": Component("legs", 1),
            "apron": Component("apron", 1),
            "screws": Component("screws", 1),
        }
        table = line.assembly.process(parts)
        self.assertTrue(table.is_complete())

    def test_final_qc_rejects_joint_failure(self):
        parts = {
            "tabletop": Component("tabletop", 1),
            "legs": Component("legs", 1),
            "apron": Component("apron", 1),
            "screws": Component("screws", 1),
        }
        table = AssemblyStation(defect_rate=1).process(parts)
        table = FinishingStation(defect_rate=0).process(table)
        self.assertIsNone(FinalInspection("Final QC").process(table))

    def test_reproducible_target_run(self):
        random.seed(7)
        line = ProductionLine()
        line.run(3)
        self.assertEqual(len(line.shipped), 3)


if __name__ == "__main__":
    unittest.main()
