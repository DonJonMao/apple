# 05 至 08 · 周月报实测

对照 4.24 交付版 `cda61244`、4.25 候选 `f5fbbbb8` 与本次修正。三次各建 34 个库，独立录入 1,462 个工作组，签发 34 份月报和 13 份周报。另从总览菜单实点签发周报和月报，在历史列表按版本选择刚才的签发件重开。签发使用本地事实，未调用外部模型。

| 入口 | 4.24 | 候选 | 修正 |
|---|---|---|---|
| 同刻两次，月图 | [首屏](base/tie/month-390/first.png) | [已不指定一条](candidate/tie/month-390/first.png) | [点开两条](final/tie/month-390/selected.png) |
| 上周有记录，本周同刻两场 | [周图](base/tie/week-390/first.png) | [同期弹窗](candidate/tie/week-390/aligned-facts.png) | [同期弹窗](final/tie/week-390/aligned-facts.png) |
| 换重量且同时记录 | [图](base/tieload/month-390/first.png) | [选中一场](candidate/tieload/month-390/result.json) | [没有默认高亮](final/tieload/month-390/result.json) |
| 后来唯一 7 次 | [原文](base/later/month.md) | [断点来源](candidate/later/month-390/result.json) | [断点来源](final/later/month-390/result.json) |
| 先缺条件，再完整 | [原文](base/confirm/month.md) | [断点](candidate/confirm/month-390/boundary0.png) | [断点](final/confirm/month-390/boundary0.png) |
| 末条缺条件 | [原文](base/missing/month.md) | [仍提示维持增加](candidate/missing/month-390/first.png) | [分日期提示](final/missing/month-390/first.png) |
| 上斜第 2 组连续回落 | [图](base/incline/month-390/first.png) | [没有重点](candidate/incline/month-390/first.png) | [四次回落及反例](final/incline/month-390/first.png) |
| 换序两次 | [原文](base/again/month.md) | [漏了换序日期](candidate/again/month-390/first.png) | [最近一次及原组](final/again/month-390/order.png) |

### 独立判断

- **05**　同日 07 时、20 时倒序记入，5 和 13 的正反两组分别多 8、少 8。相同绝对时刻的 5 与 13、6 与 12、两个 8、三条记录以及 UTC 偏移写法均保留。候选常规并列已经过关。另测并列分属不同重量、后续唯一记录以及有历史无本周可比值。按实际组位和时刻保留整组来源，分开计算可比值。只有新来的 7 和再下一次 6 可直接比较。附录不再把跳过一次换器械、换重或中止的两条记录当成相邻。一个场次内多次出现同一动作而组位重复时，仍可描述两次唯一配对的实绩，并说明中间缺配对。早前的可比回升不代指末段。参看[身体配对](final/sleeptie/month.md)、[并列前的回升](final/barrier/month.md)和 [252 组压缩降级](final/longtie/month-390-fallback/result.json)。
- **06**　11/25 条件未知、26 日 10 次、28 日 11 次。候选断点能区分两端，修正版还给缺项标日期。反向时只陈述 25→26 日 8→10 次，28 日要先核对。没有给自由训练补写条件。[动作进展手选和返回](../training/acceptance.md)另有浏览器对照。
- **07**　按同一动作、组位和可比连续段找到唯一重复回落。候选受行数及现有行动提示影响。修正后可移到上斜第 2 组，也适用于只有一组。多项连续回落、改器械、换负荷、余力改变或同时记录时保留分组。图点和原组 ID、修订、负荷、时刻逐项对应。390×844 的典型样例可在首屏看到安全条件。320 宽用根字号 150% 模拟大字，允许纵滚，5 个按钮均至少 44 像素宽，日期单行，柱底相同。[大字号读数](final/dense/month-320/result.json) · [桌面深色](final/dense/month-1440/first.png) · [长连续段](final/many/month-390/first.png)。
- **08**　上斜由夹胸前移到后，原 12，新位 9→8。候选能呈现这组。另做[前移](final/forward/month.md)、[多次调整](final/again/month.md)、[回升](final/recover/month.md)、[重复同名](final/duplicate/month.md)和[两项持平](final/steady/month.md)。只有两端顺序唯一时才点名跨过的动作，重复时给序号。最近换位前后的原组仍可点开，其他断点保留。不能从实记断定换序是原因。

### 核验方法

每个样本的 `raw.json` 来自独立只读 SQLite 连接。签发后、浏览器查看和下载后重新比对。相邻的 `month.md`、`week.md` 为完整合成签发件，JSON 是提取的签发字段，含原组、目录链接、图表和原文 SHA-256。在浏览器打开依据、切换对照、按 Esc 退出并检查焦点回到原控件。每个视口下的 `result.json` 记录了弹窗内实际 UUID 和修订、页面数据与两次下载摘要。导出不包含数据库或浏览器本地存储。

- 基线浏览器 22 次，候选 36 次，修正 42 次。另用修正版打开 6 个来自旧库副本的签发原件，下载核对。106 次访问共打开 261 个原组弹窗。菜单生成的两个原文分别见[周报](final/tie/week-390-menu/generated.md)、[月报](final/dense/month-390-menu/generated.md)。重开的版本以报告编号核实，未默认打开列表首条。
- 新增 13 个 Python 测试在候选上全部失败，其中部分直接暴露缺失的组来源或重点字段。这些接口差异本身不作为产品缺陷结论，另见上方页面和数据。修正后 13 项通过。覆盖已经做对的行为时也保留对照。
- 交叉审阅另建 17 个合成库，签发 34 份周月报，检查跨负荷、并列、换序和反例。发现可比段与末段措辞、换序后两动作都持平两个遗漏，分别纳入 barrier、steady。该轮不计入上方最终浏览器分母。
- 先前浏览器采样存在中文字库缺失、选错历史件、压缩降级等待错误及并发启动失败，均修正环境或驱动后重跑。没有把失败尝试计为通过。

### 复跑

在本目录下用 Python 3.11+ 执行 `python -B verify.py`，不需要数据库或网络。完整重放在已启用项目 Python 环境、可用中文字体的机器上执行。前三个参数依次为两个旧版和修正版源码的独立绝对路径。输出必须用全新目录。脚本会创建合成库，重新生成的 UUID 和签发摘要会不同。

```bash
export CHROME=/absolute/path/to/chrome-headless-shell
bash replay.sh "$BASE" "$CAN" "$FINAL" "$(mktemp -d)/periods"
```
