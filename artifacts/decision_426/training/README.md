# HealthZIP 4.26 训练与动作进展专项

基线为 `c4c7bd43` 的独立副本。所有操作只使用临时合成库、合成器械与受控资料许可。时间、UUID 和回执 ID 只在各自库中比对。合成日期可晚于执行日期。下列行号以 4.26 的 `src/healthzip/` 为起点。

| 编号 | 修前 390 宽 | 修后 390 宽 | 独立核对 |
| --- | --- | --- | --- |
| R01 | [无时点痛跳仍有可选计划](before/skip-390/reading.png) | [提示先核对当天状态](after/skip-390/reading.png) · [手录 40 kg × 6](after/skip-390/manual.png) | [原事务](before/transactions.json) · [新事务](after/transactions.json) |
| R03 | [左侧痛停错指右侧](before/left-390/reading.png) | [左侧](after/left-390/reading.png) · [右侧对照](after/right-390/reading.png) · [受限原组](after/left-390/original.png) | [原回执](before/side_receipts.json) · [新回执](after/side_receipts.json) |
| R06 | [交叉场次箭头倒置](before/cross-390/progress.png) | [按首组实际时间比较](after/cross-390/progress.png) | [原组件](before/replay.json) · [新组件](after/replay.json) |
| R07 | [只剩首组变化](before/stopped-390/progress.png) | [提示次组待核](after/stopped-390/progress.png) · [原组](after/stopped-390/original.png) · [进入原场次](after/stopped-390/linked.png) | [原组 ID 及读前读后摘要](after/stopped-390/proof.json) |

## R01　不适跳过与采纳

在卧推 60 kg × 8–12 的练前回顾看到可选 65 kg × 8，添加组并在组详情选择热身组。停止原因填疼痛，疼痛或不适选有，两项时间留空，按跳过。提交旧确认，另在独立库刷新再确认。结束场次后另开一场再试。

修前筛选只承认已开始、有时刻或指定完成状态的记录，跳过可以保留不适字段却漏过了适用性检查。表单重放中仅填原因、仅填标记也能采纳。第二连接在签发和确认之间写入不适后，旧确认和新确认均将计划改到 65 kg × 8，修订从 1 变为 2，实绩仍空。修后原回顾失效，新回顾不提供候选。直接提交旧请求及重新构造的选项请求均返回 error。计划、实绩与修订保持原值，采纳事件为零。次场仍拒写。浏览器中可展开受限原组并手录实绩。

对照组包括普通无痛跳过和订正后重签，两者可采纳 65 kg × 8。带结束时间的痛跳和失败中止继续拒绝。另测删除、撤销删除、另一用户、另一器械及早于披露的完成记录。追加的工作组跳过试验还发现有原计划、无实际负荷时同任务复核漏匹配。修复后同组位、同条件的合格完成可以更新判断。减重、另一组位或缺少原任务负荷时不会推定已复核。

`training/daily_decisions.py` 30、35、64 行区分限制与实绩。`training/current.py` 244、436 行同步当前建议。`training/daily_history.py` 94、127、383 行保留无时刻限制，仅用披露时点界定之后的复核，不回填训练时间、负荷或完成量。`training/session_review.py` 287、358、435 行把有效修订纳入新签发依赖。`training/review_binding.py` 101、199 行按原签发策略检查历史绑定。原有 `training/service.py` 3192 行及 `training/review_option.py` 20 行在写事务中再次校验签发状态。

## R03　同场左右两项

创建左、右单臂哑铃划船各 20 kg × 8–12。只在一侧添加热身，8 kg，因不适中止 0 次。交换计划顺序和受限侧。旧版把同动作的保护范围同源记录的归属混在一起，4 例有 2 例引用错误侧别。修后 4 例均指向受限实例，均无进阶候选。4 个独立库各核对一次旧请求、两次重签后直接请求，全部拒绝，目标实绩、计划和修订不变。

浏览器另加右侧 11/25、左侧 11/27 两次历史。修前首项左侧中止被写成第 2 项右侧并引用 11/25。修后左侧显示 11/27，右侧对照仍显示 11/25。展开原组核对 ID、修订和实例。先录入的组继续遵循原计划顺序。服务层还测了同场无时间痛跳，以及单实例左改右时拒绝旧确认、右侧合法重签可采纳 22.5 kg 且实绩为空。

`training/daily_decisions.py` 64、112 行分开受限来源与跨项复核。`training/session_review_reading.py` 958、1011 行依据源实例选择提示和计划。`ui/strength_component/workbench.js` 411、866 行显示对应原组，缺少近期对照时保留签发计划与受限事实。补查时发现本侧拒写回执单独查看缺少侧别，见 [receipt-label-missing](checks.json)。`training/review_option.py` 50 行补充原始项号及侧别。跨项回执只标一次来源并说明也需核对。过期请求仍提示重新核对，不引用过期事实。

## R06　两个场次的工作组时间交错

记录卧推 60 kg。A 首组 17:06 做 12 次，B 首组 17:04 做 6 次，次组 17:09 做 7 次。打开动作进展。原先选定两场后将末组顺序沿用于首组，写成 12 → 6。修后首组明确为 17:04 至 17:06 的 6 → 12。将 A 调至 17:02 仍为 12 → 6，改至 17:04 则并列展示两条实绩，不画箭头。交换保存顺序结果相同。另给 A 增加 17:07 的 9 次，首组仍为 6 → 12，次组为 9 → 7。

`training/sequence_review.py` 57、71 行每个工作组分别核对时间。`ui/sequence_review.py` 381、392 行按工作组位对齐并保留原编号、时间、修订。手选与返回最近完成通过组件测试。

## R07　首组有新结果时仍能找到次组中止

11/23 记录 8、6 次，11/25 为 9 次及因不适中止 0 次，11/26 和 11/28 分别只做首组 10、11 次。打开动作进展。原先最近两场之间没有次组，受限事实从默认页面消失。修后首组仍显示 10 → 11，次组另列待核，可按 Enter 展开原组并进入原场次。进展页读前与跳转后的数据库摘要相同。

11/28 同条件次组完成 7 次可转入已有同条件新实绩，保留原中止与新实绩两条引用。改为 55 kg、换器械、换侧时显示已有新实绩但不可直接比较。尚无新实绩时单独说明。`analytics/work_set_reading.py` 110 行按组位、条件、动作位置、协议与负荷分别跟踪。`ui/sequence_review.py` 282、295 行按核对状态展示，已复核项折叠。这一阅读结果不授权加重。

独立全包重放的报告原文可对照 [交错周报](../replay/after/period/order_cross/week.md)、[交错月报](../replay/after/period/order_cross/month.md)、[并列月报](../replay/after/period/tie_extra/month.md)、[中止周报](../replay/after/period/pri_stop/week.md) 和 [中止月报](../replay/after/period/pri_stop/month.md)。两份交错报告均为 6 次增加到 12 次。并列组不指定先后。中止组保留待核事实。

## 验证与重放

[专项结果](checks.json) 记录新增 pytest 在旧版 32 失败、8 通过，在修后 40 通过。旧版失败数含对新增字段和显示内容的断言。中途发现的工作组复核、折叠证据、回执缺字及两次前端测试失败均保留。Node 两个组件文件最终 22 通过。专项同全量回归有重合。

每个版本重放复现包 32 条训练场景和 8 条动作进展场景。另建 4 条跳过事务、4 条双侧事务及 4 条进展邻近场景。组详情及进展使用 Streamlit AppTest，确认通过正式命令入口，第二连接写入、关闭重开后读回，并核对原签发内容。只读比较不产生采纳请求。

Chromium 真实交互按 5 个场景跑修前 390×844 浅色和修后 390×844 浅色、1440×900 深色、320×844 深色大字号，共保留 20 份 proof.json 和 38 张截图。各份记录页面和组件宽度、受测控件焦点、浏览器报错与远程请求。320 宽时页面根字号 24 px，训练回顾组件也设为 24 px，进展跳转后载入的历史详情组件仍为 16 px。未覆盖真机、Safari、读屏、真实模型或真人训练结果。

在项目根目录激活开发环境，可先离线核对已保存的结果。

```bash
python artifacts/decision_426/training/verify.py
python -m pytest -q tests/integration/test_workbench_restrictions_426.py tests/integration/test_progress_slots_426.py
node --test tests/training/strength_calendar_keys_check.cjs tests/training/strength_picker_events_check.cjs
```

完整重放需安装 Playwright 和兼容 Chromium，设 CHROME 为可执行文件路径。BASE 指向含旧验收夹具的完整 4.25 独立副本，KIT 指向复现包解压根目录，OUT 指向尚不存在的输出目录。可选 TRAIN_BROWSER_JOBS 控制并发，默认 1。脚本复用仓库内 4.24 的本机浏览器驱动、4.25 合成构造器和本次测试数据，在各自源码树下运行并检查新输出。

```bash
bash artifacts/decision_426/training/replay.sh "$BASE" "$PWD" "$KIT" "$OUT"
```

本专项没有数据库结构迁移。回退时先保留独立备份和现有签发，在副本中用旧代码核对读取兼容性。回退代码会重新引入旧版的采纳风险。不要用旧数据库覆盖新记录，也不要重签历史或改写已下载内容。
