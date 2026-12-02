"""三情景计算、整单校验与提示汇总。

三情景（身份是整单属性，不能逐行取极值）：
- general_taxpayer：按法定税率；
- small_scale_reduced：按小规模减按 1%（2027-12-31 前）；
- small_scale_3：按小规模 3% 征收率。

未判定税率的行不进入任何情景，金额单独汇总在 unresolved 里，与区间并列输出。
"""

from datetime import date
from decimal import Decimal

from .match import Matcher
from .money import ZERO, allocate, fmt, fmt_ratio, quantize, split_tax, to_decimal
from .rules import parse_date, resolve_rate

PRINTED = "printed"
DETERMINED = "determined"
UNCERTAIN = "uncertain"
UNKNOWN = "unknown"


def _scenario_totals(lines, rules, as_of):
    results = []
    for scenario in rules.scenarios:
        field = scenario["rate_field"]
        total = ZERO
        detail = {}
        fallbacks = set()
        counted = 0
        for line in lines:
            if line["kind"] in (UNCERTAIN, UNKNOWN):
                continue
            base = line["taxable_base_incl"]
            rate = None
            tax = ZERO
            net = base
            if line["kind"] == PRINTED:
                rate = to_decimal(line["printed_rate"])
                if line["printed_tax"] is None:
                    net, tax = split_tax(base, rate)
                else:
                    tax = line["printed_tax"]
                    net = base - tax
            else:
                category = line["category"]
                if category.exempt:
                    rate = None
                else:
                    rate, state, note = resolve_rate(category, field, as_of)
                    if state == "unavailable":
                        rate, _, _ = resolve_rate(category, "small_scale_rate", as_of)
                        if note:
                            fallbacks.add(note)
                    if rate is None:
                        continue
                    net, tax = split_tax(base, rate)
            detail[line["line_no"]] = {
                "rate": None if rate is None else fmt(rate),
                "net": fmt(net),
                "tax": fmt(tax),
            }
            total = total + tax
            counted += 1
        results.append(
            {
                "id": scenario["id"],
                "label": scenario["label"],
                "tax_total": quantize(total),
                "lines_counted": counted,
                "notes": sorted(fallbacks),
                "detail": detail,
            }
        )
    return results


def estimate(receipt, rules, as_of=None, basis=None):
    captured = receipt.get("receipt") or {}
    lines_raw = receipt.get("lines") or []
    if not lines_raw:
        raise ValueError("小票没有任何商品行")

    merchant = captured.get("merchant") or {}
    merchant_type = merchant.get("type_guess")
    as_of_date = parse_date(as_of) or parse_date(captured.get("captured_on")) or date.today()
    matcher = Matcher(rules)
    order = receipt.get("order") or {}

    warnings = []
    lines = []

    def _fee_line(line_no, name, amount, category_id):
        return {
            "line_no": line_no,
            "name_raw": name,
            "unit": None,
            "amount_incl": amount,
            "category_hint": category_id,
        }

    order_rows = []
    if order:
        next_no = 1 + max([raw.get("line_no") or index for index, raw in enumerate(lines_raw, 1)] or [0])
        packaging = order.get("packaging_incl")
        if packaging not in (None, "", "0.00"):
            target = "dining.packaging" if merchant_type == "restaurant" else "goods.packaging"
            order_rows.append(_fee_line(next_no, u"包装费", packaging, target))
            next_no += 1
        delivery = order.get("delivery_incl")
        if delivery not in (None, "", "0.00"):
            order_rows.append(_fee_line(next_no, u"配送费", delivery, "dining.delivery"))
            next_no += 1
    lines_raw = list(lines_raw) + order_rows
    for index, raw in enumerate(lines_raw, 1):
        line_no = raw.get("line_no") or index
        amount = quantize(raw.get("amount_incl"))
        printed_rate = raw.get("printed_rate")
        printed_tax = raw.get("printed_tax")
        hint = raw.get("category_hint")
        if hint and hint in rules.by_id:
            category = rules.by_id[hint]
            info = {
                "kind": DETERMINED,
                "category": category,
                "candidates": [category],
                "confidence": "medium",
                "reason": u"按收费项目直接归类（%s）" % category.label,
                "inference": "fee" if raw.get("unit") is None else "manual",
                "matched_token": None,
                "normalized": raw.get("name_raw"),
            }
        elif printed_rate is not None:
            info = {
                "kind": PRINTED,
                "category": None,
                "candidates": [],
                "confidence": "high",
                "reason": u"票面已印税率，直接采信",
                "inference": None,
                "matched_token": None,
            }
        else:
            info = matcher.match(raw.get("name_raw"), merchant_type, raw.get("unit"))

        category = info["category"]
        if info["kind"] == DETERMINED and category is not None:
            _, state, note = resolve_rate(category, "general_rate", as_of_date)
            if state == "expired":
                info = dict(info)
                info["kind"] = UNCERTAIN
                info["confidence"] = "low"
                info["reason"] = note

        lines.append(
            {
                "line_no": line_no,
                "name_raw": raw.get("name_raw"),
                "normalized": info.get("normalized"),
                "kind": info["kind"],
                "category": category,
                "category_id": category.id if category else None,
                "label": category.label if category else None,
                "candidates": info.get("candidates") or [],
                "matched_token": info.get("matched_token"),
                "confidence": info["confidence"],
                "reason": info.get("reason"),
                "inference": info.get("inference"),
                "amount_incl": amount,
                "printed_rate": printed_rate,
                "printed_tax": None if printed_tax is None else quantize(printed_tax),
                "exempt": bool(category.exempt) if category else False,
                "allocated_discount_incl": ZERO,
                "taxable_base_incl": amount,
            }
        )

    subtotal = order.get("items_subtotal_incl")
    if subtotal not in (None, "") and not order.get("line_items_complete", True):
        goods_sum = sum(
            (line["amount_incl"] for line in lines if line.get("inference") != "fee"), ZERO
        )
        residual = quantize(subtotal) - goods_sum
        if residual > Decimal("0.009"):
            warnings.append(
                u"商品明细未展开：商品总额 %s 元，可逐项核对 %s 元，差额 %s 元按「未展开商品」单列。"
                % (fmt(quantize(subtotal)), fmt(goods_sum), fmt(residual))
            )
            lines.append(
                {
                    "line_no": max(line["line_no"] for line in lines) + 1,
                    "name_raw": u"未展开商品（截图折叠）",
                    "normalized": None,
                    "kind": UNKNOWN,
                    "category": None,
                    "category_id": None,
                    "label": None,
                    "candidates": [],
                    "matched_token": None,
                    "confidence": "low",
                    "reason": u"订单截图把商品折叠成「共 N 件」，这一行无法逐项判定",
                    "inference": None,
                    "amount_incl": residual,
                    "printed_rate": None,
                    "printed_tax": None,
                    "exempt": False,
                    "allocated_discount_incl": ZERO,
                    "taxable_base_incl": residual,
                }
            )

    discounts = receipt.get("whole_order_discounts") or []
    total_discount = sum((quantize(item.get("amount_incl")) for item in discounts), ZERO)
    if total_discount != 0:
        parts = allocate(total_discount, [line["amount_incl"] for line in lines])
        for line, part in zip(lines, parts):
            line["allocated_discount_incl"] = part
            line["taxable_base_incl"] = line["amount_incl"] + part
            if line["taxable_base_incl"] < 0:
                warnings.append(
                    u"第 %s 行分摊折扣后金额为负，已按 0 计" % line["line_no"]
                )
                line["taxable_base_incl"] = ZERO

    scenarios = _scenario_totals(lines, rules, as_of_date)

    payable_raw = (captured.get("printed") or {}).get("payable_incl")
    payable = None if payable_raw in (None, "") else quantize(payable_raw)
    if payable is None:
        payable = sum((line["taxable_base_incl"] for line in lines), ZERO)

    for scenario in scenarios:
        share = (scenario["tax_total"] / payable) if payable else ZERO
        scenario["share"] = fmt_ratio(share)

    def _sides_for(scenario):
        totals = {"merchant": ZERO, "platform": ZERO, "merchant_lines": [], "platform_lines": []}
        for line in lines:
            entry = scenario["detail"].get(line["line_no"])
            if entry is None:
                continue
            side = "platform" if (line["category"] is not None and getattr(line["category"], "side", "merchant") == "platform") else "merchant"
            totals[side] = totals[side] + to_decimal(entry["tax"])
            totals[side + "_lines"].append(line["line_no"])
        return {
            "merchant": {"tax_total": fmt(totals["merchant"]), "lines": totals["merchant_lines"]},
            "platform": {"tax_total": fmt(totals["platform"]), "lines": totals["platform_lines"]},
        }

    point_config = rules.raw.get("point_estimate") or {}
    basis_id = basis or point_config.get("default_scenario") or "general_taxpayer"
    by_id = dict((item["id"], item) for item in scenarios)
    chosen = by_id.get(basis_id)
    if chosen is None:
        chosen = by_id.get("general_taxpayer") or scenarios[0]
    point = {
        "value": fmt(chosen["tax_total"]),
        "share": chosen["share"],
        "basis": chosen["id"],
        "basis_label": chosen["label"],
        "single_point": False,
        "reason": point_config.get("caveat"),
    }

    rankable = [item for item in scenarios if item["lines_counted"] > 0]
    if not rankable:
        rankable = scenarios
    low = min(rankable, key=lambda item: item["tax_total"])
    high = max(rankable, key=lambda item: item["tax_total"])
    single = low["tax_total"] == high["tax_total"]
    point["single_point"] = single
    point["alternatives"] = [
        {"id": item["id"], "label": item["label"], "value": fmt(item["tax_total"])}
        for item in scenarios
        if item["id"] != point["basis"]
    ]

    unresolved_lines = [line for line in lines if line["kind"] in (UNCERTAIN, UNKNOWN)]
    unresolved_amount = sum((line["taxable_base_incl"] for line in unresolved_lines), ZERO)

    notices = []
    exempt_lines = [
        line for line in lines if line["exempt"] and line["kind"] in (DETERMINED, PRINTED)
    ]
    exempt_amount = sum((line["taxable_base_incl"] for line in exempt_lines), ZERO)
    if exempt_lines:
        notices.append(
            {
                "code": "EXEMPT_PRESENT",
                "text": u"本单有 %s 元商品属流通环节免税（%s），这部分不含增值税。"
                % (
                    fmt(exempt_amount),
                    u"、".join(sorted(set(line["label"].split(u"（")[0] for line in exempt_lines))),
                ),
                "line_nos": [line["line_no"] for line in exempt_lines],
            }
        )

    seen_excise = set()
    for line in lines:
        category = line["category"]
        if category is None or not category.excise.get("applies"):
            continue
        if category.id in seen_excise:
            continue
        seen_excise.add(category.id)
        notices.append(
            {
                "code": "EXCISE_HINT",
                "text": category.excise.get("hint") or u"该商品另含消费税，无法从零售价反推。",
                "line_nos": [
                    other["line_no"] for other in lines
                    if other["category"] is not None and other["category"].id == category.id
                ],
            }
        )

    optional_excise = []
    for line in lines:
        category = line["category"]
        if category is None or not category.excise.get("applies"):
            continue
        if not category.excise.get("retail_recoverable") or not category.excise.get("rate_verified"):
            continue
        detail = scenarios[0]["detail"].get(line["line_no"])
        if not detail or detail["net"] is None:
            continue
        amount = quantize(to_decimal(detail["net"]) * to_decimal(category.excise["rate"]))
        optional_excise.append(
            {
                "line_no": line["line_no"],
                "label": category.label,
                "rate": category.excise["rate"],
                "amount": fmt(amount),
                "basis": u"零售环节从价计征，计税依据为不含增值税销售额",
            }
        )

    footer_total = sum(
        (quantize(item.get("amount_incl")) for item in (captured.get("footer_rows") or [])), ZERO
    )
    order_discount_total = sum(
        (quantize(item.get("amount_incl")) for item in (order.get("discounts") or [])), ZERO
    )
    payment_discount = order.get("payment_discount_incl")
    if payment_discount not in (None, ""):
        order_discount_total = order_discount_total + quantize(payment_discount)
    line_total = sum((line["amount_incl"] for line in lines), ZERO)
    computed_total = line_total + total_discount + footer_total + order_discount_total
    tolerance = max(Decimal("0.01"), Decimal("0.01") * len(lines))
    difference = computed_total - payable
    reconciled = abs(difference) <= tolerance
    if not reconciled:
        warnings.append(
            u"行金额合计 %s 元与实付 %s 元相差 %s 元，超出容差 %s，结果把握度降低。"
            % (fmt(computed_total), fmt(payable), fmt(difference), fmt(tolerance))
        )
    if (captured.get("extraction") or {}).get("overall") == "low":
        warnings.append(u"小票识别把握度低：%s" % u"；".join((captured.get("extraction") or {}).get("notes") or [u"未说明原因"]))
    due = parse_date(rules.next_review_due)
    if due and as_of_date > due:
        warnings.append(u"规则表复核期（%s）已过，请复核税率依据后再使用。" % rules.next_review_due)

    sides = _sides_for(chosen)

    return {
        "receipt_id": captured.get("id"),
        "as_of": as_of_date.isoformat(),
        "rules_version": rules.version,
        "currency": receipt.get("currency") or "CNY",
        "merchant": merchant,
        "payable_incl": fmt(payable),
        "estimate": point,
        "source_type": receipt.get("source_type") or "paper_receipt",
        "sides": sides,
        "order": order or None,
        "tax_range": {
            "low": fmt(low["tax_total"]),
            "high": fmt(high["tax_total"]),
            "low_scenario": low["id"],
            "high_scenario": high["id"],
            "single": single,
            "share_low": low["share"],
            "share_high": high["share"],
        },
        "scenarios": [
            {
                "id": item["id"],
                "label": item["label"],
                "tax_total": fmt(item["tax_total"]),
                "share": item["share"],
                "lines_counted": item["lines_counted"],
                "notes": item["notes"],
            }
            for item in scenarios
        ],
        "assumption": rules.assumption_note,
        "unresolved": {
            "amount_incl": fmt(unresolved_amount),
            "line_nos": [line["line_no"] for line in unresolved_lines],
            "included_in_range": False,
        },
        "lines": [_render_line(line, scenarios) for line in lines],
        "exempt": {"amount_incl": fmt(exempt_amount), "line_nos": [line["line_no"] for line in exempt_lines]},
        "optional_excise": optional_excise,
        "notices": notices,
        "warnings": warnings,
        "reconciliation": {
            "line_total_incl": fmt(line_total),
            "discount_incl": fmt(total_discount),
            "order_discount_incl": fmt(order_discount_total),
            "footer_incl": fmt(footer_total),
            "computed_total_incl": fmt(computed_total),
            "payable_incl": fmt(payable),
            "difference_incl": fmt(difference),
            "tolerance_incl": fmt(tolerance),
            "reconciled": reconciled,
        },
    }


def _render_line(line, scenarios):
    detail = {}
    for scenario in scenarios:
        entry = scenario["detail"].get(line["line_no"])
        if entry is None:
            detail[scenario["id"]] = {"rate": None, "net": None, "tax": None}
        else:
            detail[scenario["id"]] = entry
    return {
        "line_no": line["line_no"],
        "name_raw": line["name_raw"],
        "normalized": line["normalized"],
        "kind": line["kind"],
        "category": line["category_id"],
        "label": line["label"],
        "candidates": [item.id for item in line["candidates"]],
        "matched_token": line["matched_token"],
        "confidence": line["confidence"],
        "reason": line["reason"],
        "inference": line["inference"],
        "exempt": line["exempt"],
        "amount_incl": fmt(line["amount_incl"]),
        "allocated_discount_incl": fmt(line["allocated_discount_incl"]),
        "taxable_base_incl": fmt(line["taxable_base_incl"]),
        "printed_rate": line["printed_rate"],
        "printed_tax": None if line["printed_tax"] is None else fmt(line["printed_tax"]),
        "scenarios": detail,
    }
