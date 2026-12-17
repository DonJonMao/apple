# HealthZIP 4.29 合成案例验收

目标分支为 DonJonMao/apple 的 feat/healthzip-monthly-v3。基线为 [3617e2f](https://github.com/DonJonMao/apple/commit/3617e2f9558764c1d347a6a1f990381cdfa36bc8)。本次使用独立的本地 SQLite 库、公开导入器与训练服务。没有读取个人健康导出，也没有调用外部模型。

## 先读实际月报

- [四分化月报](examples/split.md) 可以查到 16 个训练日、16 场、10 个动作和 132 个原组。后蹲 90 kg 三组各 6→9 次，罗马尼亚硬拉 85 kg 三组各 9→6 次，腿弯举第 6 档 3×12 持平。卧推每场仍是 32 次，首组 8→11，末组 8→6。缺少可配对的练前身体记录。下次原计划安排硬拉时，核对相同组位的实休和次数。
- [反弹与反例](examples/last_rebound.md) 的卧推第 1 组有 4 场、4 晚和 3 次相邻对照。前两次共同下降。最近睡眠从 420 缩短到 390 分钟，次数却从 8 回到 10。[同夜不同动作](examples/different_actions.md) 同时展示卧推 10→7 次和高位下拉 7→10 次。两例都不支持将一个动作的变化推广到全身。
- [连续加重](examples/load4.md) · [快捷四分化](examples/split_quick.md) · [末次补入睡眠](examples/month_end.md) · [缺开始时刻](examples/plan_no_start.md) · [腿日加一组卧推](examples/leg_plus_one.md)

这些文件为实际签发的完整 Markdown，技术证据在折叠区。仓库保留选例和操作截图。随附的本地验收包保留修前、修后全部 116 份月报、输入、冻结摘要、浏览器下载与截图。两个集合有复用输入，同名的 plan_no_start 分别是四组次数分布和三组睡眠对照，不是独立受试者。

## 四项用户任务

|任务|修前实际页面摘录|修后实际页面摘录|定位与保护性测试|
|---|---|---|---|
|身体关联|month_end 的“3 次回落中没有可比的睡眠对照。不能用部分或缺失的记录概括这些回落。”|“4 场中有 4 晚主睡眠在训练后补入或确认，仅供回看。同组位可用的练前睡眠对照为 0 次。”|[18 例及逐项分母](body.md) · [month_body_review](../../src/healthzip/workflows/month_body_review.py) · [test_batch_arrival_never_inflates_personal_baseline_or_strict_comparisons](../../tests/integration/test_monthly_body_429.py)|
|渐进超负荷|load4 的“杠铃平板卧推（合计外重60 kg，第 1 组）仅看记录”|“杠铃平板卧推 4×8，60→67.5 kg”，四场任务保持，累计加 7.5 kg，新重量只有 1 场，自报余力均为 2 次。|[20 例及额外反例](progress.md) · [recorded_progress](../../src/healthzip/workflows/recorded_progress.py) · [test_preserved_task_despite_increasing_weight](../../tests/integration/test_monthly_progress_429.py)|
|全身月报|split 显示“全月 16 场 132 组 · 当前胸大肌 4 场”，四个部位入口中没有腿日原组。|“16 天 · 16 场、10 个动作、132 组”，“按动作看 · 4 场 · 36 组”。点击硬拉即可查四场。|[40 例原组对照](strength.md) · [work_inventory](../../src/healthzip/workflows/work_inventory.py) · [test_declared_and_ordinary_share_only_the_report_inventory](../../tests/integration/test_monthly_inventory_429.py)|
|信息可读性|plan_no_start 的“杠铃平板卧推第 1 组分段看，最近 8→11 次”后逐组重复。|“前 3 组记录合计 24→26 次，首组 8→11 次，第 3 组 8→7 次，末组 8→6 次。”练前可看第 4 组差 2 次，录入仍落在第 1 组。|[界面、完整标题和耗时](browser.md) · [练前与工作台](entry.md) · [report_graph.js](../../src/healthzip/ui/report_graph.js) · [test_later_group_is_readable_without_promoting_missing_starts](../../tests/integration/test_workbench_starts_429.py)|

## 原组和证据怎么核对

|情景|月报修前|月报修后|11 月 23 日起的周报|
|---|---:|---:|---:|
|leg_control|36/36|36/36|本项未单跑周报|
|leg_plus_one|1/37|37/37|10/10|
|split|96/132|132/132|33/33|
|split_all_free|132/132|132/132|本项未单跑周报|

[compare.py](compare.py) 先核对两次生成参数，再从每例 raw.json 独立建表，检查图表行、图表标记、逐场目录、摘要和下载中的原组身份。核对 session_id、session_exercise_id、set_uuid、revision、值、口径、负荷单位、次数或秒、开始与结束时间。四分化按合成输入日程独立求和得到胸日 40、背日 24、腿日 36、肩日 32。肩日包含前束 12 和中束 20。腿日的 36 组留在未归属分区。周报另按日期重取原组集合，不把前月参考、中止或重复的目标入口计入本期。另有十月参考组的 E 和身体混合情景分别核对参考与当期。

- 以 split 的 11 月 26 日为例，硬拉原组 `51b2e415-22e6-51b4-bdec-4b93ba44525a` 修订 2 在修后本期工作组内。旧路径有了胸肌目标就不再建立普通动作分区，致使这一类记录只在底层资料可查。新版概览、按动作看、[逐场记录](screens/after-split-390-visits.png)、[原组弹窗](screens/after-split-390-visit-proof.png) 和下载均可追到 85 kg 三组各 6 次。此处以合成日程描述腿日，不给它自动指定肌肉。
- 在 last_rebound 的 after/body/last_rebound/body.json 中，health_sample:4 的原始修订摘要以 2a8b00fbe52c 开头。11 月 24 日上海时间 07:00 结束、07:05 已可见，早于 18:00 训练。该例 evidence[3] 配对 11 月 17 和 24 日的首组，原组分别为 `4eca5d29-e68c-501d-8a49-c3e581031667`、`ba30caab-2bf5-5bd4-9c0b-7f405d703034`，修订均为 2。与旧摘要对照见 [body.md](body.md)。最新反例进入未来核对问题，未改写前两次支持。月末补入和截止后不可见的对照分别为 4 晚回看、0 晚进入快照。
- [重开校验](verify_frozen.py) 在只读来源的临时副本上用现版 load_report 重开旧、新各 58 份。核验原文、签名、报告 ID、冻结摘要、多周期全文哈希和库表前后一致。两批各校验 13,076 个内容对象。[哈希回执](frozen.json) 按旧、新排序。本次 116 份采用单对象多周期存储。七条跨月跟进均保持原月报原文相同。

## 缺陷清单与反例

|根因|修复和核验|
|---|---|
|有部位目标时关闭普通动作读取，且同一物理序列的不同归属可能混用同一组引用。|并存读取，按成员集合分区，全身按 UUID 去重。随机日期、重量和器械标识的四场记录只更正末场，旧签发不变。等量置换、错单位和错实例均触发失败。见 test_assignment_of_one_visit_splits_a_physical_track_without_rewriting_the_past、test_other_records_keep_units_and_identity_and_cannot_masquerade_as_chart_marks。|
|快捷完成没有明确开始入口，练前比较把未知前序量与真实条件变化混在一起。|可选开始、撤销、离线重放和乐观修订。记录合计不授予严格资格。test_end_order_is_not_a_known_start_boundary 和 test_confirmed_equipment_does_not_hide_missing_starts_in_a_mixed_month 覆盖结束次序与未记开始。完整交互和七条跟进见 [entry.md](entry.md)。|
|换重后各负荷、各组位逐条占据摘要。缺组后可能接回先前序列。|用同一逐场投影列原组，缺位中断，保留首末组、反向变化及限制。只加末组、退回旧重、中间缺 RIR、同名同档不同器械均有独立保护。|
|事后睡眠只有缺失提示，最近反例和其他动作相反方向离开主要阅读区。|单列回看，按来源和修订核对共享身份，严格配对与解释各自保留。不同日、不同设备、休息同时变短、截止后到达和睡眠确认撤销分开核验。|
|选择目标曾阻断补充条件，且未提交选择可能沿用到下一次。|目标单独声明，不赋予已确认条件、计划或解剖贡献。实测五个目标加一个不指定，刷新后核对。|
|原生页面载荷可用时仍可能因脚本中类似标签的比较符被过滤而不绘图。|在浏览器重现后修正，保留 test_reader_script_has_no_tag_like_comparisons。无身体数据时仅显示缺项，不为不存在的身体来源提供虚假入口。|
|仅有 Workout 时没有导入场数。初次改动又重复提示缺少工作组。|标准 ZIP 重复导入返回 completed、already_imported，两次均为 4 场运动、0 场逐组训练、0 组。另按实际到达时刻之后签发，核对[首屏](watch/workouts.png)、[下载](watch/month.md)、[进入训练页](watch/training.png)。|
|导入器循环变量 field 遮蔽同名导入。|任务包对应的 Ruff 0.17.7 在原始 apple_xml.py 第 461 行复现 F402。局部更名为 child_kind。未调整忽略规则，导入、重复导入、增量回填回归通过。|

## 阅读与耗时

[修前修后截图、标题全文和逐例操作耗时](browser.md) 与 [实测 JSON](browser.json) 分开报告签发字数、默认展开区域的 DOM 可见字数和下载字数。load4 的标题从 451 字变为 21 字，签发发现从 879 字变为 94 字，“跨场记录不足”从 16 次变为 0 次。split_quick 标题 76→17 字，签发发现 3,496→121 字，“暂不比较同条件表现”从 33 次变为 1 次。load3 标题从 215 字变为 29 字，换重后 8→9 次直接可见。

在 390 px 的六个标准情景中，默认可见文字从 925→583 字（load4）、5,098→1,019 字（split_quick）。split 恢复未归属动作并增加目录后，默认可见文字 926→1,291 字，下载从 70,510→92,022 字。首次打开中位数 2.375→1.926 秒，重开 0.811→0.807 秒。图表选择 0.138→0.184 秒，原组 0.103→0.114 秒，下载 0.067→0.071 秒，重复下载 0.115→0.222 秒。对照共用机器、浏览器和缓存顺序，每情景每视口每版本只采一次，后台任务负载有变化。这组数据不证明稳定加速。大报告仍有继续优化空间。

## 验证与复跑

Python 3.11.7，Streamlit 1.67，Node 20.19.5，Chromium 159.0.8154.6。包内的 CHECKSUMS.sha256 逐项检验 260 个文件。任务包未改动。独立基线工作树先运行下列七步，最后一步退出 1，唯一两项失败为 leg_plus_one、split，各漏 36 组。新增测试先在旧版观察到 E 情景丢组、新目标缺失、身体与进展阅读失败。诊断阶段全量一度有 9 个失败，涉及睡眠来源资格、共用证据、上下文、组前完成量、下载分区和界面脚本。修复后原断言保留，定向复查 28 项通过。

|实际验证|退出码与结果|
|---|---|
|下列完整任务包流程，两个独立输出目录|七步各 0。40 个训练情景共 206 场 1,093 组，18 个身体对照共 264 个当月组。第二次用 verify_results.py 两参数重核输入、摘要、覆盖与主图数，退出 0。独立两次应用 compare.py，除每次新签发的文件哈希外，逐项结果相同。|
|compare.py、verify_frozen.py、watch.py|各 0。旧版缺陷可复现，新版原组集合、签发与下载、七条跟进、标准 ZIP 黑盒入口均符合上述证据。|
|受影响回归与新增测试|首轮 166 项、后续 100 项、最终库存 7 项、图表接口 4 项，均为退出 0。批次有重叠。|
|仓库完整 pytest 分片|退出 0。[收集与执行回执](pytest.json) 中 4,954 项全部通过，失败、跳过、预期失败、意外通过、漏跑、重复、未完成均为 0。包含周月报、录入、同步、历史、旧报告、睡眠 ZIP、模型替身、无网络、缓存与异常回退。执行前后代码哈希相同。|
|[模型开关补充对照](model_check.py)|独立 pytest 退出 0，1 项通过。受控本地替身被调用一次。目标外高位下拉 ID 与原组未进胸肌请求，两次签发的工作组、分母、逐组条件、身体配对、证据、图表和摘要相同。|
|Ruff 0.17.4 和 0.17.7|各退出 0，src、tests、tools、app.py 与本次验收脚本均无发现。|
|Node|两个脚本语法检查各 0。训练组件 24 项通过，0 失败、0 跳过。|
|Chromium 实际绘制|月报旧版 18 和新版 27 个视口、练前与工作台 13 条路径、仅 Workout 月报 1 条路径全部完成。月报 90 份首次与再次下载均精确相等。移动端为触控模拟。|

在两个独立检出中分别激活对应项目环境，设置 KIT 为解压后的 replay 目录。每次使用新目录。BASE 指向修前生成目录，OUT 指向修后。重开检查需保留原目录与 inode。交付包按要求不带数据库。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export PYTHONDONTWRITEBYTECODE=1 STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
OUT="$(mktemp -d)"
python3 "$KIT/strength_replay.py" "$OUT/strength"
python3 "$KIT/routes.py" "$OUT/strength"
python3 "$KIT/followup.py" "$OUT/strength"
python3 "$KIT/entry.py" "$OUT/strength"
python3 "$KIT/verify_results.py" "$OUT/strength"
python3 "$KIT/body_replay.py" "$OUT/body"
python3 "$KIT/check_focus.py" "$OUT/strength" "$OUT/body"
```

在修后检出执行以下命令。浏览器需 Playwright、可用的中文字体及 Chromium。CHROME 可指定浏览器可执行文件。对照截图使用同一 decision_browser_429.py，将第一个参数换为基线项目目录、第二个参数换为 BASE 并另指定输出目录。附加长动作名使用仓库 decision_428.month.replay 的 generate 在单独阅读副本下生成 long，不加入 40 例集合。练前复跑方式见 [entry.md](entry.md)。

```bash
DEST="$(mktemp -d)"
python artifacts/decision_429/compare.py "$BASE" "$OUT" > "$DEST/comparison.json"
python artifacts/decision_429/verify_frozen.py "$BASE" "$OUT" > "$DEST/frozen.json"
python artifacts/decision_429/watch.py "$OUT" "$DEST/watch"
python tools/decision_browser_429.py . "$OUT" "$DEST/browser"
python tools/decision_entry_browser_429.py "$OUT/strength" "$DEST/workbench"
python -m pytest -q -p no:cacheprovider --tb=short tests/integration/test_*429.py tests/integration/test_import_and_analysis.py tests/integration/test_apple_revision_visibility_425.py tests/integration/test_apple_reconciliation_425.py tests/integration/test_report_graph_interface_423.py
python -m pytest -q -p no:cacheprovider --tb=short artifacts/decision_429/model_check.py
python tools/monthly_pytest_shards.py --workers 24 --output "$DEST/pytest"
ruff check src tests tools app.py artifacts/decision_429
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/*check.cjs
git diff --cached --check
```

## 差异、边界与回退

[设计及回退说明](../../docs/training_decision_429.md) 列明版本与数据边界。未做数据库迁移。工作区开始时已有三份删除项 HealthZIP_Codex_Master_Redesign_Prompt_20261122.md、IMPLEMENTATION_PLAN.md、IMPLEMENTATION_STATUS.md，四份未跟踪 PDF，以及 artifacts/v171_phase0/revision-20261206/ 和 docs/v171_phase0_audit_revision-20261206.md，全部留在原处，未纳入提交。没有提交任务包、真实数据、临时日志或数据库。工作台文本在仓库副本仅去掉行尾空格，原始浏览器证据在本地包内保留。以下为源代码、测试与工具的 git diff --cached --stat，完整提交差异可用 git show --stat 查看。

```text
 src/healthzip/analytics/cross_target_report.py     |  11 +-
 src/healthzip/analytics/muscle_exposure.py         |   2 +-
 src/healthzip/analytics/muscle_judgment.py         |  79 ++-
 src/healthzip/analytics/report_observations.py     |   6 +-
 src/healthzip/analytics/sleep_strength.py          |  37 +-
 src/healthzip/analytics/training_associations.py   |  17 +-
 src/healthzip/analytics/weekly_observations.py     |  40 ++
 src/healthzip/importers/apple_xml.py               |   4 +-
 src/healthzip/training/anatomy.py                  |   4 +-
 src/healthzip/training/free_recording.py           |   4 +-
 src/healthzip/training/mapping_contract.py         |   2 +-
 src/healthzip/training/muscle_target_registry.json |  84 +++-
 src/healthzip/training/ontology.py                 |   7 +-
 src/healthzip/training/sequence_review.py          |   7 +-
 src/healthzip/training/session_review_reading.py   |  79 ++-
 src/healthzip/ui/assets/glass.css                  |   6 +
 src/healthzip/ui/assets/report_graph.css           |  38 ++
 src/healthzip/ui/report_graph.js                   | 114 ++++-
 src/healthzip/ui/report_graph.py                   |   7 +-
 src/healthzip/ui/report_observations.py            |  12 +-
 src/healthzip/ui/sequence_review.py                |   7 +
 src/healthzip/ui/strength_component/workbench.css  |   3 +
 src/healthzip/ui/strength_component/workbench.js   |  81 +++-
 src/healthzip/ui/training_bridge.py                |  61 ++-
 src/healthzip/ui/training_page.py                  |  23 +-
 src/healthzip/workflows/month_body_review.py       | 353 ++++++++++++++
 src/healthzip/workflows/multi_period.py            |  44 +-
 src/healthzip/workflows/observation_prose.py       |  34 +-
 src/healthzip/workflows/period_report.py           |  32 +-
 src/healthzip/workflows/recorded_progress.py       | 534 +++++++++++++++++++++
 src/healthzip/workflows/report_catalog.py          |   2 +-
 src/healthzip/workflows/report_graph.py            |  16 +-
 src/healthzip/workflows/report_objects.py          |   2 +
 src/healthzip/workflows/report_reading.py          |  57 ++-
 src/healthzip/workflows/report_synthesis.py        | 191 +++++---
 src/healthzip/workflows/work_inventory.py          | 349 ++++++++++++++
 tests/integration/test_monthly_body_429.py         | 270 +++++++++++
 tests/integration/test_monthly_inventory_429.py    | 263 ++++++++++
 tests/integration/test_monthly_progress_429.py     | 309 ++++++++++++
 tests/integration/test_workbench_starts_429.py     | 288 +++++++++++
 tests/training/strength_picker_events_check.cjs    |  51 ++
 tools/decision_browser_429.py                      | 180 +++++++
 tools/decision_entry_browser_429.py                | 369 ++++++++++++++
 43 files changed, 3879 insertions(+), 200 deletions(-)
```

**已验证**　上述合成输入、真实服务链路、旧签发重开、浏览器页面和下载。对照支持可读性、覆盖与证据边界的判断。

**已实现待验证**　实体手机、Safari、浏览器原生 200% 缩放、真实设备长期使用和大规模数据性能。320 px 验证使用根字号 200%，放大后需要纵向滚动。

**未完成**　未进行真人可用性研究、临床或训练效果研究、真实外部模型调用、线上部署和实库回滚演练。这些都不在合成回放能证明的范围内。

**受阻**　本次规定的本地重放、全仓回归和 Chromium 操作没有剩余阻断项。真实设备、真实个人数据和长期观察不在本次测试环境内。
