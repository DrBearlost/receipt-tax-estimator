#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则表校验器。

任何一条规则缺依据、缺核对日期，或引用了不存在的依据，都算错误（退出码 1）。
默认模式下 draft 条目只提示；加 --strict 时 draft 也算错误（用于发布前把关）。
"""

import argparse
import json
import os
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RULES = os.path.join(os.path.dirname(HERE), "references", "tax-rules.json")

ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
RATE_FIELDS = ("general_rate", "small_scale_rate", "reduced_collection_rate")
STATUSES = ("confirmed", "draft", "pending")
CONFIDENCE = ("high", "medium", "low")


def _iso(value):
    try:
        return date.fromisoformat(str(value))
    except Exception:
        return None


def _rate_ok(value):
    if value is None:
        return True
    try:
        rate = Decimal(str(value))
    except InvalidOperation:
        return False
    return Decimal("0") <= rate <= Decimal("0.30")


def validate(data, strict=False):
    errors = []
    warnings = []

    for key in ("version", "verified_on", "scenarios", "authorities", "categories"):
        if key not in data:
            errors.append(u"缺少顶层字段 %s" % key)

    if _iso(data.get("verified_on")) is None:
        errors.append(u"verified_on 不是合法日期")
    if data.get("next_review_due") and _iso(data.get("next_review_due")) is None:
        errors.append(u"next_review_due 不是合法日期")

    authorities = data.get("authorities") or {}
    for ref, entry in authorities.items():
        if not entry.get("doc"):
            errors.append(u"依据 %s 缺少 doc" % ref)
        if not entry.get("url") and not entry.get("locator"):
            errors.append(u"依据 %s 缺少 url 或 locator（至少给一个可追溯的定位）" % ref)
        url = entry.get("url")
        if url and not str(url).startswith("http"):
            errors.append(u"依据 %s 的 url 不是 http(s) 链接" % ref)

    scenarios = data.get("scenarios") or []
    if not scenarios:
        errors.append(u"没有定义情景")
    primaries = [item for item in scenarios if item.get("primary")]
    if len(primaries) != 1:
        errors.append(u"必须且只能有一个 primary 情景，当前 %d 个" % len(primaries))
    for scenario in scenarios:
        if scenario.get("rate_field") not in RATE_FIELDS:
            errors.append(u"情景 %s 的 rate_field 不合法" % scenario.get("id"))
        if not scenario.get("basis"):
            errors.append(u"情景 %s 缺少依据说明" % scenario.get("id"))

    categories = data.get("categories") or []
    if not categories:
        errors.append(u"没有任何类目")

    seen = set()
    confirmed = 0
    drafts = []
    for index, category in enumerate(categories):
        name = category.get("id") or u"#%d" % index
        if not category.get("id"):
            errors.append(u"%s 缺少 id" % name)
        elif not ID_RE.match(category["id"]):
            warnings.append(u"id %s 不符合 x.y 命名习惯" % category["id"])
        if category.get("id") in seen:
            errors.append(u"id 重复：%s" % category["id"])
        seen.add(category.get("id"))

        if not category.get("label"):
            errors.append(u"%s 缺少 label" % name)

        status = category.get("status")
        if status not in STATUSES:
            errors.append(u"%s 的 status 不合法：%s" % (name, status))
        if status == "confirmed":
            confirmed += 1
        if status in ("draft", "pending"):
            drafts.append(name)

        if _iso(category.get("checked_on")) is None:
            errors.append(u"%s 缺少合法的 checked_on" % name)

        cites = category.get("cites") or []
        if not cites:
            errors.append(u"%s 没有政策依据（cites 为空）" % name)
        for ref in cites:
            if ref not in authorities:
                errors.append(u"%s 引用了不存在的依据 %s" % (name, ref))

        vat = category.get("vat") or {}
        if not vat:
            errors.append(u"%s 缺少 vat 块" % name)
        for field in RATE_FIELDS:
            if not _rate_ok(vat.get(field)):
                errors.append(u"%s 的 %s 不是 0~0.30 的小数：%s" % (name, field, vat.get(field)))
        if vat.get("exempt"):
            if vat.get("general_rate") is not None:
                errors.append(u"%s 标记为免税，却仍给了 general_rate" % name)
            if not vat.get("valid_to"):
                errors.append(u"%s 是免税类目，必须写 valid_to（免税多为阶段性政策）" % name)
        else:
            if vat.get("general_rate") is None:
                errors.append(u"%s 非免税却没有 general_rate" % name)
        for key in ("valid_from", "valid_to", "reduced_collection_valid_to"):
            if vat.get(key) and _iso(vat.get(key)) is None:
                errors.append(u"%s 的 %s 不是合法日期" % (name, key))

        match = category.get("match") or {}
        if not match.get("include_any"):
            errors.append(u"%s 没有任何匹配词" % name)
        for key in ("include_any", "exclude_any", "brands"):
            value = match.get(key)
            if value is None:
                continue
            if not isinstance(value, list):
                errors.append(u"%s 的 match.%s 必须是列表" % (name, key))
            elif any(not isinstance(token, str) for token in value):
                errors.append(u"%s 的 match.%s 含非字符串" % (name, key))

        if category.get("confidence") not in CONFIDENCE:
            errors.append(u"%s 的 confidence 不合法" % name)

        excise = category.get("excise") or {}
        if excise.get("applies"):
            if not excise.get("stage"):
                errors.append(u"%s 涉消费税但没写征收环节" % name)
            if excise.get("rate") is not None and "rate_verified" not in excise:
                errors.append(u"%s 给了消费税税率但没有 rate_verified 标记" % name)
            if not excise.get("hint"):
                errors.append(u"%s 涉消费税但没写提示话术" % name)

    if strict and drafts:
        errors.append(u"--strict 模式下不允许存在未核对的条目：%s" % u"、".join(drafts))

    summary = {
        "categories": len(categories),
        "confirmed": confirmed,
        "draft": len(drafts),
        "drafts": drafts,
        "authorities": len(authorities),
        "version": data.get("version"),
    }
    return errors, warnings, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=u"校验税率规则表")
    parser.add_argument("--rules", default=DEFAULT_RULES)
    parser.add_argument("--strict", action="store_true", help=u"draft 条目也视为错误")
    parser.add_argument("--json", action="store_true", help=u"以 JSON 输出校验结果")
    args = parser.parse_args(argv)

    with open(args.rules, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    errors, warnings, summary = validate(data, strict=args.strict)

    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings, "summary": summary},
                         ensure_ascii=False, indent=2))
    else:
        print(u"规则表版本：%s" % summary["version"])
        print(u"类目 %d 条：已核对 %d，待核对 %d" % (summary["categories"], summary["confirmed"], summary["draft"]))
        print(u"依据条目：%d" % summary["authorities"])
        for warning in warnings:
            print(u"[提示] %s" % warning)
        for error in errors:
            print(u"[错误] %s" % error)
        print(u"结论：%s" % (u"通过" if not errors else u"未通过"))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
