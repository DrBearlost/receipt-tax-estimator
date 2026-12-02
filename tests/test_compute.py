# -*- coding: utf-8 -*-
import copy
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from taxlib.compute import estimate  # noqa: E402
from taxlib.render import render_markdown  # noqa: E402
from taxlib.rules import load_rules  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")


def load(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


class TestFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def _run(self, receipt_id):
        receipt = load(receipt_id + ".json")
        expected = load(receipt_id + ".expected.json")
        result = estimate(receipt, self.rules, as_of=expected["as_of"])
        return result, expected

    def test_fixtures_match_hand_calc(self):
        receipt_ids = sorted(
            os.path.splitext(name)[0]
            for name in os.listdir(FIXTURES)
            if name.startswith("fx-") and name.endswith(".json") and ".expected." not in name
        )
        self.assertTrue(receipt_ids)
        for receipt_id in receipt_ids:
            with self.subTest(receipt_id=receipt_id):
                result, expected = self._run(receipt_id)
                self.assertEqual(result["payable_incl"], expected["payable_incl"])
                totals = dict((item["id"], item["tax_total"]) for item in result["scenarios"])
                self.assertEqual(totals, expected["scenarios"])
                self.assertEqual(result["tax_range"]["low"], expected["tax_range"]["low"])
                self.assertEqual(result["tax_range"]["high"], expected["tax_range"]["high"])
                self.assertEqual(result["tax_range"]["single"], expected["tax_range"]["single"])
                self.assertEqual(result["unresolved"]["amount_incl"], expected["unresolved"]["amount_incl"])
                self.assertEqual(result["unresolved"]["line_nos"], expected["unresolved"]["line_nos"])
                self.assertEqual(result["exempt"]["amount_incl"], expected["exempt_amount_incl"])
                self.assertTrue(result["reconciliation"]["reconciled"])

                if "sides" in expected:
                    self.assertEqual(result["sides"]["merchant"]["tax_total"], expected["sides"]["merchant"])
                    self.assertEqual(result["sides"]["platform"]["tax_total"], expected["sides"]["platform"])

                by_no = dict((line["line_no"], line) for line in result["lines"])
                for line_no, want in expected["lines"].items():
                    line = by_no[int(line_no)]
                    self.assertEqual(line["kind"], want["kind"], msg="line %s kind" % line_no)
                    self.assertEqual(line["taxable_base_incl"], want["taxable_base_incl"],
                                     msg="line %s base" % line_no)
                    detail = line["scenarios"]["general_taxpayer"]
                    self.assertEqual(detail["rate"], want["rate_general"], msg="line %s rate" % line_no)
                    self.assertEqual(detail["tax"], want["tax_general"], msg="line %s tax" % line_no)

    def test_unresolved_lines_are_excluded_from_range(self):
        result, _ = self._run("fx-006")
        for line in result["lines"]:
            if line["kind"] in ("uncertain", "unknown"):
                for detail in line["scenarios"].values():
                    self.assertIsNone(detail["tax"])
                    self.assertIsNone(detail["rate"])
        # 37.00 元若按 13% 计入，上限会从 0.35 变成 4.61
        self.assertEqual(result["tax_range"]["high"], "0.35")
        self.assertEqual(result["unresolved"]["amount_incl"], "37.00")
        self.assertFalse(result["unresolved"]["included_in_range"])

    def test_point_estimate_matches_basis_scenario(self):
        for receipt_id in ("fx-001", "fx-004", "fx-005", "fx-006"):
            with self.subTest(receipt_id=receipt_id):
                result, expected = self._run(receipt_id)
                point = result["estimate"]
                self.assertEqual(point["basis"], "general_taxpayer")
                self.assertEqual(point["value"], expected["scenarios"]["general_taxpayer"])
                self.assertEqual(point["single_point"], expected["tax_range"]["single"])
                # 三个情景仍完整保留，供核对
                self.assertEqual(len(result["scenarios"]), 3)

    def test_point_estimate_basis_can_be_overridden(self):
        receipt = load("fx-001.json")
        result = estimate(receipt, self.rules, as_of="2026-11-18", basis="small_scale_3")
        self.assertEqual(result["estimate"]["basis"], "small_scale_3")
        self.assertEqual(result["estimate"]["value"], "1.82")
        # 表格列随口径切换
        from taxlib.render import render_markdown
        text = render_markdown(result)
        self.assertIn(u"1.82", text)
        self.assertIn(u"其他口径", text)

    def test_order_screenshot_synthesizes_fee_lines(self):
        result, _ = self._run("fx-007")
        self.assertEqual(result["source_type"], "order_screenshot")
        fees = dict((l["line_no"], l) for l in result["lines"] if l["inference"] == "fee")
        self.assertEqual(sorted(fees), [4, 5])
        self.assertEqual(fees[4]["category"], "dining.packaging")
        self.assertEqual(fees[5]["category"], "dining.delivery")
        # 配送费归平台侧，不计入商家侧
        self.assertEqual(result["sides"]["platform"]["lines"], [5])
        self.assertNotIn(5, result["sides"]["merchant"]["lines"])

    def test_folded_items_become_unresolved_residual(self):
        result, _ = self._run("fx-008")
        residual = [l for l in result["lines"] if l["kind"] == "unknown"]
        self.assertEqual(len(residual), 1)
        self.assertEqual(residual[0]["taxable_base_incl"], "9.90")
        self.assertEqual(result["unresolved"]["amount_incl"], "9.90")
        self.assertTrue(any(u"未展开" in w for w in result["warnings"]))
        self.assertTrue(result["reconciliation"]["reconciled"])

    def test_order_discounts_do_not_shrink_tax_base_by_default(self):
        # 默认按折前商品金额计税（平台补贴属"间接收取的全部价款"）
        result, _ = self._run("fx-008")
        by_no = dict((l["line_no"], l) for l in result["lines"])
        self.assertEqual(by_no[1]["taxable_base_incl"], "93.60")
        self.assertEqual(by_no[1]["allocated_discount_incl"], "0.00")
        self.assertEqual(result["reconciliation"]["order_discount_incl"], "-43.50")

    def test_goods_packaging_is_13_percent(self):
        result, _ = self._run("fx-008")
        fee = [l for l in result["lines"] if l["category"] == "goods.packaging"][0]
        self.assertEqual(fee["scenarios"]["general_taxpayer"]["rate"], "0.13")

    def test_all_lines_determined_when_rules_are_confirmed(self):
        # v2026.12.3 把液体乳、打包费确认后，fx-001 不再有未判定行
        result, _ = self._run("fx-001")
        self.assertEqual(result["unresolved"]["amount_incl"], "0.00")
        self.assertFalse([l for l in result["lines"] if l["kind"] in ("uncertain", "unknown")])

    def test_printed_rate_overrides_pending_rule(self):
        result, _ = self._run("fx-003")
        self.assertEqual(result["tax_range"]["single"], True)
        self.assertEqual(result["unresolved"]["amount_incl"], "0.00")
        self.assertEqual(result["lines"][1]["kind"], "printed")


class TestPolicyDates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def test_expired_exemption_degrades_to_uncertain(self):
        receipt = load("fx-001.json")
        result = estimate(receipt, self.rules, as_of="2028-01-01")
        by_no = dict((line["line_no"], line) for line in result["lines"])
        # 蔬菜、鲜活肉蛋的免税结论有效期到 2027-12-31
        self.assertEqual(by_no[2]["kind"], "uncertain")
        self.assertEqual(by_no[3]["kind"], "uncertain")
        self.assertIn(u"有效期", by_no[2]["reason"])

    def test_reduced_rate_falls_back_after_expiry(self):
        receipt = load("fx-001.json")
        result = estimate(receipt, self.rules, as_of="2028-01-01")
        totals = dict((item["id"], item["tax_total"]) for item in result["scenarios"])
        self.assertEqual(totals["small_scale_reduced"], totals["small_scale_3"])
        notes = dict((item["id"], item["notes"]) for item in result["scenarios"])
        self.assertTrue(notes["small_scale_reduced"])

    def test_review_due_warning(self):
        receipt = load("fx-001.json")
        result = estimate(receipt, self.rules, as_of="2028-01-01")
        self.assertTrue(any(u"复核" in item for item in result["warnings"]))


class TestRobustness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def test_empty_lines_raise(self):
        with self.assertRaises(ValueError):
            estimate({"receipt": {"id": "x"}, "lines": []}, self.rules)

    def test_reconciliation_mismatch_is_reported(self):
        receipt = load("fx-002.json")
        broken = copy.deepcopy(receipt)
        broken["receipt"]["printed"]["payable_incl"] = "50.00"
        result = estimate(broken, self.rules, as_of="2026-11-20")
        self.assertFalse(result["reconciliation"]["reconciled"])
        self.assertTrue(result["warnings"])

    def test_render_markdown_contains_key_phrases(self):
        receipt = load("fx-006.json")
        result = estimate(receipt, self.rules, as_of="2026-11-22")
        text = render_markdown(result)
        self.assertIn(u"这单预估含增值税", text)
        self.assertIn(u"估算口径", text)
        self.assertIn(u"不确定", text)
        self.assertIn(u"索要发票", text)
        self.assertNotIn(u"抱歉", text)


if __name__ == "__main__":
    unittest.main()
