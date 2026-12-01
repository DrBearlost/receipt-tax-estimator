# -*- coding: utf-8 -*-
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from taxlib.match import Matcher, normalize  # noqa: E402
from taxlib.rules import load_rules  # noqa: E402


class TestNormalize(unittest.TestCase):
    def test_strip_spec(self):
        self.assertEqual(normalize("土豆 1.230kg"), u"土豆")
        self.assertEqual(normalize("蒙牛纯奶250"), u"蒙牛纯奶")
        self.assertEqual(normalize("矿泉水550ml"), u"矿泉水")

    def test_does_not_strip_unit_without_number(self):
        # 「软包」是卷烟行话，不能被当成单位剥掉
        self.assertEqual(normalize(u"中华软包"), u"中华软包")

    def test_full_width_and_punct(self):
        self.assertEqual(normalize(u"可乐（瓶）"), u"可乐瓶")
        self.assertEqual(normalize(u"鲜鸡蛋 "), u"鲜鸡蛋")


class TestMatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.matcher = Matcher(cls.rules)

    def match(self, name, merchant_type=None, unit=None):
        return self.matcher.match(name, merchant_type, unit)

    def test_uncertain_when_rule_is_draft(self):
        result = self.match(u"蒙牛纯奶250")
        self.assertEqual(result["kind"], "uncertain")
        self.assertIn("food.dairy.liquid_milk", [c.id for c in result["candidates"]])
        self.assertTrue(result["reason"])

    def test_exempt_vegetable(self):
        result = self.match(u"土豆 1.230kg")
        self.assertEqual(result["kind"], "determined")
        self.assertEqual(result["category"].id, "food.fresh.vegetable")
        self.assertTrue(result["category"].exempt)

    def test_exempt_egg(self):
        result = self.match(u"鲜鸡蛋")
        self.assertEqual(result["kind"], "determined")
        self.assertEqual(result["category"].id, "food.fresh.meat_egg")
        self.assertTrue(result["category"].exempt)

    def test_longest_token_wins(self):
        # 花生油(3) 应压过 花生(2)
        result = self.match(u"花生油")
        self.assertEqual(result["category"].id, "food.edible_oil")

    def test_exclude_beats_include(self):
        # 「肉干」命中排除词，不该再算作免税鲜肉
        result = self.match(u"牛肉干")
        self.assertEqual(result["kind"], "determined")
        self.assertEqual(result["category"].id, "food.snack")

    def test_ambiguous_meat_dish_is_uncertain(self):
        result = self.match(u"酱牛肉")
        self.assertEqual(result["kind"], "uncertain")

    def test_beverage(self):
        result = self.match(u"矿泉水550ml")
        self.assertEqual(result["category"].id, "food.beverage.packaged")

    def test_tobacco(self):
        result = self.match(u"中华软包")
        self.assertEqual(result["category"].id, "food.tobacco")

    def test_dining_service(self):
        result = self.match(u"米饭")
        self.assertEqual(result["category"].id, "dining.service")

    def test_unknown_when_nothing_hits(self):
        result = self.match(u"某某神奇卡")
        self.assertEqual(result["kind"], "unknown")
        self.assertIsNone(result["category"])
        self.assertFalse(result["candidates"])

    def test_merchant_fallback_only_for_restaurant(self):
        as_supermarket = self.match(u"招牌小菜", "supermarket")
        self.assertEqual(as_supermarket["kind"], "unknown")
        as_restaurant = self.match(u"招牌小菜", "restaurant")
        self.assertEqual(as_restaurant["kind"], "determined")
        self.assertEqual(as_restaurant["inference"], "merchant_type")
        self.assertEqual(as_restaurant["category"].id, "dining.service")

    def test_unit_evidence_beats_goods_keyword(self):
        # 餐厅的一碗米饭是餐饮服务，不是 9% 的农产品
        result = self.match(u"特等五常大米", "restaurant", u"碗")
        self.assertEqual(result["category"].id, "dining.service")
        self.assertEqual(result["inference"], "unit")

    def test_unit_evidence_ignored_for_packaged_goods(self):
        # 瓶装/盒装标识出现时，单位不再作为餐饮服务的证据
        result = self.match(u"五常大米", "restaurant", u"份" )
        self.assertEqual(result["category"].id, "dining.service")
        packaged = self.match(u"五常大米礼盒装", "restaurant", u"份")
        self.assertNotEqual(packaged["category"].id, "dining.service")

    def test_unit_evidence_only_for_restaurant(self):
        result = self.match(u"特等五常大米", "supermarket", u"碗")
        self.assertEqual(result["category"].id, "food.grain")

    def test_unit_evidence_does_not_override_dining_keyword(self):
        result = self.match(u"大厅茶位", "restaurant", u"位")
        self.assertEqual(result["category"].id, "dining.service")
        self.assertIsNone(result["inference"])

    def test_every_category_has_match_tokens(self):
        for category in self.rules.categories:
            self.assertTrue(category.match.get("include_any"), category.id)


if __name__ == "__main__":
    unittest.main()
