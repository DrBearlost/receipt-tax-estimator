"""小票税额估算的核心库。"""

from .compute import estimate
from .match import Matcher, normalize
from .money import allocate, fmt, pct, quantize, split_tax, to_decimal
from .rules import Rules, load_rules, parse_date, resolve_rate
from .render import render_markdown, render_scenarios_table

__all__ = [
    "estimate",
    "Matcher",
    "normalize",
    "allocate",
    "fmt",
    "pct",
    "quantize",
    "split_tax",
    "to_decimal",
    "Rules",
    "load_rules",
    "parse_date",
    "resolve_rate",
    "render_markdown",
    "render_scenarios_table",
]
