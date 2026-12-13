# 进阶确认与草稿

[并排看练前与实际建议](index.html) · [逐例原组与事件](receipt.json) · [独立核对](audit.py) · [4.21 失败](before/red.log) · [4.22 通过](green.log)

## 点确认会发生什么

在双进阶测试例中，最近做 6、12 次时，今天第 1 组仍先如实记录，计划下限高于上次 2 次。第 2 组有同组上限证据。打开方案能看最近记录、计划和改后差值。返回后两个计划均未变，草稿留在原第 1 组。明确确认后只有第 2 组从 60 kg × 8–12 次改到 65 kg × 8 次。对调上次的两个数字，只允许改第 1 组。4.21 的同输入可将另一组试验写到本组，详见左右两份确认事件。

- **继续计算每个历史组。** 4.22 在各个来源与目标间单列确认资格。同工作组、器械与条件、授权和状态当前有效，且计划确实变化，才能确认。跳过或删除的组留空位，明确热身不计入工作序号。来源并列、条件未确认或只有另一组达标时，只保留计算依据。没有扩张可用策略。
- **区分查看和修改。** 直接适用的候选才给可选解释引用。本场已换负荷时，页面先提示针对上次实绩和今天计划的两个差值。核对适用性后要再点确认才能改计划。70 kg 调到 65 kg 时，相比上次高 5 kg，相比原计划低 5 kg。原 65 kg × 8–12 次变成固定 8 次仍有变化。计划相同、来源不明和状态受限各有独立提示。
- **保留自报范围。** 酸痛、疼痛、疲劳和没有填写分别处理。相关酸痛有核对入口，未更新前不开放确认。重新记录同部位状态且无其他限制，重新核对回顾后可以恢复。未填状态不发明限制，仍显示核对提示。
- **提交时再查。** 既有事务重新核对会话、用户、签发版本、许可、当前状态、来源和目标实例、原组与修订、未开始及未锁定条件。只有目标计划发生变化才写。相同请求沿用原回执，其他请求不能形成重复业务写入。拒绝是页面错误回执，拒绝事务回滚，不额外创建训练采纳事件。
- **旧结果不可改。** 上次确认后的旧回顾不代表新计划仍适用。历史签发重开原样保留。确认后需重新核对，首组已保存时不再提供调整。另有本人手填保存实绩的三条路径，见 [实填回执](record/receipt.json)。

## 样本与结果

| 场景 | 结果 |
| --- | --- |
| 附件原脚本 9 个服务样例 | 9/9，直接可选 3 例，先查计划 2 例，4 例无可执行选项 |
| 独立正式工作台 9 例 | 9/9，5 次明确确认对应 5 次目标更新，4 例无确认。动作入口与首卡按同一组核对。第 2 组、70 kg 与酸痛的详情另查电脑、320 宽和 150% 字号 |
| 刷新后三份独立签发 | 2/2，原计划相同时成功 0 次，首次修改后累积 1 次。旧版分别为 3 次。两标签页另测，第二页再次点击拒绝，两个草稿分别保留 |
| 已展示后依据失效 | 5/5 拒绝。撤销许可、另一页首组锁定、订正、补录酸痛与疲劳均未产生额外目标或采纳。另一个标签页保存的实际 7 次不被覆盖 |
| 仓库既有浏览器流程 | [7/7](regression.log)，含无许可、改计划、疼痛、热身、两种策略和未填状态。[实填 3/3](record.log) 均保存本人输入 45 kg、9 次、余力 1 |
| 定向回归 | [pytest 254 通过](targeted-final.log)，含 24 项本轮测试。[Node 20 通过](node.log)，[Ruff 通过](ruff.log) |

合成库独立重建，各自的 UUID 只在同一库内核对。原包选项脚本以运行日向前六天构造业务时间，所用工作台为本机 Chromium 159，训练主路径为 390 × 844。原 9 例中 8 例使用本地合成双进阶许可，1 例不授予许可。许可只用来测试规则，非模型调用。真实模型 0、受控模型 0、真人 0、实体设备 0。未用生产数据。原包旧驱动在无确认按钮时会提前停止，4.22 的驱动检查按钮消失、草稿不变、继续请求新签发并核实事件数。旧驱动和全部原始回执保留在 before。

初次补跑浏览器时新标签页已自动恢复详情，驱动误等首页，见 [旧日志](checks/ui-first.log)。已兼容恢复后的真实入口。旧热身回归一度未显示工作组上限，见 [旧截图](checks/warmup-missing-upper/review-390.png) 与 [复验](regression/warmup/review-390.png)。重复组号和把已在计划中写成无许可的中间截图分别留在 checks/repeated-position 与 checks/undifferentiated。修复后用相同参数重新运行，未排除样例。11 项最早的行为测试在 4.21 跑出 [5 失败、6 通过](red-cases.log)，一次从外部目录启动时误载父工作区的测试配置，虽然显示 11 项通过，实际未核实旧版，已保留 [原始日志](checks/pytest-parent-config.log) 并排除。修前的有效结果单独指定 4.21 检出的配置和根目录。

## 复现

从装有测试依赖的临时检出目录运行，CHROME 指向本机浏览器。选项驱动须在后续创建的独立目录运行，避免覆盖归档。

~~~bash
export ROOT="$PWD" CHROME=/path/to/chromium
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
export PYTHONDONTWRITEBYTECODE=1 NO_PROXY=127.0.0.1,localhost
OUT=$(mktemp -d)
cp artifacts/decision_422/options/after/*.py "$OUT/"
(cd "$OUT" && python options.py && python ui.py && python refresh.py && python stale.py)
python artifacts/decision_421/options/replay.py --chromium "$CHROME" --seed-dir "$OUT/old-seeds" --output "$OUT/regression" --after
python tests/training/training_option_browser.py --output "$OUT/record" --chromium "$CHROME"
python -m pytest -q tests/integration/test_{option_scope_422,review_options_421,v171_phase3_workbench_review,pretraining_state_418,daily_advice_contract,v171_phase3_action_review,daily_training_page}.py tests/unit/test_{muscle_judgment_model,muscle_selection}.py
python artifacts/decision_422/options/audit.py
~~~

归档核对只依赖 Python 3.11+ 标准库。要复现旧版，请在 934172a2 干净副本中设置相同环境变量并复制 before 目录的 options.py、ui.py 和 refresh.py 至另一个临时目录依次运行。旧版同样会执行明确确认。只使用合成库。

## 修改位置

训练核心在 training/option_scope.py、current.py、daily_history.py、state_scope.py 与 review_option.py，选择器在 ai/muscle_judgment.py。其他入口在 ui/current_training.py、training_bridge.py，真实界面在 ui/strength_component/workbench.js 和 workbench.css。测试见 tests/integration/test_option_scope_422.py。完整版本变更和回退方法按交付总览。此专项未迁移表结构，回退代码不应删除或改写用户确认产生的原事件。
