"""商品名 -> 税目类目的分层匹配。

优先级（与 references/matching.md 一致）：
1. 票面已印税率：直接采信，不做匹配；
2. 关键词：先跑排除词（命中即整类排除），再跑包含词，取命中词最长者；
3. 冲突：候选类目的税率不一致，或候选条目仍为 draft -> 判「不确定」，列出候选；
4. 商家类型兜底：仅餐饮小票、且该行未命中任何货物类目时，按餐饮服务推定，标注推定依据。
"""

import re
import unicodedata

from .rules import CONFIDENCE_ORDER, STATUS_CONFIRMED, downgrade_confidence

_PUNCT_RE = re.compile(u"[（）()\\[\\]【】《》〈〉<>,，、.。:：;；\\-—_/\\\\|·'\"“”‘’!！?？~～*]")
_SPACE_RE = re.compile(r"\s+")
# 规格串：数字 + 单位，必须有数字，否则「中华软包」的「软包」会被误剥
_SPEC_RE = re.compile(
    u"(?:\\d+(?:[.,]\\d+)?(?:kg|g|ml|l|克|千克|公斤|毫升|升|斤|两|包|袋|盒|瓶|支|罐|条|个|只|片|抽|卷|提|箱|板|扎|束|根|枚|份|件|杯|双|张|米|m))$",
    re.IGNORECASE,
)
_MULTI_RE = re.compile(r"\d+(?:[xX*]\d+)+$")
_DIGITS_RE = re.compile(r"[\d.,]+$")


def normalize(name):
    text = unicodedata.normalize("NFKC", (name or u"").strip())
    text = text.replace(u"×", "x")
    text = _PUNCT_RE.sub("", text)
    text = _SPACE_RE.sub("", text)
    for _ in range(4):
        before = text
        text = _MULTI_RE.sub("", text)
        text = _SPEC_RE.sub("", text)
        text = _DIGITS_RE.sub("", text)
        if text == before:
            break
    return text.upper()


def _tokens(values):
    out = []
    for value in values or []:
        token = normalize(value)
        if token:
            out.append(token)
    return tuple(out)


class Matcher(object):
    def __init__(self, rules):
        self.rules = rules
        self.entries = []
        for category in rules.categories:
            match = category.match or {}
            self.entries.append(
                (
                    category,
                    _tokens(match.get("include_any")),
                    _tokens(match.get("exclude_any")),
                    _tokens(match.get("brands")),
                )
            )
        self.dining = rules.by_id.get("dining.service")
        context = rules.raw.get("dining_context") or {}
        self.service_units = set(_tokens(context.get("service_units") or []))
        self.packaged_markers = _tokens(context.get("packaged_markers") or [])
        self.unit_merchant_types = set(context.get("applies_to_merchant_types") or [])

    def match(self, name_raw, merchant_type=None, unit=None):
        normalized = normalize(name_raw)
        keyword_result = self._match_keywords(normalized, merchant_type)
        unit_hint = self._unit_hint(normalized, merchant_type, unit)
        if unit_hint is None:
            return keyword_result
        # 关键词已经判到餐饮服务时，保留它的命中词说明（比"按单位推定"更具体）
        if keyword_result["kind"] == "determined" and keyword_result["category"] is self.dining:
            return keyword_result
        return unit_hint

    def _match_keywords(self, normalized, merchant_type):
        hits = []
        for category, include, exclude, brands in self.entries:
            if any(token in normalized for token in exclude):
                continue
            best = None
            for token in include:
                if token in normalized and (best is None or len(token) > len(best)):
                    best = token
            if best is not None:
                hits.append((category, len(best), best, any(b in normalized for b in brands)))

        if not hits:
            return self._fallback(normalized, merchant_type)

        longest = max(item[1] for item in hits)
        candidates = [item for item in hits if item[1] == longest]

        branded = [item for item in candidates if item[3]]
        if len(branded) == 1:
            candidates = branded

        unsettled = [item for item in candidates if item[0].status != STATUS_CONFIRMED]
        if unsettled:
            category = unsettled[0][0]
            expanded = []
            seen = set()
            for item in hits:
                for target in [item[0]] + [self.rules.by_id[other] for other in item[0].ambiguous_with if other in self.rules.by_id]:
                    if target is None or target.id in seen:
                        continue
                    seen.add(target.id)
                    expanded.append(target)
            return {
                "kind": "uncertain",
                "category": category,
                "candidates": expanded,
                "matched_token": unsettled[0][2],
                "confidence": "low",
                "reason": category.ambiguity_note or u"规则条目尚未核对，不给单一税率",
                "inference": None,
                "normalized": normalized,
            }

        signatures = set(item[0].signature for item in candidates)
        if len(signatures) > 1:
            category = candidates[0][0]
            return {
                "kind": "uncertain",
                "category": category,
                "candidates": [item[0] for item in candidates],
                "matched_token": candidates[0][2],
                "confidence": "low",
                "reason": u"同时命中多个税率不同的类目（%s），无法裁决"
                % u"、".join(item[0].label for item in candidates),
                "inference": None,
                "normalized": normalized,
            }

        category, length, token, _ = candidates[0]
        confidence = category.confidence
        if length <= 1:
            confidence = downgrade_confidence(confidence, 2)
        elif length == 2 and CONFIDENCE_ORDER.get(category.confidence) == 2:
            # 只对「先验很高的类目被两字泛词命中」降档；先验本就是 medium 的保持原样
            confidence = downgrade_confidence(confidence, 1)
        return {
            "kind": "determined",
            "category": category,
            "candidates": [category],
            "matched_token": token,
            "confidence": confidence,
            "reason": category.ambiguity_note if category.confidence == "medium" else None,
            "inference": None,
            "normalized": normalized,
        }

    def _unit_hint(self, normalized, merchant_type, unit):
        """餐饮小票的计量单位（份/碗/位…）是比商品名更强的证据。"""
        if self.dining is None or not unit or not self.service_units:
            return None
        if merchant_type not in self.unit_merchant_types:
            return None
        if normalize(unit) not in self.service_units:
            return None
        if any(marker in normalized for marker in self.packaged_markers):
            return None
        return {
            "kind": "determined",
            "category": self.dining,
            "candidates": [self.dining],
            "matched_token": None,
            "confidence": "medium",
            "reason": u"按计量单位「%s」推定为餐饮服务；商品名本身不足以判定税目" % unit,
            "inference": "unit",
            "normalized": normalized,
        }

    def _fallback(self, normalized, merchant_type):
        if merchant_type == "restaurant" and self.dining is not None:
            return {
                "kind": "determined",
                "category": self.dining,
                "candidates": [self.dining],
                "matched_token": None,
                "confidence": "medium",
                "reason": u"未识别到具体货物，按商家类型（餐饮）推定为餐饮服务",
                "inference": "merchant_type",
                "normalized": normalized,
            }
        return {
            "kind": "unknown",
            "category": None,
            "candidates": [],
            "matched_token": None,
            "confidence": "low",
            "reason": u"词表未命中任何类目",
            "inference": None,
            "normalized": normalized,
        }
