"""把计算结果渲染成给用户看的文本（中文、中性、科普语气）。"""

from .money import pct, to_decimal

CONFIDENCE_LABEL = {"high": u"高", "medium": u"中", "low": u"低"}
KIND_LABEL = {
    "printed": u"票面直读",
    "determined": u"已判定",
    "uncertain": u"不确定",
    "unknown": u"不确定",
}


def _rate_text(line, scenario_id):
    detail = (line.get("scenarios") or {}).get(scenario_id) or {}
    if line["kind"] in ("uncertain", "unknown"):
        return u"不确定"
    if line.get("exempt"):
        return u"免税"
    rate = detail.get("rate")
    if rate is None:
        return u"—"
    return u"%s%%" % pct(to_decimal(rate), 0).rstrip("%")


def render_markdown(result, show_scenarios=True):
    out = []
    merchant = result.get("merchant") or {}
    title = merchant.get("name_raw") or u"未识别商家"
    out.append(u"## 这单里含多少税（估算）")
    out.append(u"")
    out.append(
        u"商家：%s ｜ 票据日期：%s ｜ 实付：%s 元 ｜ 规则表：v%s"
        % (title, result["as_of"], result["payable_incl"], result["rules_version"])
    )
    out.append(u"")
    out.append(u"| # | 商品 | 含税金额 | 估算税率 | 估算税额 | 把握 |")
    out.append(u"|---:|---|---:|---:|---:|---|")
    for line in result["lines"]:
        rate_text = _rate_text(line, "general_taxpayer")
        detail = (line.get("scenarios") or {}).get("general_taxpayer") or {}
        tax_text = detail.get("tax")
        if line["kind"] in ("uncertain", "unknown"):
            tax_text = u"—"
        mark = u""
        if line.get("inference") in ("merchant_type", "unit"):
            mark = u"（推定）"
        elif line["kind"] in ("uncertain", "unknown"):
            mark = u"（不确定）"
        out.append(
            u"| %s | %s%s | %s | %s | %s | %s |"
            % (
                line["line_no"],
                line["name_raw"],
                mark,
                line["taxable_base_incl"],
                rate_text,
                tax_text if tax_text is not None else u"—",
                CONFIDENCE_LABEL.get(line["confidence"], line["confidence"]),
            )
        )
    high = (result["tax_range"] or {}).get("high")
    out.append(u"| | **合计** | **%s** | | **%s** | |" % (result["payable_incl"], high))
    out.append(u"")

    range_info = result["tax_range"]
    if range_info.get("single"):
        out.append(
            u"**整单税额：%s 元，占实付金额 %s。**（票面已印税率，无需区间）"
            % (range_info["high"], pct(to_decimal(range_info["share_high"])))
        )
    else:
        out.append(
            u"**整单税额区间：%s – %s 元，占实付金额 %s – %s。**"
            % (
                range_info["low"],
                range_info["high"],
                pct(to_decimal(range_info["share_low"])),
                pct(to_decimal(range_info["share_high"])),
            )
        )
    if show_scenarios and not range_info.get("single"):
        for scenario in result["scenarios"]:
            note = u"（%s）" % u"；".join(scenario["notes"]) if scenario["notes"] else u""
            marker = u" ← 通常对应的数字" if scenario["id"] == "general_taxpayer" else u""
            out.append(
                u"- %s：%s 元（占 %s）%s%s"
                % (scenario["label"], scenario["tax_total"], pct(to_decimal(scenario["share"])), note, marker)
            )
    out.append(u"")

    reconciliation = result.get("reconciliation") or {}
    if reconciliation.get("discount_incl") not in (None, "0.00"):
        out.append(
            u"注：整单折扣 %s 元已按各行金额比例分摊进上表的「含税金额」列，所以行金额与票面行金额可能不同。"
            % reconciliation["discount_incl"]
        )
        out.append(u"")

    unresolved = result.get("unresolved") or {}
    if unresolved.get("line_nos"):
        out.append(
            u"**未计入区间**：第 %s 行共 %s 元商品的税率无法确定，已单列，未摊进上面的区间。"
            % (u"、".join(str(n) for n in unresolved["line_nos"]), unresolved["amount_incl"])
        )
        out.append(u"")

    low_conf = [line for line in result["lines"] if line["kind"] in ("uncertain", "unknown")]
    if low_conf:
        out.append(u"**为什么有些行是「不确定」**")
        for line in low_conf:
            out.append(
                u"- 第 %s 行「%s」：%s"
                % (line["line_no"], line["name_raw"], line.get("reason") or u"词表未覆盖")
            )
        out.append(u"")

    if result.get("notices"):
        out.append(u"**提示**")
        for notice in result["notices"]:
            if notice["code"] == "EXEMPT_PRESENT":
                out.append(u"- %s" % notice["text"])
            else:
                lines_text = u"第 %s 行" % u"、".join(str(n) for n in notice["line_nos"])
                out.append(u"- %s：%s" % (lines_text, notice["text"]))
        out.append(u"")

    if result.get("assumption"):
        out.append(u"**计算前提**：%s" % result["assumption"])
        out.append(u"")

    if result.get("warnings"):
        out.append(u"**需要注意**")
        for warning in result["warnings"]:
            out.append(u"- %s" % warning)
        out.append(u"")

    out.append(
        u"**说明**：以上为估算，不代表商家实际缴纳的税额。想要准确数字，可向商家索要发票，"
        u"发票上会列明适用税率与税额。"
    )
    return u"\n".join(out)


def render_scenarios_table(result):
    out = [u"| 情景 | 税额 | 占实付 | 已计入行数 | 备注 |", u"|---|---:|---:|---:|---|"]
    for scenario in result["scenarios"]:
        out.append(
            u"| %s | %s | %s | %s | %s |"
            % (
                scenario["label"],
                scenario["tax_total"],
                pct(to_decimal(scenario["share"])),
                scenario["lines_counted"],
                u"；".join(scenario["notes"]) or u"—",
            )
        )
    return u"\n".join(out)
