# -*- coding: utf-8 -*-
import os
import sys
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from taxlib.money import allocate, fmt, pct, quantize, split_tax, to_decimal  # noqa: E402


class TestMoney(unittest.TestCase):
    def test_split_tax_matches_hand_calc(self):
        net, tax = split_tax("113.00", "0.13")
        self.assertEqual(fmt(net), "100.00")
        self.assertEqual(fmt(tax), "13.00")

    def test_split_tax_is_closed(self):
        for amount, rate in [
            ("113.00", "0.13"),
            ("100.00", "0.13"),
            ("3.50", "0.09"),
            ("0.01", "0.06"),
            ("99999.99", "0.13"),
        ]:
            net, tax = split_tax(amount, rate)
            self.assertEqual(net + tax, quantize(amount), msg="%s @ %s" % (amount, rate))

    def test_round_half_up_not_bankers(self):
        self.assertEqual(fmt(quantize("0.005")), "0.01")
        self.assertEqual(fmt(quantize("0.015")), "0.02")
        self.assertEqual(fmt(quantize("2.675")), "2.68")

    def test_zero_has_no_negative_sign(self):
        self.assertEqual(fmt(Decimal("-0.00")), "0.00")
        self.assertEqual(fmt("0"), "0.00")

    def test_float_is_rejected(self):
        with self.assertRaises(TypeError):
            to_decimal(3.5)

    def test_allocate_matches_hand_calc(self):
        parts = allocate("-10.00", ["3.50", "3.69", "12.80", "65.00", "2.00"])
        self.assertEqual([fmt(p) for p in parts], ["-0.40", "-0.42", "-1.47", "-7.48", "-0.23"])
        self.assertEqual(sum(parts, Decimal("0.00")), Decimal("-10.00"))

    def test_allocate_remainder_goes_to_biggest(self):
        parts = allocate("-1.00", ["1.00", "1.00", "1.00"])
        self.assertEqual([fmt(p) for p in parts], ["-0.34", "-0.33", "-0.33"])
        self.assertEqual(sum(parts, Decimal("0.00")), Decimal("-1.00"))

    def test_pct(self):
        self.assertEqual(pct(Decimal("0.11504")), "11.5%")
        self.assertEqual(pct(Decimal("0.13"), 0), "13%")


if __name__ == "__main__":
    unittest.main()
