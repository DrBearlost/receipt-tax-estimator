"""金额运算的唯一入口。

约定（与 references/calculation.md 一致）：
- 一律 Decimal，禁止 float 进入计算路径；
- 舍入 ROUND_HALF_UP，两位小数；
- 税额用「含税价 - 不含税价」相减得出，保证 不含税 + 税额 == 含税 严格闭合。
"""

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
RATIO_STEP = Decimal("0.000001")
ONE = Decimal("1")
ZERO = Decimal("0.00")

RATE_MIN = Decimal("0")
RATE_MAX = Decimal("0.30")


def to_decimal(value):
    """字符串 / int / Decimal -> Decimal。float 直接拒绝，避免二进制误差。"""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        raise TypeError("金额与税率不接受 float，请传字符串")
    if value is None:
        raise ValueError("金额不能为空")
    text = str(value).strip()
    if text == "":
        raise ValueError("金额不能为空")
    return Decimal(text)


def quantize(value):
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(value):
    """输出用字符串：固定两位小数，零不输出负号。"""
    result = quantize(value)
    if result == 0:
        return "0.00"
    return str(result)


def fmt_ratio(value):
    """比率输出：保留 6 位小数，供下游再做百分数格式化。"""
    return str(to_decimal(value).quantize(RATIO_STEP, rounding=ROUND_HALF_UP))


def rate_str(value):
    """税率输出：'0.13'。"""
    rate = to_decimal(value)
    return format(rate.normalize(), "f")


def pct(value, places=1):
    """小数比率 -> 百分数字符串，如 0.11504 -> '11.5%'。"""
    scaled = (to_decimal(value) * Decimal("100")).quantize(
        Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
    )
    return "%s%%" % scaled


def split_tax(inclusive, rate):
    """含税价 -> (不含税价, 税额)。"""
    incl = quantize(inclusive)
    net = quantize(incl / (ONE + to_decimal(rate)))
    return net, incl - net


def allocate(total, weights):
    """按权重把 total（折扣为负数）分摊到各行。

    逐行四舍五入后把尾差归到权重最大的一行（发票实务的补差方式）。
    """
    total_amount = quantize(total)
    w = [to_decimal(x) for x in weights]
    sum_w = sum(w, ZERO)
    if sum_w == 0:
        return [ZERO for _ in w]
    parts = [quantize(total_amount * x / sum_w) for x in w]
    diff = total_amount - sum(parts, ZERO)
    if diff != 0:
        biggest = max(range(len(w)), key=lambda i: (w[i], -i))
        parts[biggest] = parts[biggest] + diff
    return parts
