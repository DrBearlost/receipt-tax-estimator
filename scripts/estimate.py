#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行入口：读入结构化小票 JSON，输出税额估算（JSON 或 Markdown）。

用法：
    python3 scripts/estimate.py --receipt assets/examples/receipt-supermarket.json
    python3 scripts/estimate.py --receipt x.json --as-of 2027-06-01 --format json
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from taxlib.compute import estimate  # noqa: E402
from taxlib.render import render_markdown, render_scenarios_table  # noqa: E402
from taxlib.rules import load_rules  # noqa: E402


def _ensure_utf8():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def build_parser():
    parser = argparse.ArgumentParser(
        description=u"估算一张中国大陆消费小票里包含的增值税",
    )
    parser.add_argument("--receipt", required=True, help=u"结构化小票 JSON 路径")
    parser.add_argument("--as-of", dest="as_of", default=None, help=u"以哪一天的政策为准（YYYY-MM-DD）")
    parser.add_argument("--format", choices=["md", "json"], default="md", help=u"输出格式，默认 md")
    parser.add_argument("--rules", default=None, help=u"规则表路径，默认 references/tax-rules.json")
    parser.add_argument(
        "--basis",
        choices=["general_taxpayer", "small_scale_reduced", "small_scale_3"],
        default=None,
        help=u"预估口径：默认取规则表 point_estimate.default_scenario（一般纳税人）",
    )
    parser.add_argument("--out", default=None, help=u"写入文件而不是打印到标准输出")
    parser.add_argument("--with-scenarios", action="store_true", help=u"额外附上三情景对照表")
    return parser


def main(argv=None):
    _ensure_utf8()
    args = build_parser().parse_args(argv)

    rules = load_rules(args.rules)
    with open(args.receipt, "r", encoding="utf-8") as handle:
        receipt = json.load(handle)

    result = estimate(receipt, rules, as_of=args.as_of, basis=args.basis)

    if args.format == "json":
        text = json.dumps(result, ensure_ascii=False, indent=2)
    else:
        text = render_markdown(result)
        if args.with_scenarios:
            text = text + u"\n\n" + render_scenarios_table(result)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + u"\n")
    else:
        sys.stdout.write(text + u"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
