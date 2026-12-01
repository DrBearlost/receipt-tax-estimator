# 政策依据与复核

规则表里每一条结论都必须能追到一份文件、一个条款、一个核对日期。这里记录依据清单与复核流程。

## 1. 依据清单

| 编号 | 文件 | 用途 | 链接 |
|---|---|---|---|
| `vat_law_art10` | 《中华人民共和国增值税法》第十条 | 13% / 9% / 6% / 零税率四档 | https://znhd.beijing.chinatax.gov.cn:8443/znhdzsknsrd/detail?id=681970 |
| `vat_law_rate_diagram` | 国家税务总局《一图了解：增值税法及其实施条例新变化》 | 征收率统一 3% 并法定化 | https://shanghai.chinatax.gov.cn/gate/big5/shanghai.chinatax.gov.cn/jdtax/ztzl/yshj/sycz/202603/t479820.html |
| `mofta_2023_19` | 财政部 税务总局公告 2023 年第 19 号 | 小规模 3% 减按 1% | https://www.gov.cn/zhengce/zhengceku/202308/content_6896287.htm |
| `mofta_2026_10` | 财政部 税务总局公告 2026 年第 10 号 | 优惠政策衔接（蔬菜免税延续） | http://qinghai.chinatax.gov.cn/web/zxhb/202611/fd9e66ce11124b3ebbe85a2370031ef2.shtml |
| `mofta_2026_10_meat` | 同上（鲜活肉蛋部分） | 鲜活肉蛋免税延续 | https://guizhou.chinatax.gov.cn/wjjb/rdwd/202610/t20261014_90988133.html |
| `caishui_2011_137` | 财税〔2011〕137 号 | 蔬菜批发零售免税 | https://shenzhen.chinatax.gov.cn/sztax/xwdt/ztzl/12366nsfwrx/12366rdwt/202610/85bba01ba13447e3921c2e49b01baee3.shtml |
| `caishui_2012_75` | 财税〔2012〕75 号 | 部分鲜活肉蛋产品免税 | https://guangxi.chinatax.gov.cn/nsfw/bszx/nszx_detail.html?metadataid=12381 |
| `agri_scope_1995` | 《农业产品征税范围注释》（财税字〔1995〕52 号） | 农产品口径（粮食、鲜奶、水产品等） | 国家税务总局政策法规库检索 |
| `rate_table_2026` | 国家税务总局《2026 最新增值税税率表》 | 9% 货物列举 | https://tianjin.chinatax.gov.cn/11200000000/0300/030003/20260316141027984.shtml |
| `excise_regulation` | 《消费税暂行条例》及实施细则 | 消费税环节 | 国家税务总局政策法规库检索 |
| `excise_jewelry_1994_95` | 财税字〔1994〕95 号 | 金银首饰零售环节 5% | 国家税务总局政策法规库检索 |

核对日期：**2026-12-02**。下一次强制复核：**2027-11-30**。

## 2. 会在 2027-12-31 到期的三件事

| 政策 | 到期后的默认后果 |
|---|---|
| 小规模纳税人 3% 减按 1% | 区间下限从 1% 回到 3%，区间变窄 |
| 蔬菜流通环节免税 | 蔬菜回到 9%，`exempt` 需改为 false |
| 鲜活肉蛋流通环节免税 | 同上 |
| 小规模月销售额 10 万元起征点 | 下限假设失效 |

规则表用 `valid_from` / `valid_to` 承载这些日期。`as_of` 越过 `valid_to` 时，脚本不会静默沿用旧结论，而是把相关行降级成「不确定」并写明"有效期截至 YYYY-MM-DD"。这是故意的：**宁可当天结果变差，也不要给出过期结论**。

复核后更新规则表的做法：

1. 对照国家税务总局政策法规库确认新口径；
2. 修改 `references/tax-rules.json` 的 `vat` 块与 `valid_to`；
3. 把 `verified_on`、`next_review_due`、`version` 提到新值；
4. `scripts/validate_rules.py` + 全量测试；
5. `CHANGELOG.md` 记一条：旧结论 → 新结论 → 依据。

## 3. 上位法换代

2026-01-01 起，增值税的上位法是《中华人民共和国增值税法》及其实施条例，不再是财税〔2016〕36 号。引用依据时不要继续指向 36 号文，它已不是现行依据。

## 4. 已知待核条目（`status: draft`）

这四条在规则表里标为未核对，运行时会输出「不确定」而不是硬给税率：

| 类目 | 争议点 |
|---|---|
| `food.dairy.liquid_milk` | 液体乳按农产品 9%，调制乳/含乳饮料 13% |
| `food.cooked.deli` | 超市现制熟食按货物 13% 还是餐饮服务 6% |
| `dining.packaging` | 打包费并入餐饮服务 6% 还是按包装物 13% |
| `pharma.otc` | 部分药品适用 3% 简易计税或特殊政策 |

核对完把 `status` 改成 `confirmed` 并补 `checked_on`，它们就会参与计算。

## 5. 复核操作

```bash
python3 scripts/validate_rules.py            # 结构 + 依据完整性
python3 scripts/validate_rules.py --strict   # 发布前：draft 也算错误
python3 -m unittest discover -s tests -t .   # 算术与匹配回归
```

`validate_rules.py` 会拦住：缺 `cites`、引用了不存在的依据、缺 `checked_on`、免税类目没写 `valid_to`、税率不是 0~0.30 的小数。
