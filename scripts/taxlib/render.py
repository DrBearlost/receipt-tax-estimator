"""把计算结果渲染成给用户看的文本（中文、中性、科普语气）。"""

from .money import pct, to_decimal

CONFIDENCE_LABEL = {"high": u"高", "medium": u"中", "low": u"低"}
ALT_LABEL = {
    "general_taxpayer": u"法定税率",
    "small_scale_reduced": u"1% 征收率",
    "small_scale_3": u"3% 征收率",
}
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


def _share(value):
    """占比展示：极小但不为零时写「<0.1%」，不四舍五入成 0.0%。"""
    if value in (None, ""):
        return u"—"
    v = to_decimal(value)
    text = pct(v)
    if v > 0 and text == u"0.0%":
        return u"<0.1%"
    return text


def _basis(result):
    return ((result.get("estimate") or {}).get("basis")) or "general_taxpayer"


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
    basis_id = _basis(result)
    for line in result["lines"]:
        rate_text = _rate_text(line, basis_id)
        detail = (line.get("scenarios") or {}).get(basis_id) or {}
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
    point = result.get("estimate") or {}
    out.append(u"| | **合计** | **%s** | | **%s** | |" % (result["payable_incl"], point.get("value")))
    out.append(u"")

    out.append(
        u"**这单预估含增值税 %s 元，占实付金额 %s。**"
        % (point.get("value"), _share(point.get("share")))
    )
    out.append(u"")
    line = u"估算口径：%s。" % (point.get("basis_label") or u"按法定税率")
    alternatives = [item for item in (point.get("alternatives") or []) if not point.get("single_point")]
    if alternatives:
        alt_text = u"，".join(
            u"%s下约 %s 元" % (ALT_LABEL.get(item["id"], item["label"]), item["value"])
            for item in alternatives
        )
        lead = u"若实为小规模纳税人：" if point.get("basis") == "general_taxpayer" else u"其他口径："
        line = line + u"商家纳税人身份小票上看不出来，" + lead + alt_text + u"。"
    out.append(line)
    if point.get("single_point"):
        out.append(u"票面已印税率，直接采信，无身份差异。")
    out.append(u"")

    sides = result.get("sides") or {}
    platform_tax = (sides.get("platform") or {}).get("tax_total")
    if platform_tax not in (None, "0.00"):
        out.append(
            u"其中：商家侧 %s 元，平台侧 %s 元（配送费按收派服务计税，纳税人是配送方，不是商家）。"
            % ((sides.get("merchant") or {}).get("tax_total"), platform_tax)
        )
        out.append(u"")

    if show_scenarios and not point.get("single_point"):
        out.append(u"三种身份对照：")
        for scenario in result["scenarios"]:
            note = u"（%s）" % u"；".join(scenario["notes"]) if scenario["notes"] else u""
            marker = u" ← 上表按此口径" if scenario["id"] == point.get("basis") else u""
            out.append(
                u"- %s：%s 元（占 %s）%s%s"
                % (scenario["label"], scenario["tax_total"], _share(scenario["share"]), note, marker)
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
            u"**未计入预估**：第 %s 行共 %s 元商品的税率无法确定，已单列，没有摊进上面的数字。"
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
                _share(scenario["share"]),
                scenario["lines_counted"],
                u"；".join(scenario["notes"]) or u"—",
            )
        )
    return u"\n".join(out)
