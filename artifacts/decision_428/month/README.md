# 月报 · 4.28

先读 [预期与反例](expectations.md)，再按相同键查看 [合成输入](input.json) 和 [签发回执](receipts.json)。配对输入的 old、new 各给出签发 ID、原文 SHA-256、五段正文与核对计数。保留 18 对原文及两份修后留出原文，余例可重放。新签发 UUID、修订来源哈希和文档 SHA 随独立数据库变化。

- [复杂组合修前](reports/old/complex.md) / [修后](reports/new/complex.md)。平板与上斜分配、窄握反向、辅助缺组、新动作只有一场，均在同一部位正文。看行动的平板第 4 组与窄握第 1 组，再查两项首末场各组及窄握连续回落的中间点。
- [新增动作](reports/new/B.md)、[上斜换器械](reports/new/G.md)、[错峰胸背](reports/new/F.md)、[中间组互抵](reports/new/offset.md)、[月中高点](reports/new/peak.md)。
- [余力增加](reports/new/ease.md)、[减少](reports/new/hard.md)、[限定及缺失](reports/new/mixed.md)、[短睡后反而增加](reports/new/contrary.md)、[自评量表未明](reports/new/tired.md)。

## 先核验再修改

在 afc1a0bf 隔离树试跑首批 28 项新增断言，14 失败、14 通过。失败分布为 B、C、D、F、G、H、J、complex、offset、fronts、middle、peak、planned、actual。middle 旧版已说第 2 组 9→7 连续两次回落，失败是图表没有月内日期说明，不能误报为原有趋势判断错误。H 原有数字正确，未点明夹胸止于 11/20。E 的未归属动作和 I 的输入倒序没有破坏主线结论，未复现退化。其他问题及预期分母见预期表。

旧版按动作计算的逐组合计仍在，月报第一层依赖所有动作都有差值且方向形态适配，连续下降摘要还会提前结束综合。多部位只投影原来的逐项结论。4.28 沿用已核准的相邻转移、动作实例、组位、条件、时序和计划组数，只对各自完整序列计算组位分布。单次、缺组或条件断点单列。遇到高点、动作换序、已有限制和共享资料时，保留原判断并补充局部事实。活动期与历史参照分开。核对资格或安全受限时保留原有保护。未加入评分、进阶授权或可执行重量处方。

## 独立核对

签发和冻结重开均已执行。原版为 `joint-period-report-4.27.0`、`observation-reading-12`、`working-set-graph-5`。本轮最终采集使用 `joint-period-report-4.28.0`、`observation-reading-13`、`working-set-graph-6`。40 组原版配对回执保持不变。修后 42 份按当前源码重新走正式签发，包含正文日期与身体背景的去重修改。

40 个配对输入，分别为 A–J、complex、14 个组位反例、3 个余力例、11 个睡眠和状态例、长名称换器械 long。每例隔离库，通过 TrainingService 写入、合成健康 JSON 导入、正式事实版签发和历史重开。未调用模型。睡眠来源修订的到达时刻由原测试夹具写入合成库。protocol 在送入导入器前仅改合成输入的协议。tired 使用现有状态记录服务。

40 对相同输入每版合计 853 期内原组、含历史 974 个图表原组、529 对身体证据、86 个样本内独立主睡眠夜、853 条证据项。计数按各库累加，配对重叠、跨库重复输入均不代表独立人体样本。采集脚本通过单独只读 SQL 连接核对原组 UUID、修订、次数、组位、动作实例、器械、负荷和时刻，以及睡眠来源、时长、可见时间、配对两端与签发修订。没有把自评量表缺失的记录纳入身体配对。脚本校验 I 与 A 的五段正文相同，unrelated 与 equal 相同。另验 [hold](reports/new/hold.md) 的高位下拉及 [holdmix](reports/new/holdmix.md) 的中间组反向变化。两例均按预先固定的输入核对通过，仅计入 new。加上这两例后，42 份修后签发共 878 期内原组、含历史 999 个图表原组、529 对身体证据、86 个样本内独立主睡眠夜、867 条证据项。

|样例|全文字符 修前→修后|五段正文字符 修前→修后|未选计划同句出现次数 修前→修后|身体背景重复标注同一组位 修前→修后|
|---|---:|---:|---:|---:|
|A|80356→79802|258→335|6→1|30→0|
|B|82941→82412|612→360|6→1|30→0|
|complex|114339→113479|775→502|8→1|44→0|
|peak|11479→11654|179→222|1→1|4→0|
|tired|10091→10334|170→261|1→1|0→0|

正文计 finding、body、action、update、safety 的字符数之和，不含表格、标题、段间分隔和折叠附录。重复说明按全文“未选择适用的当前计划”的字面出现次数统计。身体背景只统计该节中紧邻的“（第 n 组）第 n 个工作组”，两个组号须相同。补入时间、限制和局部事实后部分样本变长。

## 方法和限制

[方法说明](../../../docs/master_science.md) 开头两节记录主睡眠可见性、不同夜和同来源同协议的配对口径。[RIR 依据](../../../docs/v15_rir_preprint_evidence.md) 的 2021 作者预印本 DOI 10.31236/osf.io/x256f 仅支持自报余力身份及其不确定性。相同任务的相对努力变化仅提示可能性。没有验证最大力量、形态变化、个人误差、恢复程度或训练效果，专业审阅待完成。正式训练入口接受精确和至少值，D03 的闭合区间与约数只在函数层核对，不声称界面能录入约数。连续工作组缺失不填零。计划休息及推算间隔不作手填实际休息。

## 复现

在仓库根目录使用已有环境。下例仅将基线 Python 源与夹具解入新的临时目录。当前目录的合成生成器统一驱动两次签发。输出必须使用新目录，不连接个人数据库。

```bash
root="$PWD"
work="$(mktemp -d)"
m="$root/artifacts/decision_428/month"
mkdir "$work/base"
git archive afc1a0bf196ec05f834cfec3007a1fb6cb3ae340 src tests tools fixtures pyproject.toml artifacts/decision_425/periods | tar -x -C "$work/base"
for stage in old new
do
    tree="$root"
    if [ "$stage" = old ]; then tree="$work/base"; fi
    (cd "$tree" && PYTHONPATH="$tree/src:$tree:$tree/tools:$tree/tests/training" "$root/.venv/bin/python" "$m/replay.py" "$work/$stage")
done
export PYTHONPATH="$root/src:$root:$root/tools:$root/tests/training"
.venv/bin/python "$m/replay.py" "$work/new" hold holdmix
.venv/bin/python "$m/collect.py" "$work/old" "$work/new" "$work/receipt" --holdouts
.venv/bin/python -m pytest -q tests/integration/test_monthly_428.py
```

需要单例可在 replay.py 输出目录后追加场景名。验收脚本只复核服务，正式浏览器轨迹与独立审阅见上层目录。
