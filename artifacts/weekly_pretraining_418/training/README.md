# 训练前回顾与可选建议 · 正式工作台核验

使用 4.17 本地工作区副本与本轮 4.18 工作区，在独立临时目录通过训练服务写入合成记录，由 Chromium 159.0.8154.6 打开本地 app.py。训练时钟采用上海时间 2026-12-05 17:10，同场刷新推进到 17:11。候选及表单组使用另一批合成记录和实际运行时钟，不跨库比较签发号。未接入生产库，真实模型调用 0 次。以下均为自动化软件结果。没有实体手机、Safari、真人训练、招募盲读或医学效果数据。

## 从哪看起

- [修前上升](before/rise/review-390.png) 与 [修前回落](before/fall/review-390.png) 的首屏完全相同，[修前持平](before/same/review-390.png) 也相同。本次复现三个 PNG 的 SHA-256 均为 `5f1aa8fedfe85d7c065246ecec2c4b77ae9326f1c2187e4d7b7cdf011aee0ec7`。该摘要只用于本批次。本地字体、时间与屏幕环境可影响新一次运行的图片字节。
- 4.18 的 [上升](after/rise/review-390.png)、[回落](after/fall/review-390.png)、[持平](after/same/review-390.png)、[分化](after/mixed/review-390.png) 分别写明实际方向、次数和第一步。分化时先看上斜，首跳 [上斜原组](after/mixed/first-jump-390.png) 和 [记录位置](after/mixed/record-390.png) 均对应签发中的本场实例。[桌面回顾](after/mixed/review-1440.png) 与 [桌面原组](after/mixed/first-jump-1440.png) 使用同一签发。无完整协议时，[普通实绩](after/ordinary/review-390.png) 仍列出两项卧推 12、10、8 次，并说明条件待核对。
- [同场刷新前后对照](before/follow/refresh-390.png) 可见旧版丢失平板 8→10。[修后刷新](after/follow/refresh-390.png) 保留 60 kg 下 8→10，上斜仍待观察。补充的不适或计划变化仅改变今天的处理。[左胸不适与 65 kg 计划](after/pain/review-390.png) 和 [建议页](after/pain/advice-390.png) 均披露限制。对比 [旧版建议](before/pain/advice-390.png)。[未定位不适](after/unclear/review-390.png) 保留总体疲劳，[重复动作](after/duplicate/review-390.png) 提示确认实例。
- [修前跨重量接续](reopen-before/with-prior/reopen-390.png) 把中途 65 kg × 5 漏掉并写作 8→10→11。[修后](reopen-after/with-prior/reopen-390.png) 明示中途换过条件，原组与重新观察的起点在 [复核回执](reopen-after/receipt.json) 中。无旧月报时，60 kg → 65 kg → 60 kg [保留三个原组](reopen-after/interruption/first-jump-390.png)，不跨越换重比较。追加同条件一场后[按相邻两次 11→9 对照](reopen-after/new-pair/reopen-390.png)。
- [未定工作组的自由训练](monthly_handoff_browser/no-plan-390.png) 明说不加练，点“记录本组 · 新建草稿”才[生成空草稿](monthly_handoff_browser/new-draft.png)。[第 3 组未安排](monthly_handoff_browser/third-set-390.png) 与第 1 组各有说明。

## 实际写入与回执

[候选与表单回执](options/receipt.json) 单独使用测试夹具内的合成规则授权。第一次先填写 45 kg × 9、RIR 1，再由第二连接补入左胸不适与总体疲劳。旧候选[写入被拒](options/changed/declined-390.png)，原计划和输入保留。第二次[明确采纳](options/applied/advice-390.png) 后只将本组计划改为 60 kg × 8，实绩列仍为空。用户完成本组后才落库 45 kg × 9、RIR 1。第三次从[正式表单](options/state/state.png) 录入明显疲劳、右背酸痛和左胸不适，分别核验 3 行原始记录、侧别、量表和时间。过期后重新签发，[新回顾](options/state/updated-390.png) 和建议页不再提供候选，仍能记录。首组完成时验证有回顾锁定或无有效回顾锁定，禁用重新签发。

`diagnostics/` 保留开发期发现的失败和日志。第一次采纳后，原草稿再次保存时产生修订冲突。修复后仅在已确认的本组计划成功回执上推进草稿基线，真实并发编辑仍应冲突。该记录来自开发期间的 4.18 工作台。4.17 对照请使用 `before/` 与 `reopen-before/`。投影用例最初缺失 today_reading，旧 Node 用例曾等待已退役的异步命令，现核验同实例旧回执只读、不得跨实例与恢复采纳权限。

## 结果与范围

| 路径 | 覆盖和测量 |
|---|---|
| before、after | 同构 9 场景各一套。每例含 reading.txt、advice.txt、signed.json 摘录、回顾和建议双屏、320 宽及 150% 字号图。修后另含原组首跳、记录、详情和锁定。各自 receipt.json 保存实际呈现文本、视口、坐标、是否折叠、修订、签发 ID、保存与重开结果。|
| summary.json | 对照摘要与 SHA-256。390×844、1440×900 下 9 例均能看到方向、行动、依据或接续问题和记录按钮。该按钮手机下沿约 539–639 CSS 像素，桌面约 528 像素。320 宽和 390 宽放大 150% 时核对页面及组件横向宽度、控件裁切，部分内容需纵向滚动。字体测试仅将各元素的实际字号放大 1.5 倍。坐标与程序等待时间不代表用户阅读时间。|
| reopen-before、reopen-after | 4 场景各在 390、1440 重新加载同场两次。每次核验同一屏宽重开前后可见原文完全一致，数据库仍仅 1 份同内容回顾。修后从进入本场到本地回顾 ready 为 1.008–1.096 秒，8 次页面重载到原 ID 就绪为 0.815–1.006 秒。此处不涉及可选模型和报告下载。|
| monthly_handoff_browser | 8 例，覆盖换重不适、无协议、疲劳、明确如常、未安排、重复动作、自由训练和第 3 组。均经键盘展开接续原组，对照历史报告 ID 和原组 ID，重开后签发数仍为 1。|
| equipment_review_browser | 16 例，分别测试仅 A、仅 B、两者及协议变化，各有 390、1440 和 AB、BA 顺序。使用未提交的工作区，脚本传入 --allow-dirty，保留全部产品侧资格与范围校验。|
| phase3_session_review_browser、phase5_single_action_review_browser、f1f4_target_browser、redesign | 开发期补充回归，含原组、异器械、单动作、目标覆盖和 17 项工作台记录相关检查。各自保留浏览器原回执。|
| logs | 原测试输出。聚焦集成 66 项和 Node 7 项通过。全库结果见本次总交付，勿重复相加。|

## 重放

在仓库根目录使用项目 Python 环境、Playwright 与本地 Chromium。E 设为本说明所在目录绝对路径，OUT 设为新建输出目录，CHROME 指向本地 Chromium 可执行文件。重放时使用新生成的临时合成库。独立的 4.17 工作区路径设为 OLD。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tests/training"
python tests/training/training_reader_browser.py --output "$OUT/after" --chromium "$CHROME"
python tests/training/training_option_browser.py --output "$OUT/options" --chromium "$CHROME"
python tests/training/monthly_handoff_browser.py --output "$OUT/monthly_handoff_browser" --chromium "$CHROME"
python "$E/reopen.py" --output "$OUT/reopen-after" --chromium "$CHROME"
ROOT="$PWD"
(
  cd "$OLD" || exit 1
  export PYTHONPATH="$PWD/src:$PWD:$ROOT/tests/training"
  python "$ROOT/tests/training/training_reader_browser.py" --baseline --output "$OUT/before" --chromium "$CHROME"
  python "$E/reopen.py" --baseline --output "$OUT/reopen-before" --chromium "$CHROME"
)
python "$E/verify.py" > "$OUT/original-receipt-check.json"
python -m pytest -q tests/integration/test_training_reading_projection.py tests/integration/test_monthly_followup_handoff.py tests/integration/test_v171_phase3_workbench_review.py tests/integration/test_training_bridge.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
```

verify.py 默认校验本说明所在目录的回执。要检查新跑结果，将 verify.py 复制到包含上述独立输出目录的 OUT 再运行。旧版参数 --baseline 记录失败项以便对比。新版脚本会在断言失败时退出并保留现场。
