"""规则表加载与「某日有效」的税率解析。

规则条目三种状态：
- confirmed：已核对，可参与计算；
- draft：待核对，只能产出「不确定」；
- 过期：as_of 超出 valid_to，同样只能产出「不确定」并说明原因。
"""

import json
import os
from datetime import date

from .money import to_decimal

DEFAULT_RULES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "references",
    "tax-rules.json",
)

STATUS_CONFIRMED = "confirmed"
STATUS_DRAFT = "draft"

CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}


class RulesError(Exception):
    pass


class Category(object):
    def __init__(self, raw):
        self.raw = raw
        self.id = raw["id"]
        self.label = raw["label"]
        self.parent = raw.get("parent")
        self.vat = raw.get("vat", {})
        self.excise = raw.get("excise") or {"applies": False}
        self.match = raw.get("match") or {}
        self.confidence = raw.get("confidence", "medium")
        self.status = raw.get("status", STATUS_DRAFT)
        self.side = raw.get("side", "merchant")
        self.ambiguity_note = raw.get("ambiguity_note")
        self.ambiguous_with = raw.get("ambiguous_with") or []
        self.cites = raw.get("cites") or []
        self.checked_on = raw.get("checked_on")

    @property
    def exempt(self):
        return bool(self.vat.get("exempt"))

    @property
    def general_rate(self):
        value = self.vat.get("general_rate")
        return None if value is None else to_decimal(value)

    @property
    def signature(self):
        return (self.exempt, None if self.exempt else str(self.vat.get("general_rate")))

    def rate_field_value(self, field):
        value = self.vat.get(field)
        return None if value is None else to_decimal(value)

    def __repr__(self):
        return "<Category %s>" % self.id


class Rules(object):
    def __init__(self, data, path=None):
        self.raw = data
        self.path = path
        self.version = data.get("version")
        self.verified_on = data.get("verified_on")
        self.next_review_due = data.get("next_review_due")
        self.assumption_note = data.get("assumption_note")
        self.policy_baseline = data.get("policy_baseline") or {}
        self.scenarios = data.get("scenarios") or []
        self.authorities = data.get("authorities") or {}
        self.categories = [Category(item) for item in data.get("categories", [])]
        self.by_id = dict((c.id, c) for c in self.categories)

    def get(self, category_id):
        if category_id not in self.by_id:
            raise RulesError("规则表中没有类目 %s" % category_id)
        return self.by_id[category_id]

    def authority(self, ref):
        if ref not in self.authorities:
            raise RulesError("引用了不存在的依据 %s" % ref)
        return self.authorities[ref]


def load_rules(path=None):
    rules_path = path or DEFAULT_RULES_PATH
    with open(rules_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return Rules(data, rules_path)


def parse_date(value):
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def resolve_rate(category, field, as_of):
    """返回 (rate, state, note)。

    state 取值：ok / exempt / expired / unavailable / draft
    """
    start = parse_date(category.vat.get("valid_from"))
    end = parse_date(category.vat.get("valid_to"))
    if start and as_of < start:
        return None, "expired", "该结论自 %s 起适用，早于本单日期" % start.isoformat()
    if end and as_of > end:
        return None, "expired", "该结论的有效期截至 %s，本单日期已超出" % end.isoformat()

    if category.exempt:
        return None, "exempt", None

    rate = category.rate_field_value(field)
    if field == "reduced_collection_rate" and rate is not None:
        until = parse_date(category.vat.get("reduced_collection_valid_to"))
        if until and as_of > until:
            return None, "unavailable", "减按 1%% 政策有效期截至 %s" % until.isoformat()

    if rate is None:
        return None, "unavailable", None
    return rate, "ok", None


def downgrade_confidence(level, steps=1):
    order = CONFIDENCE_ORDER.get(level, 1) - steps
    if order < 0:
        order = 0
    for name, rank in CONFIDENCE_ORDER.items():
        if rank == order:
            return name
    return "low"
