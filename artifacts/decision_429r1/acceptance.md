# HealthZIP 4.29.1 独立复核与修复验收

2026-12-17 · DonJonMao/apple · feat/healthzip-monthly-v3 · 本地验证 · 全部为合成数据

**新签发月报的受限日期通过复核。** 11 月 10 日卧推第 3 组有不适，11 月 17 日只注明为何不能与前一次比较。两条涉及受限原组的比较仍然中断。旧签发原文保持不变，重开 4.29.0 仍会读到它当时的错误日期。需要正确日期时请查看 4.29.1 新签发的报告。

[打开逐例对照](index.html) · [直接读新版 11 月月报](examples/restriction_middle-after.md) · [桌面图表](screens/web2-restriction_middle-1440-default.png) · [手机原组](screens/web2-restriction_middle-390-event.png)

## 复核方法和结果

对照提交为 `3334f438620d9b72bec20baae9bddc544f663f76`。启动时工作区 HEAD、目标远端分支一致。验收在提交前完成，未合并或部署。只在独立临时库重放，未访问个人数据，未调用外部模型。截止为上海时间 2026-12-02 12:00，月报统计 2026 年 11 月。

- 校验追加包 159 个文件。先运行包内检查，再从基线代码生成 40 个训练情景、18 个身体对照、28 个追加情景。追加 28 例及 load4 的输入和签发摘要与包内一致。
- [修前门禁](evidence/gate-before.log)复现 5 条日期和 5 条摘要失败，涉及两类问题。先用独立仓库测试复现，再改生产代码，未更改旧测试或包内预期。[修后门禁](evidence/gate-final.log)为 0 项失败。
- 86 对报告的当期原组共 2,364 个，按训练、身体、追加分别为 1,093、264、1,007。对照样本有重复。按动作、日期、时刻、组位、修订、负荷、实绩、单位、余力、实休、记录方法、疼痛、质量及比较资格逐项核对。图表行与当期来源引用集合一致。混合身体情景另有 36 个窗口外参照标记，单独保留。[逐例哈希与覆盖](evidence/coverage.json)
- 腿日加卧推 37/37 组，四分化 132/132 组。未指定部位的后蹲、罗马尼亚硬拉、俯卧腿弯举各 12 组，在“按动作看”独立可查。快速记录情景保留全部 10 动作、132 组的独立目录及条件待确认提示。[四分化原组](screens/original2-split-390-visit-proof.png)

## 1　受限事件与比较中断

原先比较任一端受限都会把原因挂在后一行，汇总又用了该行日期。现在事件携带原组、修订、时刻、场次、动作实例、组位及实际状态。每条中断另外保存两端和受限端。当前状态与历史待复核分别处理。

修前签发原句

> 胸大肌｜1 项部分组位待核对。杠铃平板卧推（第 3 组），部分组不可比，仅看最近可比段，最后 2 场均为 8 次。杠铃平板卧推（第 1 组），4 场均为 8 次。杠铃平板卧推（第 2 组），4 场均为 8 次。杠铃平板卧推，11/10 条件待确认或实绩不可比较，按原组查看。杠铃平板卧推，11/17 不适、动作质量受限。

修后签发原句

> 胸大肌｜1 项部分组位待核对。杠铃平板卧推（第 3 组），部分组不可比，仅看最近可比段，最后 2 场均为 8 次。杠铃平板卧推（第 1 组），4 场均为 8 次。杠铃平板卧推（第 2 组），4 场均为 8 次。杠铃平板卧推，11/10 第 3 组不适、动作质量受限。杠铃平板卧推，11/17 上次（11/10）第 3 组受限，这次不与上次比较。

下面的旧错指栏只列错误归属。末场本来正确，仍保留末场提示。各行均为 2026 年 11 月，引用属于本次修后重放库。不同独立库生成的 UUID 不同。

| 情景 | 真实日期 | 旧错指 | 新归属 | 原组及修订 | 中断数 |
|---|---|---|---|---|---:|
| restriction_none | 无 | 无 | 无 | 无 | 0 |
| restriction_first | 11/03 | 11/10 | 杠铃平板卧推 第 3 组，11/03 | 7fee0fe3-2250-57a7-9bd8-fe1d44d380e2 · r2 | 1 |
| restriction_middle | 11/10 | 11/17 | 杠铃平板卧推 第 3 组，11/10 | d4804c3c-3d6c-5f48-b91d-57d399fda082 · r2 | 2 |
| restriction_third | 11/17 | 11/24 | 杠铃平板卧推 第 3 组，11/17 | e266cc10-0bdf-508c-ba35-6bacdd75fda1 · r2 | 2 |
| restriction_fourth | 11/24 | 无 | 杠铃平板卧推 第 3 组，11/24 | d9bbf223-8e1f-5857-a633-0609dd6ecae3 · r2 | 1 |
| old_limit | 11/03 | 11/10 | 杠铃平板卧推 第 3 组，11/03 | 68b51c88-2197-51fe-9c40-fbba82eaa915 · r2 | 1 |
| older_limit | 11/05 | 11/12 | 杠铃后蹲 第 3 组，11/05 | 0bfb93cb-0a63-5efe-a035-e17c2af94657 · r2 | 1 |
| last_limit | 11/26 | 无 | 杠铃罗马尼亚硬拉 第 3 组，11/26 | b8c9e358-2f7c-5920-b671-b56a14f4441d · r2 | 1 |

11/10 原组的实际时刻为 18:11，场次 2，动作实例 `7ddf4362-4d83-534c-a554-693302034164`。11/03 第 3 组 `607a2f00-8702-505e-a9bd-784a624d02da` 与 11/10 之间的比较已中断。11/17 第 3 组 `2e8d5fee-64bd-586c-bc16-965b184df576` 也不与 11/10 比较。11/17 实绩为 8 次，无不适、技术正常，表中仍合计 24 次。[全部日期和端点](evidence/dates.json) · [点击后场的实测截图](screens/web2-restriction_middle-320-interruption.png)

12 月 5 日另起同动作，练前明确无不适、疲劳 0。修前练前提示如下。

> 杠铃平板卧推，11/10 18:11 第 3 组不适、动作质量受限，本动作暂停进阶。最近可比完成在 11/24 18:11，8 次（60 kg）。先处理当天状态，不为复测追次数。

修后练前提示如下。

> 杠铃平板卧推，历史记录 11/10 18:11 第 3 组不适、动作质量受限，本动作暂停进阶。最近可比完成在 11/24 18:11，8 次（60 kg）。后一次记录的停止原因未确认。先核对本场感受和热身反应。

四个历史受限情景均保持禁止进阶，状态由 restricted 改为 history_pending，无事件对照仍为 conditional。未填停止原因的后续记录不能自动解除限制。另测补齐有效复核、真实当天不适优先及旧建议重开。[五组练前对照](evidence/preflight.json)

## 2　动作进展与全身概览

先按动作和实际组位重建每场完成序列，保留同一组引用，再组成部位和全身摘要。新重量场次数只提示一次，统一条件按作用范围合并。各场分布、换设备、缺组、计划、复测、限制、负荷反转及每组证据继续可查。下表为字符串字符数，屏幕截图另列。

| 情景 | 胸部标题 | 签发发现 | “跨场记录不足”次数 |
|---|---:|---:|---:|
| load4 | 21 → 21 | 94 → 94 | 0 → 0 |
| one_fly | 460 → 43 | 923 → 136 | 17 → 0 |
| load_fly | 523 → 41 | 954 → 142 | 16 → 0 |
| one_back | 21 → 21 | 898 → 136 | 17 → 0 |
| load_back | 21 → 21 | 930 → 142 | 16 → 0 |
| split_load | 599 → 67 | 1903 → 454 | 16 → 0 |

one_fly 修前签发中的连续两句

> 杠铃平板卧推（合计外重60 kg，第 1 组）（仅 1 场），3 日 记录 8 次，跨场记录不足。杠铃平板卧推（合计外重60 kg，第 2 组）（仅 1 场），3 日 记录 8 次，跨场记录不足。

修后签发原文

> 11/03 至 11/24 杠铃平板卧推 4×8，60→67.5 kg。4 场均完成 4×8。合计外重67.5 kg 在所列场次中仅 1 场。记录重量增加 7.5 kg。跨负荷不判同重升降。各组自报余力均为 2 次。11/24 绳索夹胸 仅 1 场，第 4 档，12 次。

6 个对照中每份卧推结论均可追到自己的 16 条训练组。单次夹胸另有 1 组。下载中每份仅有一次新重量样本限制。浏览器首轮发现 5 个多动作情景的概览、部位层仍重复此限定。修复后以相同原组集合和签发限定句为准，展开逐场目录仍只展示一次。[窄屏截图](screens/web2-one_fly-390-default.png) · [11 份签发对照和条件来源](evidence/progress-signed-checks.json)

## 3　身体对照的实际方向

保留原有配对资格、支持数、反例和缺失原因。逐条记录睡眠和实绩的方向，互斥分类计数合计等于有效配对数。摘要在同动作第 1 组引用 4 晚、3 对记录，其他组位仍可核对，未将同晚重复累计。原 18 个身体情景的 66 个序列均复核了资格与反例，含混合、晚到、截止后隔离。同步变化无法确定原因、恢复状态或加重资格。

**rise_sleep**

修前原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，0 次共同变化、0 次反例。练前身体记录只作背景，不能据此判断恢复或解释全部变化。

修后原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，3 次睡眠与次数都增加。睡眠 390→480 分钟，实绩 7→10 次。不能确定原因。

**flat_sleep**

修前原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，0 次共同变化、0 次反例。练前身体记录只作背景，不能据此判断恢复或解释全部变化。

修后原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，3 次睡眠与次数都持平。配对记录均为 445 分钟、10 次。不能确定原因。

**neutral_some**

修前原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，1 次共同变化、0 次反例。1 次回落与睡眠缩短共同出现。不能确定原因。

修后原文

> 杠铃平板卧推第 1 组，4 场、4 晚。3 次相邻睡眠对照中，睡眠缩短与次数下降有 1 次共同出现，2 次睡眠与次数都增加。不能确定原因。

[身体来源、修订与分组](evidence/sleep.json) · [手机睡眠入口](screens/web2-rise_sleep-390-sleep.png) · [桌面睡眠入口](screens/web2-rise_sleep-1440-sleep.png)

## 4　实休与余力

**split_effort**

修前原文

> 11/02 至 11/23 杠铃平板卧推 合计外重60 kg，4 组各 8→11 次。

修后原文

> 11/02 至 11/23 杠铃平板卧推 合计外重60 kg，4 组各 8→11 次。各组自报余力减少 3→0 次。

**split_rest**

修前原文

> 11/02 至 11/23 杠铃平板卧推 合计外重60 kg，4 组各 7→10 次。

修后原文

> 11/02 至 11/23 杠铃平板卧推 合计外重60 kg，4 组各 7→10 次。第 2、3、4 组实休 180→360 秒。

余力来自 4 场的 16 组，自报值依次为 3、2、1、0。实休仅用第 2 至 4 组的 12 条手记，依次为 180、240、300、360 秒。首场第 2 组为 `9ea6ea0a-34cc-5972-88b4-503c099c107a`，修订 2。不以推算间隔代替手记，缺失、部分覆盖或方法变化分别注明。[实休截图](screens/web2-split_rest-320-default.png) · [余力截图](screens/web2-split_effort-390-default.png)

## 验收与未验证项

| 检查 | 结果 |
|---|---|
| 原 40 + 18 | strength_replay、routes、followup、entry、verify_results、body_replay、check_focus 全部完成，[原验收脚本](evidence/after-focus.log)失败 0 项 |
| 追加 28 | extra_429、inspect_views、verify_extra --gate 全部完成，14 份 AppTest 输出已与签发图表对照 |
| 新增 57 项 | 日期 16、练前 3、动作和执行条件 26、身体 12，独立于外部任务包。含不适单独、技术单独、双端、未知、同日多场、跨月、跨周、跨午夜、更正及撤销 |
| 相关测试 | [120 项通过](evidence/affected.log)，包括原 63 项及本轮 57 项。练前与决策相关另跑 168 项。各批次与全量有交集 |
| 完整 pytest | [5,011 项全部通过](evidence/pytest.json)，28 个分片。收集、执行、结束的节点完全一致，无遗漏、重复、跳过或失败。源码快照未变。已有一条 pytest 的 record_property 与 JUnit xunit2 兼容性警告 |
| 前端 | 两个修改的 JS 文件通过 node --check，[24 项 Node 测试](evidence/node-final.log)通过 |
| Chromium 159.0.8154.6 | [114 组实测](evidence/browser.json)，28 个追加情景、7 个原情景、3 个旧版情景各用 320、390 和 1440 像素。手机视口用触屏模拟，桌面用键盘及鼠标。原 7 个情景另在 320 像素放大字体至 200%。未见页面横向溢出或脚本错误。下载及刷新后重复下载共 135 份，逐字节匹配签发文件 |
| 入口与定位 | 追加情景逐份点击标题。受限入口、逐场按钮、受限表行各 21 次，后场中断 15 次，睡眠入口 9 次。弹窗检查先显示的原组、其余可展开原组、日期、动作、修订与返回焦点。睡眠另核对分钟、样本引用和修订哈希。加重和条件情景核对概览及末场。原四分化切换到“按动作看”并打开罗马尼亚硬拉 |
| 历史一致性 | [86/86 重开一致](evidence/legacy.json)，核对 4,387,236 字节原文、摘要、账本和 19,605 条历史内容对象。restriction_middle、one_fly、rise_sleep 在旧库副本重签，新旧 ID 分离，旧报告和原始记录未被覆盖 |
| Ruff | [应用与测试工具检查](evidence/ruff-final.log)通过。**整仓扫描未通过**。历史 artifacts 3,082 条、旧执行包 34 条、specs 1 条，共 3,117 条。与 3334f438 的[诊断输出哈希](evidence/ruff-root.json)相同，未改动历史材料 |
| 边界 | 未做实体手机、Safari、原生应用、个人数据、长期训练效果或医学有效性验证。浏览器测试只覆盖所列操作。未追溯日期问题最早引入版本。没有证据说明历史原始数据库被改写 |

本地使用 Python 3.11.7、Streamlit 1.67.0、pytest 9.2.0、Ruff 0.17.4、Node 20.19.5。包内原作者记录的 Python 和 Streamlit 分别为 3.12 及 1.68.0。两边的合成基线发现、失败明细相符。

新签发使用 joint-period-report-4.29.1、calendar-multi-period-1.13、working-set-graph-8、observation-reading-15、report-reading-view-17、month-body-review-2。兼容旧版图表读取。练前同步更新 current-training-2.8.1、session-review-action-1.8.1、training-state-scope-5、pretraining-reading-12。日报版本未改。

### 执行命令

在仓库根目录、项目虚拟环境中执行。以下变量分别指原任务包 replay、追加包解压目录和本次新建的合成输出目录。浏览器依赖本地 Chromium。仓库回归不需要任务包。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
for script in strength_replay routes followup entry verify_results; do
  python "$REPLAY/$script.py" "$OUT/strength"
done
python "$REPLAY/body_replay.py" "$OUT/body"
python "$REPLAY/check_focus.py" "$OUT/strength" "$OUT/body"
python "$KIT/scripts/extra_429.py" "$OUT/extra"
python "$KIT/scripts/inspect_views.py" "$OUT/extra"
python "$KIT/scripts/verify_extra.py" "$OUT/extra" --gate
python -m pytest -q -p no:cacheprovider --tb=short tests/integration/*429*.py
python tools/monthly_pytest_shards.py --output "$OUT/full" --workers 28
node --test tests/training/*.cjs
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
python tools/report_navigation_429r.py "$OUT/extra" "$OUT/web" $(find "$OUT/extra" -mindepth 1 -maxdepth 1 -type d -printf '%f ')
python tools/decision_browser_429.py "$PWD" "$OUT" "$OUT/original" load4 split split_quick different_actions month_end plan_no_start leg_plus_one
ruff check --no-cache src tests tools app.py
ruff check --no-cache . --output-format concise
```

## 签发文件

以下均为实际生成的原文。本地完整交付 ZIP 内 before、after 各含 86 份月报和对应合成证据。browser 目录含全套截图、回执及实际下载。code 目录含补丁和源码。未收录数据库、个人文件、外部模型或项目依赖。

| 情景 | 4.29.0 | 4.29.1 |
|---|---|---|
| restriction_middle | [修前](examples/restriction_middle-before.md) | [修后](examples/restriction_middle-after.md) |
| one_fly | [修前](examples/one_fly-before.md) | [修后](examples/one_fly-after.md) |
| rise_sleep | [修前](examples/rise_sleep-before.md) | [修后](examples/rise_sleep-after.md) |
| older_limit | [修前](examples/older_limit-before.md) | [修后](examples/older_limit-after.md) |
| split_effort | [修前](examples/split_effort-before.md) | [修后](examples/split_effort-after.md) |
| split_rest | [修前](examples/split_rest-before.md) | [修后](examples/split_rest-after.md) |
| split_load | [修前](examples/split_load-before.md) | [修后](examples/split_load-after.md) |
| leg_plus_one | [修前](examples/leg_plus_one-before.md) | [修后](examples/leg_plus_one-after.md) |
| split | [修前](examples/split-before.md) | [修后](examples/split-after.md) |
| flat_sleep | [修前](examples/flat_sleep-before.md) | [修后](examples/flat_sleep-after.md) |
| neutral_some | [修前](examples/neutral_some-before.md) | [修后](examples/neutral_some-after.md) |

## 本地改动清单

共 21 个生产文件、4 个新增集成测试文件、1 个新增浏览器工具。验收材料另存于本目录，补丁仅含下列文件。

- `src/healthzip/analytics/report_observations.py`
- `src/healthzip/training/current.py`
- `src/healthzip/training/daily_decisions.py`
- `src/healthzip/training/daily_history.py`
- `src/healthzip/training/session_review_reading.py`
- `src/healthzip/training/state_scope.py`
- `src/healthzip/ui/report_graph.js`
- `src/healthzip/ui/report_graph.py`
- `src/healthzip/ui/report_observations.py`
- `src/healthzip/ui/strength_component/workbench.js`
- `src/healthzip/workflows/month_body_review.py`
- `src/healthzip/workflows/multi_period.py`
- `src/healthzip/workflows/period_report.py`
- `src/healthzip/workflows/recorded_progress.py`
- `src/healthzip/workflows/report_attempts.py`
- `src/healthzip/workflows/report_catalog.py`
- `src/healthzip/workflows/report_graph.py`
- `src/healthzip/workflows/report_objects.py`
- `src/healthzip/workflows/report_reading.py`
- `src/healthzip/workflows/report_synthesis.py`
- `src/healthzip/workflows/work_inventory.py`
- `tests/integration/test_composed_progress_429.py`
- `tests/integration/test_history_scope_429r.py`
- `tests/integration/test_monthly_sleep_directions_429r1.py`
- `tests/integration/test_restriction_provenance_429r.py`
- `tools/report_navigation_429r.py`
