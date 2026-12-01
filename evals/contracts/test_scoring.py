import unittest

from evaluate import score


class CitationScoring(unittest.TestCase):
    def test_citation_must_match_the_labeled_category_and_clause(self):
        case = {"expected": [["C101", "fee_escalation"]]}
        result = score(case, {"top_cross_contract_risks": "C101: fees increase.\nC999: fees increase."})
        self.assertEqual(result["matches"], [("C101", "fee_escalation")])
        self.assertEqual(result["false_positives"], [("C999", "fee_escalation")])

    def test_uncited_category_does_not_recover_a_missed_clause(self):
        case = {"expected": [["C301", "automatic_renewal"]]}
        result = score(case, {"top_cross_contract_risks": "Automatic renewal for five years."})
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["misses"], [("C301", "automatic_renewal")])
        self.assertEqual(result["uncited"][0]["category"], "automatic_renewal")

    def test_negative_control_and_unclassified_text_stay_visible(self):
        result = score({"expected": []}, {"top_cross_contract_risks": "Unfamiliar collateral risk."})
        self.assertEqual(result["false_positives"], [])
        self.assertEqual(result["unclassified"], ["Unfamiliar collateral risk."])


if __name__ == "__main__":
    unittest.main()
