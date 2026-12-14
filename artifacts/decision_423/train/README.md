# 训练前回顾与计划写入复核

本目录对应 01、05、02 的下一场限制、10 的训练入口。原始数据由训练服务、模板及问卷写入独立临时 SQLite。训练许可来自仓库测试夹具。浏览器实际打开本机 Streamlit 和训练组件，回执从独立连接读取，真实模型请求为零。数值只用于验证判断与写入，不代表训练效果或临床意见。

## 从回执核对

| 输入 | 4.22 实测 | 4.23 验收点与相对路径 |
|---|---|---|
| 上次 60 kg × 12，RIR 2。今天 60 kg × 8–12，目标 RIR 2，休息 180 秒。两次正式问卷先明确否认、再报右肩，原话“卧推过程中疼痛，无法完成动作” | 刷新仍称无相关不适。点击确认后一个目标改为 65 kg × 8。见 before/full_ui_4.22 | after/full_ui_4.23 中 00a 为首次选择，01 为后报，02 为过期，03 为刷新后，04 为详情。当前页先显示原话与待核对，允许记录，确认按钮为零。06、07 从详情带回原话再次确认影响，仍暂停进阶 |
| 只填肩、胸、三角肌前束、无许可、未填原话 | 仅肩未关联时仍可误写。胸、三角肌前束原本无写入。无许可仍可能误称无不适 | before 与 after 下 shoulder_only、shoulder_prev、chest_only、deltoid_only、shoulder_nopermit、shoulder_blank 对应。核对 stored_answers 和 events，已知部位与影响范围分开处理 |
| 报告有不适后明确影响、本场明确无关、暂时不确定 | 旧版无动作关联入口 | after/affected、unrelated、uncertain。明确无关且其余条件成立时写 65 kg × 8。另两种不写，未填影响说明不生成原话 |
| 同重改次数。上次 6 次或 10 次，本次原计划 8–12 次 | 可直接确认固定 12，说明未写清变化。成功后误标原计划 | before 与 after 下 reps_6、reps_10。04-plan 标明取自现计划上限，多 6 或 2 次。04b 为服务端核对后，计划仍未改。05 为最终确认后，显示“当前计划（已采纳）”及“采纳前”。plan_after 只将下限改为 12 |
| 上次两组为 6、12 或 12、6，只有达到上限的组可进阶 | 保留原版正确的按组处理 | options/ui/last_met_only 和 first_met_only 中 ui.json 的 entries、sources、targets、after.adoptions 可逐项核对。首组草稿 57.5/9/RIR 1 保留。normal 另有第二页签 53/6/RIR 0。已排同一方案、缺许可、两组均不达标、强酸痛均无写入 |
| 另连接修改右肩状态、计划、原组、疲劳、酸痛，撤销许可或锁住首组 | 旧按钮过期检查属于保留项 | options/stale 各目录 receipt.json。点击过期按钮，前后组记录相同，refusals 恰一条，无成功采纳。另一连接已经改成 70 kg 的场景保留 70，已完成 7 次保持 7 次 |
| 重复确认 | 保留幂等 | options/repeat_*.json 每条连续三次签发，等价方案不重复出现。race.json 用屏障同步两条独立数据库连接，区分同请求重放、不同请求竞争和状态已过期。double/repeat_normal.json 为 Chromium 实际双击 |

同名路径下 receipt.json 的 review_after 与 detail 是页面原文。plan_before、plan_after 是本组计划，actual 依次为重量、次数、RIR。events 仅列有效的计划更新和采纳，receipts 还列核对等事件。review.json.gz 为本地签发 JSON 数组，review.txt 为当时最新签发的行动、理由及重新评估条件三行摘录。两次问卷的签发原件截取于第三次澄清前，第三次追加回答另见 clarified_answers 及 06、07 截图。

## 根因与调用链

1. ui/training_workbench.py 的 _pre_state 仅在报告有不适后展开本场多选。state_log.save_state 在同一事务查验场次、动作实例、互斥状态和请求重放。原始部位、侧别、影响文字与关联按独立修订保存。
2. 旧版仅因显示区域不同就跳过后来报告。training/state_scope.py 先按来源和部位范围取最新可见回答。_symptom_match 把明确影响、无关、未决分开，_body_checks 与 session_applicability 共同供 current.py、session_review_facts.py 使用。同一时刻冲突仍需核实。同名下一场不复用确认，未关联时不分析文字关键词。总体疲劳独立。既有同范围更新规则保留，后来笼统否认不能取消早先具体部位的报告。
3. daily_history.py、daily_decisions.py 和 session_review_reading.py 区分最近有效成绩与最近尝试。后续中止、质量或不适受限时保留原组身份及原因，阻止用更早合格成绩直接进阶。空白草稿及 RIR 0 与中止分开处理。
4. option_scope.bind_confirmations 逐项核对来源和目标工作组、器械条件、负荷口径和单位、计划范围、余力与休息等。ai/muscle_judgment.py 与 workflows/muscle_judgment_reading.py 保留候选身份。ui/training_bridge.py 与 ui/strength_component/workbench.js 的快捷入口和详情使用相同选择器。普通符合条件的双进阶可直接显式确认。空训练只留一个“添加动作”入口。
5. 需要核对时，TrainingService.check_session_review_option 仅签发核对事件。apply_session_review_option 经 review_option.resolve_review_option 在写入事务内重读当前工作区、场次、签发、状态依赖、许可、锁定、计划修订、原组与目标组和候选。自填标记或候选 ID 无法代替服务端回执。update_set_target 只改指定目标一次。拒绝事件独立留痕。草稿编辑保留采纳来源，后续人工改计划后清除该显示。

## 升级与恢复

仓库迁移标记 8 → 9，schema_version 仍为 5。新增可空 subjective_log.action_scope_json，更新修订触发器，原始修订不回填。升级前先关闭应用并备份一致的旧库。构造的迁移故障用例检查事务回滚后字段仍不存在，再重开升级成功。compat.json 与 compat/*.json.gz 为实际 4.22 合成库在新代码下升级、旧签发过期只读、新签发按旧原话限制及旧备份恢复的证据。摘要是排序后 JSON 的 SHA-256。旧程序尝试打开升级库报 database_schema_newer_than_application。回滚时保留升级库副本，配合旧程序恢复升级前备份，之后新增内容需要另行处理。

## 分母、失败轨迹与边界

- candidate.json 与 summary.json 标明本次候选及机器核查结果。before、after 以同一服务驱动执行 37 组输入，浏览器重放原有 9 条问卷与采纳路径，修后另增 3 条动作关联路径。修前 60/88 项检查通过，28 项失败。检查总数根据有无原话、是否实际写入而不同。失败逐项见 before/check.log，截图与原始事件见对应目录。
- 本轮修后 91/91 项检查通过，所有 12 条路径的 errors 为空。独立手机矩阵 9/9，另有过期按钮 7/7、三次连续签发 2/2、Chromium 双击 1/1、并发服务 3/3。五个专项测试文件合计 96 项全部通过，见 logs/special.log。浅色问卷澄清提示对比度 1.06 → 13.51，已选动作 1.64 → 13.58。
- initial 下为首轮修前重放，原检查 32/55。logs/base-final-tests.log 为 4.22 执行新增 22 个用例的结果，旧版缺少新 API、迁移列、采纳来源字段等，这 22 项不能计作 22 个独立产品缺陷。logs/early.log 与 p0.log 为开发中间批次，分别有 7、2 个失败。旧断言改动限于新签发版本、异区不适仍待核实、候选标识不能代替核对事件。相关旧功能保留正例。
- logs/race-driver-first.log 记录并发脚本初版错误。它写死目标组第 0 个选项，实际准许的是第 3 个，两个请求均被正确拒绝。修正脚本按签发身份定位，并独立核对高次数组位。修后另跑真实浏览器双击。同一批输入的多次重放不合并统计。
- 复核候选 03 时发现澄清提示与已选动作标签浅底白字。见 initial/color03 的 06-clarify.png 与 receipt.json。当前图见 after/full_ui_4.23 相同文件名。contrast.json 的字色取 DOM 实际 textFill，选中标签背景取父元素色，澄清标题透明背景从截图相邻像素 (215,320) 取样。
- 手机主路径为 Chromium 390 × 844。另对 last_met_only、above_candidate、sore 详情检查 1440 × 900、320 × 844、320 与 390 宽放大 150% 字号，视口、横向滚动、越界控件与图片摘要见 ui.json 的 views。未使用真人、实体 iPhone 或系统软键盘。不能推及所有浏览器或外设。

## 复跑

依赖仓库测试环境与 Chromium。先在本机隔离 HOME、模型凭证、资料目录和应用配置，设置 ROOT 为当前待测树绝对路径、BASE 为修前树绝对路径、CHROME 为浏览器程序路径、TRAIN 为本目录绝对路径。两个源码树都应包含仓库 tests 与 tools。以下命令只使用新建临时库。4.22 的检查预期非零，可先核实所有 receipt.json 未记录驱动异常后继续。

~~~bash
set -eu
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
RUN=$(mktemp -d)
export HOME="$RUN/home" TMPDIR="$RUN/tmp"
mkdir -p "$HOME" "$TMPDIR"
use_tree() {
    export ROOT="$1"
    export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
    cd "$ROOT"
}
CURRENT=$ROOT
use_tree "$BASE"
bash "$TRAIN/scripts/run.sh" "$RUN/before" 4.22 || test -s "$RUN/before/checks.json"
use_tree "$CURRENT"
bash "$TRAIN/scripts/run.sh" "$RUN/after" 4.23
bash "$TRAIN/scripts/options/run.sh" "$RUN/options"
bash "$TRAIN/scripts/extra.sh" "$RUN" "$BASE"
python -m pytest -q tests/integration/{test_action_scope_423,test_option_scope_422,test_pretraining_state_418,test_review_options_421,test_v171_phase3_workbench_review}.py
python "$TRAIN/scripts/check_artifact.py" "$RUN"
mkdir -p "$RUN/initial"
cp -r "$TRAIN/initial/color03" "$RUN/initial/"
python "$TRAIN/scripts/contrast.py" "$RUN"
~~~

### 补充验收

02 的完整训练服务链路另见 attempts/README.md。三个独立分支分别验证重复中止、首次重新合格、已有新合格记录后继续完成。两次周报、练前回顾、原始组 ID、修订与下载原文字节均单独复核，共 43/43 项检查通过。

流程 B 的问卷时钟诊断见 initial/journey-clock04/README.md。候选 05 重跑固定次数场景时，第二个独立 Streamlit 进程在就绪前退出，未得到可用页面。原日志见 logs/reps05-startup-failed.log。保持同一代码快照，重新运行两条固定次数分支，逐一核对签发、计划、错误列表与数据库事件均通过。启动失败的具体系统原因未确定，此次重跑未增加计数。

04 的跨年周和自然月、缺侧、未确认部位、器械实例分组见 extra-history/README.md。新增六个独立合成库，共十二份签发，已重开并核实身份与原文。候选 06 的 97 项检查均通过。其中“同场重复动作”在候选 05 被错误简写成“动作换序”，再次核验已改为核对动作实例并只引用对应组。以上全部正式通过数字取自 candidate.json 指定的同一候选 06，先前批次仅作复现和诊断。
