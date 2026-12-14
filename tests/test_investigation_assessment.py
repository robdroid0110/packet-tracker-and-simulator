import unittest

from netsim.investigation_assessment import CRITERIA, grade, weights
from netsim.model import LabError


class InvestigationAssessmentTests(unittest.TestCase):
    def test_default_weights_preserve_the_original_total(self):
        outcomes = dict.fromkeys(CRITERIA, True)
        report = grade(outcomes, {}, titles={}, hints_used=[])
        self.assertEqual((report["score"], report["maximum"]), (100, 100))
        self.assertEqual(sum(row["points"] for row in report["criteria"]), 100)

    def test_custom_weights_apply_to_evidence_and_deduct_hints(self):
        outcomes = dict.fromkeys(CRITERIA, True)
        outcomes["control"] = False
        report = grade(outcomes, {"finding": 40, "summary": 0},
                       titles={"finding": "Identified the affected static route"},
                       hints_used=[{"id": "look-at-path", "role": "soc", "cost": 7, "revealed_at": 70}])
        self.assertEqual((report["score"], report["base_score"], report["maximum"]), (98, 105, 120))
        self.assertEqual(report["hint_penalty"], 7)
        finding = next(row for row in report["criteria"] if row["id"] == "finding")
        self.assertEqual(finding, {"id": "finding", "title": "Identified the affected static route", "points": 40, "met": True})
        empty = grade(dict.fromkeys(CRITERIA, False), {}, titles={}, hints_used=report["hints_used"])
        self.assertEqual(empty["score"], 0)

    def test_rejects_invalid_or_pointless_weight_maps(self):
        for overrides in ({"invented": 3}, {"finding": -1}, {"finding": True}, {"finding": 100.5},
                          {"finding": 101}, [], dict.fromkeys(CRITERIA, 0)):
            with self.subTest(overrides=overrides), self.assertRaises(LabError):
                weights(overrides)
