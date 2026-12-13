import unittest

from mes import MES
from work_orders import DEFAULT_PARTS, WorkOrder


class MESTests(unittest.TestCase):
    def test_yield_excludes_rejected_components(self):
        order = WorkOrder(1, "Dining table", 1)
        mes = MES()
        mes.configure([order])

        self.assertTrue(mes.record_produced(1))
        mes.record_rejected(1, "Leg #1", "QC - legs", "Defective component")
        mes.record_rejected(
            1, "Table #1", "Final QC", "Finish defect", is_table=True,
        )

        data = mes.data(1)
        totals = mes.totals()
        self.assertEqual(data.yield_pct(), 50.0)
        self.assertEqual(totals["component_rejected"], 1)
        self.assertEqual(totals["table_rejected"], 1)
        self.assertEqual(totals["yield_pct"], 50.0)

    def test_reconfiguration_preserves_previous_order_history(self):
        mes = MES()
        first = WorkOrder(1, "First", 1)
        mes.configure([first])
        mes.record_produced(1)

        mes.configure([WorkOrder(2, "Second", 3)])

        self.assertEqual(mes.data(1).produced, 1)
        self.assertEqual(mes.data(2).target, 3)
        self.assertEqual(mes.totals()["produced"], 1)

    def test_component_recipe_sets_variant_quality_multiplier(self):
        parts = dict(DEFAULT_PARTS)
        parts["tabletop"] = "Oak tabletop"
        order = WorkOrder(1, "Oak table", 5, parts)

        self.assertEqual(order.defect_multiplier("tabletop"), 0.7)
        self.assertEqual(order.defect_multiplier("legs"), 1.0)


if __name__ == "__main__":
    unittest.main()
