# HealthZIP 4.27 · 独立审核入口

[离线对照页](index.html) · [六方向与 U01–U10 验收表](acceptance.csv) · [任务书](input/HealthZIP_427_Reports_Pretraining_Codex.md) · [原始合成输入](input/cases.json) · [本轮源码和测试清单](evidence/files.txt) · [全量测试](evidence/tests.json)

GitHub 网页可直接阅读下方 Markdown、PNG 和 JSON。离线时保留整个目录层级，打开 `index.html`。对照页默认显示主线 A，共 20 个场景，可打开原尺寸截图与完整签发原文。原件中的历史断言可能包含修前缺陷。全部训练者、动作实绩、计划和身体记录均为合成。

[断网核验](evidence/offline.json)在 390、320 和 1440 像素宽度分别切换了 20 个场景，核对 151 个本地引用，未发现缺图、页面报错、横向溢出或外部请求。脚本另将随附的 34 份周月报原文字节与各自浏览器下载、重开回执交叉比对。十份新月报的合计行有签发时产生的行尾空格，本目录的 Git 属性对这些原件保留空格，避免影响校验。解压交付 ZIP 后可在根目录运行 `sha256sum -c SHA256SUMS`，或进入本目录核对仅含验收材料的[校验清单](SHA256SUMS)。

## 从第一页追到下一份周报

| 阅读顺序 | 4.26 实际原文 | 4.27 实际原文 | 首屏与依据 |
|---|---|---|---|
| ① 11/23–29 周报 | [修前](reports/old/baseline-week.md) | [修后](reports/new/baseline-week.md) | [修前首屏](web/old/baseline/week-390/first.png) · [修后首屏](web/new/baseline/week-390/first.png) · [行动原组](web/new/baseline/week-390/action.png) · [展开持平](web/new/baseline/week-390/held.png) |
| ② 11 月月报 | [修前](reports/old/baseline-month.md) | [修后](reports/new/baseline-month.md) | [修后首屏](web/new/baseline/month-390/first.png) · [五场明细](web/new/baseline/month-390/distribution.png) · [核算 32 次](web/new/baseline/month-390/total4.png) · [原始记录](reports/new/baseline-sets.json) |
| ③ 12/05 练前 | [修前](pre/before/baseline-390/signed.txt) | [修后](pre/after/baseline-390/signed.txt) | [首组与末组](pre/after/baseline-390/first.png) · [按钮落点](pre/after/baseline-390/land.png) |
| ④ 快捷录入 11、8、7、8 | [修前](web/old/eight/week-390-menu/download.md) | [修后](web/new/eight/week-390-menu/download.md) | [新周报](web/new/eight/week-390-menu/first.png) · [两端原组](web/new/eight/week-390-menu/action.png) · [再练前](pre/after/eight-390/first.png) |
| ④ 末组改成 5 次 | [修前](web/old/five/week-390-menu/download.md) | [修后](web/new/five/week-390-menu/download.md) | [新周报](web/new/five/week-390-menu/first.png) · [录入回读](follow/browser/after/five/quick.json) |
| ④ 只完成首组 | [修前](web/old/early/week-390-menu/download.md) | [修后](web/new/early/week-390-menu/download.md) | [第 4 组仍待观察](web/new/early/week-390-menu/first.png) · [录入回读](follow/browser/after/early/quick.json) |

同一套 A 输入独立建库分支。每份签发的 UUID 和修订只在该库内核对。B 三条均通过正式训练工作台录入、结束，再由菜单生成新周报。各自的原周月签发与新报告下载摘要见[逐库核验](follow/downloads.json)。A 按附件原时钟在上海时区 11/30 23:59:59 签月报，月历窗终点 12/01 00:00 不含，观察时间截止签发所选时点，实绩末日为 11/26。未补最后一秒或空白日期。

## 六项验收

| 方向 | 修前现象与根因 | 本轮实测与对照 |
|---|---|---|
| P0 跟进 | 签发中的多组背景能盖过行动指向。两次未知开始时刻曾因空值相同被认作可比。 | [2×2×2 与部分完成](follow/replay-after.json)均定位第 4 组。两端时刻齐全能读出多 2 次或少 1 次，休息缺项仍限制更新。两端都缺时不推定此前完成量。空周、迟录、订正、双来源、无来源见[20 组独立变体](follow/README.md)。 |
| P0 练前 | 计划边界只影响部分提示，后组和页面又作独立推断。长列表盖住身体信息。 | [次组改为 5–7 次](pre/after/different-390/first.png)后，上次 8 次只作参考。首组仍按 8–12 次定位。[短睡](pre/after/short-390/first.png)与此前三晚中位数同屏。疲劳、未评、睡眠缺项与计划各类边界见[练前审阅](pre/README.md)。 |
| P0 数据证据 | 被阻断的比较缺少单独的展示值，标题据此误称未填。 | 换重弹窗[修前](web/old/break/week-390/last.png)和[修后](web/new/break/week-390/last.png)可读两端各自的负荷和次数。[下载](reports/new/break-week.md)不算严格差值。旧签发原件继续走原版本。 |
| P1 周报 | 按组逐行拼接，把持平项与关键变化同等呈现。 | 11 对中先看两处变化，9 对可展开。最近 11→9 与上周同期中位数 8 对本周 9 分开。[上周截至周三与周日](evidence/new.json)参照分别为 12、11。3 个动作 12 组均多 1 次可合并。 |
| P1 月报 | 缺每场组位向量。末两次余力持平遮住整段变化。新重量下的复核行动相同。 | 五场平板均为 32，前三组 24→26，末组 8→6。六场同次数能分别看到[更轻松](reports/new/plateau_easier-month.md)与[更吃力](reports/new/plateau_harder_stable-month.md)。加重后[提高](reports/new/step-month.md)、[持平](reports/new/step_plateau-month.md)、[回落](reports/new/step_rebound-month.md)行动不同。[经典转折](reports/new/m01-month.md)保留月中位数与睡眠反例。 |
| P1 阅读和交互 | 长标题、通用原组入口与默认首组容易分散焦点。 | 正式页面提供按任务的逐场表、切换参照、原组与修订、行动落点、键盘返回及大图解压失败时的文字入口。[浏览器实测](web/README.md)与[逐次回执](web/receipts.json)可交叉核对。 |

同一动作的按场合计只消费可核实的工作组。缺组、额外组、不同器械或负荷、非次数和执行受限分别处理，实际场次的完整合计不跨断点比较。未明确计划的记录限定为已记组。余力只对精确自报和有效序列给方向，保留 0、限定值、RPE 与缺项。单场仅一条工作组且无其他冲突或中止时，可据独立场次记录比较实记值，未用推算间隔补开始时间。不同部位共用的物理组不累加为新的总组数。无新增肌肉增长、恢复概率、调重或疼痛判断。

## 证据与失败修复

- 受评与开发起点均为 `21f2a0187ddc88d13a6d5c6e67d6b589a1e5bd5b`。开始时暂存区为空，原有工作区 18 项变动在本轮路径外。隔离副本重跑附件，旧摘要与包内结果逐字节相同。附件 ZIP SHA-256 为 `ef11fd74275f23208f56f27705d042a1ffa1804ea1df9f92f68cf9c3cb027df7`。任务书和输入脚本原样保留。
- [预期](expectations.md)先于修改。[旧服务结果](evidence/old.json)和[新服务结果](evidence/new.json)分别含 25 个周报、29 个月报、20 个练前、2 个主线和 9 个跟进，存在重叠。运行成功只说明可重放。[验证脚本](validate.py)另以只读 SQL 导出的组值和修订校验。最终 75 份签发中查验图点 1,278 次，复算 114 对最近实绩、108 对同期中位数、398 个按场合计，另有 6 处未合计均有原因。[逐件结果](evidence/recompute.json)按签发计数，含相同实绩的重复引用。
- 报告综合分析最早 13 项新断言在基线失败，初版仍丢密集重点的分布说明。首轮全量 4,781 过、4 败，问题涉及多动作证据、独立首组实绩、两种休息说明。修后保留原断言。另修复同刻原因被覆盖、换序并列键缺失、真实单组过度拦截、空周焦点中断、并列行动只查到第一项、练前手风琴重绘关闭。420 和 421 测试中原先要求出现“有意进阶”的断言按任务书改为核对安排且禁止该推断，保留数值及负例，版本断言同步提升。旧版正常路径和反例分列。
- [独立报告审阅](follow/reader-audit.md)和[跨模块审阅](pre/independent.md)由未编写相应页面的开发代理完成。预留[下拉](reports/new/back-month.md)和[跨年深蹲](reports/new/squat-week.md)先写答案后试读，另测更换动作、平移两周及重排非顺序字段。[留出回执](evidence/holdouts.json)记录了实际标题。修复了密集页重复说明和“前 1 组合计”。最后对跨年空同期合并标题，保留分母和三条原组，见[补测图](evidence/aligned.png)。
- 53 对周月报告浏览器组合，另有 15 对练前组合、25 组导航、原 4.22 练前到下一周流程。浏览器在各轮签发副本内保存原件；最后标题微调后重跑相关密集月报、换重三宽、留出与日期变体。相同场景不同轮次独立签发的哈希通常不同。[浏览器修前签发索引](reports/old/index.json)与[修后索引](reports/new/index.json)各 14 份，另存 B 三路下载。按索引或同一回执匹配原组。
- 回归先后跑完多个快照，最后一次为 4,800 通过，0 失败、0 跳过、0 漏跑、0 重复。全局收集与执行、完成节点相同，20 分片源码前后 SHA-256 均为 `c722e59bdddc5e0d08f99ceb891b9f7dcb20c9c1157ae743a1acc161d9e93c5d`。专项单进程曾被终止，未计为通过，最终 14 个模块独立重跑共 242 通过，Node 22 通过。Ruff、两份 JS 语法和差异检查通过。详见[最终回执](evidence/tests.json)和[补丁统计](evidence/diffstat.txt)。

## 历史、规模与限制

[27 份既有合成原件](evidence/compatibility.json)分别用隔离副本读精简视图、全文、再读精简视图。4.17、4.18、4.19、4.20、4.21、4.22、4.23 各 3 份，4.24、4.25.1、4.26 各 2 份。每个版本各一份周报和月报又在 Chromium 页面打开下载，共 20 份，字节全部匹配。旧合成库来自此前留存的验收目录，未随包发布。全部 10 个版本区间有样本，未声称每个小修订号均覆盖。新建的 4.26 基线模拟库单列，不代替既有签发。

| 服务读取，秒 | 首次 | 热读 p95 | 生成，仅观察 |
|---|---:|---:|---:|
| 普通周报 | 0.011 | 0.047 | 12.29 |
| 普通月报 | 0.031 | 0.097 | 6.28 |
| 多目标周报 | 0.049 | 0.156 | 25.62 |
| 多目标月报 | 0.116 | 0.279 | 24.36 |

[全部样本](evidence/timing.json)每组清缓存并重开连接。首次限 3 秒，此后 30 次按升序取第 29 项，限 1 秒。编码另计，浏览器下载见各场景回执。普通和多目标合成库各 11,680 条健康记录，训练记录分别 1,672 和 2,599 条。读取延时不代表模型或页面加载耗时。

**验证边界**　Chromium 159 模拟手机和桌面，浅深色、320 宽、150% 字号、缩短视高、减少动效、降低透明度、键盘焦点及可访问名称均有操作记录。未测实体手机、Safari、VoiceOver、真人盲读和真实模型。产品验收基于本地事实，回归里的受控回答仅验证异常和权限路径。历史周月原件重点冲突时保留各自签发，旧版再进入练前可能先显示首组，月报末组可展开。练中录入沿用原界面，仍可能见到原有的 manual 枚举。本轮没有练中建议、疼痛功能改动、真实用户数据、生产操作、部署或数据库迁移。

**练后页边界**　末组记录 8 次时，[原练后页](follow/browser/before/eight/quick.json)与[本轮同页](follow/browser/after/eight/quick.json)的 `end` 都优先说第 3 组。这个既有提示按当场限制、下降和待观察列表的第一项选择，未读取新签发的跟进。进入[新周报](web/new/eight/week-390-menu/first.png)和[下次练前](pre/after/eight-390/first.png)后可查原先关注的第 4 组。按本轮范围保留原训练结束页。

## 重放与回滚

仓库根目录启用项目开发环境，Python 3.11 或以上。离线 ZIP 另含 `healthzip-427.patch`。在独立的 21f2a018 副本执行 `git apply --check healthzip-427.patch` 后再应用。GitHub 源码已有修改时直接执行以下命令。浏览器设置 `CHROME` 为本地 Chromium 可执行文件，并准备中文字体、Playwright 和相应动态库。重放会切换到临时 HOME，中文字体需在系统可用或使用 FONTCONFIG_FILE 指明。

```bash
A=artifacts/decision_427
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export ROOT="$PWD" KIT="$PWD/artifacts/decision_427/input"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bash "$A/replay.sh"
# 或在另一临时目录跑核心浏览器流程
bash "$A/replay.sh" --browser
python "$A/pre/verify.py"
D=$(mktemp -d)
python tools/repair_personal_fixture.py --output "$D/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$D/personal.sqlite3" --output "$D/targets.sqlite3"
python "$A/history.py" scale "$D" "$D/timing.json"
python tools/monthly_pytest_shards.py --workers 20 --output "$D/full"
node --check src/healthzip/ui/strength_component/workbench.js
node --check src/healthzip/ui/report_graph.js
node --test tests/training/*check.cjs
ruff check src tests tools app.py
git diff --check
(cd "$A" && sha256sum -c SHA256SUMS)
python "$A/offline.py" "$A"
```

[交付脚本整轮重放](evidence/replay.json)在隔离源码副本执行 `bash artifacts/decision_427/replay.sh --browser`，退出码为 0。85 个情境的服务摘要与交付文件逐字节一致，75 份独立签发的核算项数逐件一致。本轮重跑 63 项 4.27 测试、8 个周月报页面、6 次练前、3 路工作台快捷记录和结束，均使用 390 像素宽度核对页面。此项重复核验未追加到全量测试总数。补丁已在独立基线的临时索引正向应用并比对源码树，反向应用后恢复至基线树。

专项实际采用下列文件，逐文件运行 `python -m pytest -q -p no:cacheprovider --tb=short`，6 路并行。完整矩阵和录入流程见 [web](web/README.md)、[follow](follow/README.md)、[pre](pre/README.md)。临时库与工作区均隔离。

```bash
printf '%s\n' tests/integration/test_{weekly_counterexamples,monthly_followup_handoff,monthly_decisions_426,report_endpoints_425,report_graphs_422,report_graph_interface_423,report_highlights_425,pretraining_sleep_420,training_decision_421,report_daily_reading_projection}.py tests/integration/*427*.py | xargs -n1 -P6 python -m pytest -q -p no:cacheprovider --tb=short
```

新签发使用 joint-period-report-4.27.0、observation-reading-12、report-reading-view-14、working-set-graph-5、session-pretraining-review-1.13.0、pretraining-reading-9。缓存按版本隔离。旧原件不重算。需要回滚时，在独立分支以新的反向提交撤销产品提交，先验证旧版可读范围并保留新版签发原件和可读它的版本。不要重置共享历史或删除签发记录。未实际执行发布或回滚。
