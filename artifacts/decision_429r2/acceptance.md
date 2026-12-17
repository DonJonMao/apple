# HealthZIP 4.29.2 月报签发摘要验收

2026-12-17 · DonJonMao/apple · feat/healthzip-monthly-v3 · 仅合成输入

本次两类遗漏及追加的证据范围测试均通过。三对 A/B 的卧推原句逐对相同，每条只引用卧推 16 组。B 同时保留高位下拉最近三场第 3 组。五种执行条件在实际签发的“本月判断”中可区分。新增测试、全套 pytest、相关 Ruff、Node 和 Chromium 检查均通过。整仓 Ruff 仍有历史问题，实体设备和长期效果尚未验证。

[逐例修前修后原文](comparison.md) · [离线对照页](index.html) · [14 份新月报及 3 个保护样本](examples/) · [证据索引](evidence/) · [实际截图](screens/)

离线页下载到本地后打开。每条对照都能展开查看前后完整判断、日期、组位、余力、休息、修订和原组 ID。GitHub 上可直接阅读 Markdown 对照。

## 基线与复现

起始 HEAD 与远端均为 [bcca5f0d](https://github.com/DonJonMao/apple/commit/bcca5f0d1ecc117bce99753493addc36d34ea888)。工作区原有 3 个删除状态的 Markdown、4 份未跟踪 PDF、旧审计目录和一份审计文档。保留原状，未纳入交付。先读仓库约定和附件。4.29 追加包提供原 28 例，题述 14+31 例来自同目录的 4.29.1 签发摘要复测包。使用独立临时合成库，月报月份为 2026 年 11 月，时区为上海。新包截止为 12 月 2 日 12 时。各旧对照保留原截止设置。没有读取个人库、调用远程模型、重写历史、合并或部署。

1. 对附件快照先跑 check，再从基线导出代码重签 45 例。两次最小集检查输出逐字一致，退出码均为 1。14 份、713 组中有 8 份命中 13 条措辞检查。旧版 320 宽实际浏览还发现 cost_flat_fly 虽包含执行条件，却漏写末组最近两场持平。[修前门禁](evidence/check-before.txt) · [旧版浏览器](evidence/browser-before.json)
2. 先用仓库夹具验证红测。初始 A/B 组 3 败 3 过，执行条件组 9 败 3 过。随后为近期引用、同一原组跨部位、部分归属、同部位划船增加等逐项增加反例，分别先看到失败。各轮存在重复用例，计数不相加。保留所有既有测试及预期。[分轮记录与新增测试](evidence/tests.json)
3. 最终重新签发 45+86 份。同一批输入的每一侧共 5,178 个工作组。按场景计数，含重复对照。比对实际数据库、输入、原始导出、签发记录、分区行、修订、时间、数值和比较资格。独立生成的 UUID 可以不同，每个库内逐一核实身份。[修后门禁](evidence/check-after.txt) · [45 份逐例核对](evidence/audit.json) · [原 86 份核对](evidence/coverage.json)

## 缺陷与修复

|现象|原因与实施|验收证据|
|---|---|---|
|下拉多一次下降，卧推换重说明消失|原全身摘要遇到任一分区高亮直接返回。按实际原组集合组合局部回落、同刻、换序及其余动作，保留计划、受限、复测与待核对状态。|三对卧推各 16 组不串入下拉。第 3 组回落单独引用 3 组，目录仍有完整 4 场。|
|共享分区引用重复，部分归属又让其他动作回退|按序列和成员集合对签发证据去重。集合不同则保留各部位独立范围，原组明细分别可查。|卧推 32 条重复引用归为 16 组，下拉第 1、2 组 16 条归为 8 组。换分区顺序、部分重叠与分开归属通过。|
|次数分布与不等幅变化没有附带执行条件|按 recorded_progress 的真实场次和组位读取 execution，短区间只使用所引原组。将分布、非等幅变化、部位和全身签发共用的限定附于相应实绩。|完整余力 16 组，实休 12 组。缺一场只报覆盖。来源不同、缺项和受限不补值。|
|夹胸加入后末组持平信息丢失，同一部位其他动作变化干扰回落|保留各组转折及末段持平。划船限定和下拉回落各有独立原组。概览、逐场弹窗去掉与标题重复的行。|夹胸 1 组有单独引用。分区与签发均可见划船增加和下拉回落。|

没有改变比较资格、睡眠配对、评分或处方规则。所有结论描述实际记录，无法据此确认力量提升、恢复状态或决定自动加重。

## A/B 原句与证据

每对只把 11/17 高位下拉第 3 组从 10 次改为 9 次。A 为 10、10、10、8，B 为 10、10、9、8。分开训练的四分化按输入将卧推安排在 11/02、09、16、23，下拉在 11/03、10、17、24。独立两动作对照的卧推与下拉在同一天。

|签发情景|A 字数 修前→修后|B 字数 修前→修后|B 中“跨场记录不足”|卧推与下拉证据|
|---|---:|---:|---:|---|
|[同场](examples/pair_b.md)|143→143|942→143|16→0|卧推 16，下拉近期 3|
|[四分化](examples/split_b.md)|451→451|1828→426|16→0|卧推 16，下拉近期 3|
|[四分化含余力与实休](examples/split_cost_b.md)|475→475|1828→450|16→0|卧推 16，下拉近期 3|

字符只统计 brief.finding。三个 A 从未出现该重复。31 例探索中 pair_decline、pair_last、pair_reverse、split_decline、split_rest、split_reverse 还各有 16 次重复。45 份合计 144→0。该数字只计上述固定短语。完整签发原句见[对照表](comparison.md)。

**同场 A 修前与修后相同**

> 11/03 至 11/24 杠铃平板卧推 4×8，60→67.5 kg。4 场均完成 4×8。合计外重67.5 kg 在所列场次中仅 1 场。记录重量增加 7.5 kg。跨负荷不判同重升降。各组自报余力均为 2 次。11/03 至 11/24 高位下拉 第 6 档，末组 10→8 次。

**同场 B 修前节选**

> 胸大肌｜1 项条件已变。负荷或执行条件改变（重量），分开看，不能跨条件判升降。杠铃平板卧推（合计外重60 kg，第 1 组）（仅 1 场），3 日 记录 8 次，跨场记录不足。

**同场 B 修后全文**

> 高位下拉第 3 组连续 2 次回落，10→8 次。第 1、2 组持平。11/03 至 11/24 杠铃平板卧推 4×8，60→67.5 kg。4 场均完成 4×8。合计外重67.5 kg 在所列场次中仅 1 场。记录重量增加 7.5 kg。跨负荷不判同重升降。各组自报余力均为 2 次。

同场 B 的下拉第 3 组引用如下，均为修订 2。签发 finding 的 claim 经 brief_links 对应 evidence。完整卧推、下拉及其余情景的来源见 [audit.json](evidence/audit.json)。

|日期|次数|原组 ID|
|---|---:|---|
|11/10|10|3eee993d-4ebe-566a-be3c-9caeaa0bc72e|
|11/17|9|567394cf-211b-5942-8582-cb9bdff1061b|
|11/24|8|9cc62199-cee4-59f0-87f5-8abb1e20312b|

## 执行条件与保护项

五种条件原来给出相同的 116 字签发发现。现在分别为固定、仅余力、仅实休、二者均变和余力缺一场。各自从原输入重算四场总数和每组变化，分别验证签发发现、Markdown 的“本月判断”、动作目录、图表标题与注释、概览，以及证据引用和下载。概览显示短结论，完整场数和跨负荷边界在签发与分区说明中保留。

- [总数持平](examples/cost_flat.md) 每场 32 次，首组 8→11，第 3 组 8→7，末组 8→6，最近两场均为 6。新增原句为“各组自报余力减少 3→0 次。第 2、3、4 组实休 180→360 秒。”加入[末场夹胸](examples/cost_flat_fly.md)后这部分不变。
- [缺失对照](examples/cost_flat_missing.md) 原句为“各组自报余力精确值覆盖 3/4 场，不拼接变化。第 2、3、4 组实休 180→360 秒。”余力覆盖按 16 个位置核验，11/10 四组未填，实际已填 12 组。实休另有 12 个值，首组不计。
- [非等幅](examples/cost_uneven.md) 四场总数 28→29→31→32，首组 8→11，末组 5→6，第二、三组始终为 8、7。[等幅对照](examples/cost_even.md) 4 组各 8→11。最近片段测试另外验证不引用更早场次或其他组位。
- [受限日期](examples/restriction_middle.md) 仅 11/10 第 3 组受限，修订 2，原组 76577686-3f87-5709-b48b-cfafb6f2e148。11/17 第 3 组 7b4cb5c5-1412-5118-9a4b-239124fbd78a，修订 2，执行正常，当场仍为 24 次。11/03→10 和 11/10→17 两处中断均保留。4 个历史事件练前状态均为 history_pending，无事件对照为 conditional。[两端来源](evidence/dates.json) · [练前状态](evidence/preflight.json)
- [腿日加卧推](examples/leg_plus_one.md) 37/37，[四分化](examples/split.md) 132/132。A/B 四分化 10 动作 132 组，未映射的后蹲、罗马尼亚硬拉、俯卧腿弯举共 36 组均在“按动作看”。
- 原 18 个身体对照 66 序列、153 个组位配对，其他 68 例另有 93 个。按睡眠原始时间、可见时间、修订哈希以及实际次数复算 246 个组位配对。共享夜晚不重复计作独立睡眠。rise_sleep 三次均增，flat_sleep 三次均持平，neutral_some 一次均降、两次均增。反例和混合信号保留，month_end 的 4 晚只供回看，post_cutoff 的 4 晚全部排除。[配对与方向](evidence/sleep.json)
- 新签发使用 joint-period-report-4.29.2、calendar-multi-period-1.14、working-set-graph-9、observation-reading-16 和 report-reading-view-18。131 份旧签发全部按原 ID 在副本重开，10,042,453 字节 Markdown、观察摘要、31,421 个内容对象均一致。另取 6 个库副本在相同截止时间重签，新 ID 与旧 ID 分离，旧原文、旧对象、原组和账本不变。[逐份核验](evidence/legacy.json)

## 页面实测

[AppTest 修前](evidence/apptest-before.json) 和 [修后](evidence/apptest-after.json) 检查 14 个最小对照的 Streamlit 页面数据。另复跑原追加包的页面检查。AppTest 读取载荷，不执行浏览器脚本。

独立用 Chromium 159.0.8154.6 实际加载 Streamlit 复盘页。旧版 320 宽检查 14 个情景。新版 1440、390、320 各 14 个情景，每宽验证 713 个原组。822 次弹窗含 72 个概览、96 个分区标题、27 个回落柱和 627 个逐场入口。核对弹窗对应的原始 ID、顺序、修订与返回焦点。42 份下载逐字节匹配对应签发 Markdown，14 份库账本未变。自动检查未发现页面级横向溢出或脚本异常。人工抽看截图，未逐像素检查全部页面。[浏览器结果](evidence/browser.json)

[320 宽回落图](screens/split_cost_b-320-section-2.png) · [390 宽卧推原组](screens/split_cost_b-390-overview-2.png) · [320 宽缺失余力](screens/cost_flat_missing-320-default.png) · [桌面总数与组位](screens/cost_flat-1440-default.png)

## 测试与未通过项

- 最终完整 pytest 5,049/5,049。42 个独立进程按文件分片，收集、执行、结束的节点精确一致，无跳过、漏项或重复，源码前后哈希相同。关联集 158 项，含本次新增 38 项。首轮运行期间增加保护用例，源码校验未通过。第二轮收到 SIGTERM，未完成。仅采纳最后一次完整运行。
- 相关 Ruff 通过，两个 JavaScript 文件语法检查和 Node 24 项通过。额外整仓 Ruff 仍报 3,117 条问题，输出与 4.29.1 保存的整仓诊断文件逐字节相同，涉及历史执行包、工件和规格文件。没有修改这些无关文件。
- Chromium 窄屏使用触摸仿真。未实测实体手机、Safari、其他浏览器、真实健康数据、生产部署或长期效果。打开[缺失余力的动作目录](screens/cost_flat_missing-320-directory.png)后，分布与条件还会以近义文字复述。同刻并列场次可在限制说明中重复出现同一日，保留两条原组且未推断先后。本次定向结果不能排除其他缺陷。

## 复跑命令和变更

使用已有虚拟环境。K 为 4.29.1 复测包目录，A 为 4.29 追加包脚本目录，O 为原任务 replay 目录，OUT 为每个版本各自的新临时输出目录。基线在导出的 bcca5f0d 代码下运行。两个新集成测试无需外部包。下列多场景浏览器命令实际按 case 并发运行。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false PYTHONDONTWRITEBYTECODE=1
python "$K/scripts/check.py" "$K/snapshots/minimal" --gate
python "$K/scripts/replay.py" "$OUT/new" all
python "$K/scripts/inspect_views.py" "$OUT/new/minimal"
python "$K/scripts/check.py" "$OUT/new/minimal" --gate
python "$A/extra_429.py" "$OUT/extra"
python "$A/inspect_views.py" "$OUT/extra"
python "$A/verify_extra.py" "$OUT/extra" --gate
python "$O/body_replay.py" "$OUT/body"
for f in strength_replay routes followup entry verify_results
do
    python "$O/$f.py" "$OUT/strength"
done
python "$O/check_focus.py" "$OUT/strength" "$OUT/body"
python -m pytest -q -p no:cacheprovider --tb=short --basetemp "$OUT/associated" tests/integration/*429*.py
python tools/monthly_pytest_shards.py --output "$OUT/full" --workers 42
ruff check --no-cache src tests tools app.py
ruff check --no-cache . --output-format concise
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/*.cjs
python tools/summary_navigation_4292.py "$OUT/new/minimal" "$OUT/web"
```

生产改动与回归工具如下。交付材料位于 artifacts/decision_429r2/。

- src/healthzip/ui/report_graph.js
- src/healthzip/ui/report_graph.py
- src/healthzip/ui/report_observations.py
- src/healthzip/workflows/multi_period.py
- src/healthzip/workflows/period_report.py
- src/healthzip/workflows/recorded_progress.py
- src/healthzip/workflows/report_catalog.py
- src/healthzip/workflows/report_graph.py
- src/healthzip/workflows/report_highlights.py
- src/healthzip/workflows/report_objects.py
- src/healthzip/workflows/report_reading.py
- src/healthzip/workflows/report_synthesis.py
- src/healthzip/workflows/work_inventory.py
- tests/integration/test_highlight_scope_4292.py
- tests/integration/test_execution_summary_4292.py
- tools/summary_navigation_4292.py
