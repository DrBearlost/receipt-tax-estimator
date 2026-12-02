---
name: receipt-tax-estimator
description: 从一张中国大陆的消费凭证——纸质小票（超市、便利店、餐饮）或外卖／买菜订单截图（美团外卖、小象买菜等）——估算这单里包含多少增值税，逐项给出商品、含税价、估算税率、估算税额与把握程度，并给出一个整单税额预估值与占实付比例（默认按法定税率，另附小规模纳税人口径的参考值），同时提示哪些商品另含消费税。Estimate how much VAT a Chinese mainland receipt or food-delivery / grocery order screenshot contains - per-line rate and tax, matching confidence, one order-level tax estimate with its basis, and excise hints. 当用户发来小票／收据／购物小票／餐饮小票，或美团外卖、小象买菜等外卖与生鲜电商订单的截图，问「这单交了多少税」「里面含多少增值税」「税占了多少钱」时使用。不用于报销、记账、报税、发票查验或税务筹划。
---

# 小票税额估算（纳税光荣）

从一张消费凭证（纸质小票或外卖／买菜订单截图）估算其中包含的增值税。核心事实：**中国大陆的零售价是含税价**，税额要从含税价里反算，不能在金额上再加一道税。

## 什么时候用

用户发来以下东西，并想知道里面含多少税：

- 超市、便利店、餐饮的纸质小票照片或截图；
- 电子小票、电子发票截图中**逐项列出商品**的那种；
- 外卖／买菜订单截图（美团外卖、小象买菜等），只要商品明细能展开。

## 什么时候不用

- 报销、记账、对账、报税、发票查验 —— 那些要准确数字，这个只给估算；
- 批发、专票、企业间交易；
- 非中国大陆的消费凭证；
- 用户只是问"增值税是什么"这类概念问题（直接解释即可，不用跑脚本）。

## 工作流程

### 第 1 步：确认票面性质

先看三个东西，任何一项不符就说明不适用并停止：

1. 是不是中国大陆的消费凭证（有人民币金额、中文商品名）；
2. 是不是零售（不是批发、不是专票）；
3. 金额是否**含税**。极少见的情况是票面标了"不含税"，此时不要用本流程。

### 第 1.5 步：先分凭证类型（订单截图专用）

截图与纸质小票的差别在金额分层，别把「实付」当成「商品金额」：

```json
"source_type": "order_screenshot",
"order": {
  "platform": "meituan_waimai",
  "items_subtotal_incl": "71.00",      // 商品小计（折前）
  "packaging_incl": "3.00",
  "delivery_incl": "6.00",
  "discounts": [{"kind": "campaign", "amount_incl": "-33.30"}],
  "payment_discount_incl": "-0.20",
  "paid_incl": "80.00",
  "line_items_complete": true
}
```

三条规矩：

1. **商品明细被折叠成「共 N 件」时，默认要求用户展开再截图**（方案 A）。若用户只能给折叠版，把 `line_items_complete` 置 `false`，本工具会用「商品总额 − 可见行合计」的残差单列一行「未展开商品」，不当成已知商品去猜税率。
2. **默认按折前商品金额计税**（`items_subtotal_incl`，不含 discounts）。因为《增值税法》第十七条的销售额含「间接收取的全部价款」——平台补贴给商家的钱仍是销售额，按实付反算会低估。若该折扣是商家自让，实际略低，在口径说明里写一句。
3. **配送费归平台侧**：纳税人是配送方而不是商家。输出会把税额拆成商家侧/平台侧。

### 第 2 步：读图并写成结构化 JSON

只做抄写，**不做任何算术，不判断税率**。字段定义见 `assets/schema/receipt-input.schema.json`。

纸质小票用下面的结构；订单截图还要额外写 `"source_type": "order_screenshot"` 和 `order` 块（见第 1.5 步），并且**不要把「实付」填成 `amounts`/`printed.payable_incl` 之外的商品金额**。

```json
{
  "schema_version": "1.0",
  "receipt": {
    "id": "r-001",
    "captured_on": "2026-11-18",
    "merchant": {"name_raw": "华联生活超市", "type_guess": "supermarket", "taxpayer_status_evidence": "none"},
    "printed": {"payable_incl": "76.94", "printed_tax_total": null, "has_rate_column": false},
    "footer_rows": [{"kind": "rounding", "label_raw": "抹零", "amount_incl": "-0.05"}],
    "extraction": {"overall": "high", "notes": []}
  },
  "lines": [
    {"line_no": 1, "name_raw": "蒙牛纯奶250", "qty": "1", "amount_incl": "3.50"}
  ],
  "whole_order_discounts": [{"label_raw": "整单优惠", "amount_incl": "-10.00"}]
}
```

硬性要求：

- 金额一律**字符串两位小数**（`"3.50"`，不是 `3.5`）；
- `name_raw` **照抄**票面，不补全、不翻译、不纠错 —— 匹配逻辑靠原样文字；
- 行金额以票面 `amount_incl` 为准，不要用 `qty × 单价` 反算（称重、折扣会对不上）；
- 票面印了税率／税额才填 `printed_rate` / `printed_tax`，不要凭常识补；
- 整单优惠（作用在合计上的）放 `whole_order_discounts`；行内优惠不用管；
- 抹零、押金、找零放 `footer_rows`，它们只参与对账；
- 读不清的行写进 `extraction.notes` 并把 `overall` 降为 `low`，不要猜金额；
- 不要抄手机号、会员卡号、订单号、流水号。

JSON 写在会话临时目录（如 `/tmp/receipt.json`）。**小票图片不落盘、不进仓库、不写日志。**

### 第 3 步：跑脚本

```bash
python3 scripts/estimate.py --receipt /tmp/receipt.json
python3 scripts/estimate.py --receipt /tmp/receipt.json --format json
python3 scripts/estimate.py --receipt /tmp/receipt.json --as-of 2027-06-01
python3 scripts/estimate.py --receipt /tmp/receipt.json --basis small_scale_reduced
```

`--as-of` 默认取票面日期。跨年、政策换挡时显式指定。

### 第 4 步：按模板呈现

直接使用脚本输出，**不要改写数字、不要自己重算、不要合并或四舍五入**。输出必须包含：

1. 逐项表格：商品 / 含税金额 / 估算税率 / 估算税额 / 把握；
2. **一个整单税额预估值** + 占实付金额的比例，并写明这个数按什么口径算的（默认"按一般纳税人法定税率"），再附一行小规模纳税人口径的参考值；
3. 未判定金额与行号（"未计入预估：第 N 行共 X 元"）；
4. 每个「不确定」行的一句原因（含「未展开商品」这一行）；
5. 提示：免税金额、消费税说明；
6. 订单截图另加一行：商家侧税额 / 平台侧税额（配送费归平台）；
7. 结束句：这是估算，想要准确数字可向商家索要发票。

**只给一个数，不给区间。** 三情景仍要算出来放在 JSON 里（`scenarios` / `tax_range`），但呈现给用户的是 `estimate.value` 一个数字，外加它按什么口径算的说明。

措辞按 `references/output-format.md`。语气中性、科普，不带评价。

### 第 5 步：回应追问

- "为什么这行不确定" → 引用该行的 `reason`，并说明两种可能税率各是多少（`references/matching.md` 第 3 节）。
- "这个数准不准" → 说明它按法定税率算，商家若是小规模纳税人实际更低；票面印了税率时直接采信，那才是个确定的数。
- "能不能换个口径" → 用 `--basis small_scale_reduced` 或 `small_scale_3` 重跑；数值会跟着变，表格列也一起换。
- "蔬菜／鸡蛋为什么是 0" → 流通环节免征增值税，属免税而不是零税率。
- "消费税呢" → 只有提示，没有数字；理由见 `references/excise.md`。

## 红线

1. **不在含税金额上加税**。方向永远是从含税价反算。
2. **不猜税率**。匹配不上就标「不确定」并说明原因。猜错的数字比空着更误导人。
3. **不自己算数**。多行小数运算交给脚本，模型只负责读图和匹配线索。
4. **不给消费税的具体金额**，除非规则表里该条目的 `rate_verified` 已为 `true`。
5. **不改规则表数字**。税率、征收率、免税范围以 `references/tax-rules.json` 为准，改动要走 `references/policy-sources.md` 的复核流程。
6. **不把「实付」当「商品金额」**。订单截图的实付里含着折扣，商品小计才是税基的起点。
7. **不拿折扣擅自缩税基**。默认按折前商品金额计税（《增值税法》第十七条"全部价款"含间接收取），只有确认是商家自让才在说明里提一句"实际略低"。
8. **折叠明细不猜**。截图只给「共 N 件」时，残差单列一行「未展开商品」，不许按商家类型硬套一个税率填进去。
9. **不保存小票截图与订单图片**，不在回复里复述个人身份信息。

## 文件索引

| 路径 | 作用 |
|---|---|
| `scripts/estimate.py` | 命令行入口：JSON 进，Markdown 或 JSON 出 |
| `scripts/taxlib/money.py` | Decimal 金额运算、舍入、折扣分摊 |
| `scripts/taxlib/rules.py` | 规则表加载、按 `as_of` 解析有效税率 |
| `scripts/taxlib/match.py` | 商品名归一化与分层匹配 |
| `scripts/taxlib/compute.py` | 三情景计算、对账、提示汇总 |
| `scripts/taxlib/render.py` | 中文输出渲染 |
| `scripts/validate_rules.py` | 规则表校验（依据、日期、状态） |
| `references/tax-rules.json` | 唯一数据源：税率、征收率、免税、消费税、匹配词、依据 |
| `references/calculation.md` | 反算公式、舍入、折扣分摊、三情景 |
| `references/matching.md` | 归一化、匹配优先级、三种不确定、扩词流程 |
| `references/excise.md` | 消费税为什么只提示不给数 |
| `references/policy-sources.md` | 每条依据的出处与复核节奏 |
| `references/output-format.md` | 表格格式与措辞禁忌 |
| `assets/schema/` | 输入／输出 JSON Schema |
| `assets/examples/` | 示例输入与输出：超市、餐饮（真实）、美团外卖（真实）、小象买菜（真实） |
| `tests/fixtures/` | 手算预期结果，回归用（fx-004 至 fx-008 为真实凭证） |

## 维护

- 规则表 `status: draft` 的条目只产出「不确定」，核对后改 `confirmed` 才生效。
- 三条政策在 2027-12-31 到期（1% 减征、蔬菜免税、肉蛋免税）。到点前复核，否则 `as_of` 越过有效期后相关行会自动降级。
- 改动后跑：`python3 scripts/validate_rules.py && python3 -m unittest discover -s tests -t .`
