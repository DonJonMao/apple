# HealthZIP 4.22 验收记录

|同一位合成训练者 A 的周报|11 月月报|12 月 5 日练前|
|---|---|---|
|![周报](visual/A/week/390.png)|![月报](visual/A/month/390.png)|![练前](training/A/after/review-390.png)|

[并排看修前修后](index.html) · [操作周报](visual/A/week/replay.html) · [操作月报](visual/A/month/replay.html) · [从查看到保存](index.html#steps) · [独立读图与真人空表](review.md) · [复现与回滚](replay.md)

2026 年 12 月 13 日在 feat/healthzip-monthly-v3 的 934172a2 上实施。使用上海业务时钟、临时 SQLite 和本机 Chromium 159.0.8154.6。图为正式页面截图。离线回放使用签发数据或实际点击截图，不能写计划或实绩。旧版只提供原有深色。对照按相同业务输入、视口和截止配对，独立库产生各自的组和签发标识。[输入](visual/A/inputs.json) · [实绩](visual/A/records.json) · [修前预期](checks/expected.md) · [代码与版本](../../docs/training_decision_422.md)

## 四个决定先看原话

|改变什么|4.21 实测|4.22 实测与回执|
|---|---|---|
|B 的上斜，是否在中间签两份周报|[逐周](history/browser-before/fall_after_omit/week/download.md)说“已回升，持续回落的判断减弱”，[跳过两份](history/browser-before/fall_after_omit_no_intermediate_week/week/download.md)则说“休息待确认，不更新原判断”。|“12 月 12 日到 12 月 19 日，11→9 次，末次少 2 次。对照 11 月 25 日的 8 次，多 1 次。”[逐周](history/browser-after/fall_after_omit/week/download.md)与[跳过](history/browser-after/fall_after_omit_no_intermediate_week/week/download.md)都保留前两场手记 185 秒、本次未填和旧题限制。本周只有一场，相对上份新增分别为一组和三组。可查[最近两组](history/browser-after/fall_after_omit/week/recent.png)与[旧问题四组](history/browser-after/fall_after_omit/week/question.png)。|
|B 的 12 月三场都记实际休息|[原先](history/browser-before/fall_after_gain/week/download.md)仍说“上斜哑铃卧推先记下实际休息”。|“最近 3 场（12 月 5 日至 12 月 19 日）10→11→9 次，末次少 2 次。”“按最近的执行条件看能否回升，与早先原组分开看。”[周报](history/browser-after/fall_after_gain/week/download.md) · [月内三场](history/browser-after/fall_after_gain/month/track.png) · [手记与原组](history/browser-after/fall_after_gain/month/question.png)。11 月未填仍限制旧比较。|
|有合成双进阶许可，平板上次两组分别 6、12 次|[原先](options/before/ui/last_met_only/ui.json)写“杠铃平板卧推第 1 组 · 本组有可选进阶”，可误改第 1 组。|“杠铃平板卧推第 2 组 · 上次 12 次达到上限，查看这组方案”。[查看](options/after/ui/last_met_only/advice-390.png)后保留原计划，点[确认](options/after/ui/last_met_only/confirm.png)才将第 2 组从 60 kg × 8–12 次改到 65 kg × 8 次。第 1 组计划、草稿和实绩不变。[写入回执](options/after/ui/last_met_only/ui.json) · [对调两组](options/index.html#first_met_only)|
|计划与方案已经相同|[旧入口](options/before/ui/same_trial/ui.json)仍写“本组有可选进阶”，三次复签可产生三次采纳。|“第 1 组 · 方案已在计划中，无需重复采纳。”[等价方案](options/after/repeat_same.json)复签三次仍为零次写入。[首次确有变化](options/after/repeat_normal.json)只计一次。单看负荷相同不够，次数范围变成固定次数仍需明确确认。|

## A 的实际操作

1. **V01 看周报。** “两项卧推各少 2 次，绳索夹胸持平。”本周仅记一场。平板和上斜由 11 月 21 日的 10 次降至 25 日的 8 次。切[比上周同期](visual/A/week/aligned.png)后是“两项卧推各低 3 次，绳索夹胸持平”，基准为 16、21 日的中位数 11。点上斜分别出现[两组](visual/A/week/incline-last.png)和[三组](visual/A/week/incline-aligned.png)，每只 20 kg。两种视图[睡眠配对](visual/A/week/sleep-pair.png)都只有两晚，各 450 分钟。截至[周三](visual/A-wed/wed/aligned.png)时同期只剩 16 日 12 次，相差 4 次。横条同尺度，8 短于 10，夹胸两条 12 等长。可查[表格](visual/A/week/table.txt)和[下载](visual/A/week/download.md)。
2. **V02 看月报。** “卧推见顶后回落，绳索夹胸持平。”“10 日睡了 6 小时 45 分，反而从 9 增至 10 次。”两项卧推按各自次数共用柱形。[16 日 12 次](visual/A/month/2026-11-16.png)后是 10、8。点[10 日](visual/A/month/2026-11-10-sets.png)与[配对](visual/A/month/2026-11-10-sleep.png)看到较短睡眠后的反例。点[25 日](visual/A/month/2026-11-25-sets.png)可查三组。[月代表值](visual/A/month/median-1.txt)逐一列出 10 月两场与 11 月六场，中位数 8 到 9.5 次，升幅未保持到末次。末次为 25 日，截止为 30 日。[原文](visual/A/month/download.md)
3. **V05 确认落点。** “先记杠铃平板卧推，稍后看上斜哑铃卧推。”“圆点为上次实绩，上次刚到今天计划下限。”今天计划合计外重 60 kg × 8–12 次，11 月 25 日为 8 次，余力 2。先[看状态](training/A/after/check-state.png)，[主睡眠](training/A/after/sleep.png)425 分钟，比同源四晚中位数少 25 分钟。自报无相关不适、不疲劳，仍要看热身。查[稍后的上斜](training/A/after/review-later.png)后，仍然进入[平板空表](training/A/after/record.png)。先填重量和次数，[切外观、查依据](training/A/after/partial.png)并刷新，草稿与单位保留，数据库未变。
4. **只完成平板。** 明确保存 60 kg × 10 次、余力 2，再补记该组实际开始时间。[原组](training/A/after/actual-0.json) · [写入与锁定回执](training/A/after/receipt.json) · [下一个入口](training/A/after/next-0.png)。没有继续填上斜。[新周报](training/A/after/next/report.md)写“杠铃平板卧推第 1 组已回升，持续回落的判断减弱，再看能否保持。”“绳索夹胸第 1 组此前持平，本次没有新记录。上斜哑铃卧推第 1 组没有新记录，是否回升仍待观察。”[实际首屏](training/A/after/next/generated.png)
5. **另一路完成上斜。** 在[真实工作台](training/A/rest/rest185.png)记每只 20 kg × 10 次、余力 0、手记 185 秒。与约定 180 秒、时刻推算 200 秒分别存放。[保存值](training/A/rest/actual-1.json) · [新周报](training/A/rest/next/report.md)写“上次实际休息未填，本次手记 185 秒，休息待确认，自报余力 2→0 次，不更新原判断。”另测[秒表](training/rest/after/drop-both/return.txt)。执行条件允许时下一次练前仍会提示[上斜回升能否保持](training/follow/after/result.txt)。缺历史休息时只限制相应比较。

## 反例和证据核对

- **V03** [多周和短跟进](history/README.md)涵盖 11 条训练史和 14 条短对照。两版各复核 77 份周月签发。[独立行为断言](history/expected.md)从[36/53](history/before/check.log)到[53/53](history/after/check.log)。另从同一份旧库继续 3 条分支，12 份真实周月报告、48 张首屏、21 个弹窗、57 行原组引用。保持、反向、休息方法、无关记录、同日早晚、订正和失效分别检查。[迟到补录](timing/before_signature/2026-12-06.md)明确“12 月 1 日这场计入本周，12 月 5 日补录。训练早于 12 月 2 日的建议，不能用来验证这条建议。”
- **V02、V04、V07** [18 个分支](branches/README.md)分为 3 个条件或时间变化、6 个部位或组位、9 个缺项与零值。72 张首屏、63 个弹窗、211 行引用、18 份逐字节一致的下载。[高位下拉](branches/index.html#pull_month)首组 9→10→11，次组 11→9→7。[M06](branches/index.html#M06)原位置 12 单列，新位置 9→8。[换重再换回](branches/index.html#load)保留中间的 65 kg。[同日早晚](branches/index.html#same_day_reversal)分别定位。[未标部位](branches/index.html#squat)保留动作。[中止零次](branches/index.html#zero_reps)和未填分开。
- **V06** [方案与权限](options/README.md)原服务 9/9、正式工作台 9/9、连续确认 2/2。9 例中 8 例使用合成许可，1 例无许可。5 次明确确认只改对应计划，4 例无可确认入口。撤销许可、锁定、订正、酸痛、疲劳 5/5 拒绝，另查双标签页拒绝与草稿。旧入口回归 7/7，实际手存 3/3。[事件及修订](options/receipt.json)
- **V09** [同一库原组核对](visual/A/revision.json)中，11 月 25 日上斜在周报、月报和练前均指向同一工作组、修订 2、8 次。签发后订正到 7 次，已签内容仍为 8 次。[等待](generation/failure/390-pending.png)和[失败](generation/failure/390-failed.png)仍可读本地结果。[可选解释](explanation/README.md)在周月各两种尺寸共 4/4 条正式路径，8 份下载复核一致。另保留 8 个排查成功流程和 1 个审核拒绝流程，含重试共 14 次进程内受控响应。另有[练前](training/controlled/receipt.json)成功和锁定后迟到两次受控响应，及独立[失败注入](generation/failure/result.json)。各项单列，不把进程内响应计作真实模型。切换视图无模型请求，解释不能改变原组、图或权限。

## V08 视口、材质和操作

手机默认 390 × 844，桌面 1440 × 900。下表按视口顶部起算，约到 1 CSS 像素。核对元素边界、中心遮挡及实际截图。首屏时间为本机单次观测，不用于推断真人理解速度。

|案例 A|390 的主要元素上下沿|桌面|进入与切换|
|---|---|---|---|
|[周报](visual/A/week/receipt.json)|标题 161–190，图 224–516，身体 523–623，行动 669–692，条件 695–741，改判 745–766|[改判底部约 516](visual/A/week/light-1440.png)|历史链接进入 1.134 秒，三次切换 33.7、50.9、42.7 毫秒|
|[月报](visual/A/month/receipt.json)|标题 161–190，图 224–591，身体 598–695，行动 741–764，条件 767–813，改判 817–838|[改判底部约 513](visual/A/month/light-1440.png)|历史链接进入 1.429 秒，三次选日 31.1、28.0、42.8 毫秒|
|[练前](training/A/after/receipt.json)|计划和上次 315–528，记录 620–668，稍后 702–800|[计划和上次 312–525，记录 593–641，稍后 312–410](training/A/after/review-1440.png)|进入训练页到就绪 2.772 秒，两次键盘展开约 12 和 21 毫秒|

- **主页面和签发页。** 玻璃用于顶部导航和视图切换，数字、说明、警示保留实底。实测系统跟随、手选[浅](visual/A/week/light-390.png)和[深](visual/A/week/dark-390.png)、[减透明实底](visual/A/week/solid.png)、[高对比和减少动态](visual/A/month/contrast.png)、[强制色](visual/A/month/forced.png)及[禁用滤镜样式](visual/A/month/no-filter.png)。按浏览器实际样式和黑白底合成检查，所测正常文字最低 4.832∶1，必要图形 3.944∶1，焦点 4.935∶1，玻璃文字 5.051∶1。禁用滤镜是 CSS 模拟，未在缺少滤镜能力的老设备上验证。
- **图形与证据。** 主图按钮检查 44 × 44 下限，表格、选中状态、原组弹层和键盘关闭后焦点返回都已核对。[390 大字](visual/A/week/large-390.png)、[320 大字](visual/A/month/large-320.png)、[横屏](visual/A/month/dark-844.png)、B 的完整跟进与 A 点开日期后的下方行动可能需向下滚动。所测页面无横向溢出，A 图表实点无页面异常、外网请求、账本变化或控制台错误。
- **训练工作台。** 宿主和嵌入页分别核对系统跟随、[深色](training/A/after/dark-390.png)、实底、[大字](training/A/after/review-320-150.png)、[横屏](training/A/after/landscape.png)、[减少动态](training/A/after/motion-390.png)、[强制色](training/A/after/forced-390.png)和[高对比](training/A/after/contrast-390.png)。工具栏用玻璃，表单、计划和实绩为实底。[明暗截图像素抽样](training/checks/contrast.json)文字最低 5.602∶1，范围图形最低 3.142∶1。抽样不涵盖所有页面控件。390 下练前睡眠需向下看。

## 自动化、兼容性和性能

|核对内容|实际结果|
|---|---|
|附件原始事实|[旧 verify](checks/kit-verify.txt)仅核实旧包。[七个脚本两版重放](original/README.md)服务 49/49、手机 26/26、实点 20/20、原组 147 条、复核点 49 个。14 份阅读文字变化。|
|正式工作台|[练前实走](training/README.md)包括早期 9、4.19 的 14、4.20 的 10、导航 25、4.21 的 12 和 A 的 2 条，共 72 条。另有 2 条受控解释，修前另跑 13 条。|
|专项|[随包 pytest 365](checks/kit-tests)、[图表及阅读 177](checks/graph-many)、[历史 18](history/chinese-method-green.log)、[方案 254](options/targeted-final.log)、[练前 263](training/checks/pytest.log)全部通过。各套用例重叠，不能相加作为独立用户数。|
|全量|[最终 12 个进程](checks/full-04/summary.json)收集、执行并通过 4,416/4,416 项，源码前后摘要与交付文件匹配。[Node 20/20](checks/node-final.log) · [Ruff 通过](checks/ruff.log) · [语法与差异](checks/script.log) · [补丁正反向 63/63](checks/files.json)|
|兼容|4.17 至 4.21 各取 W02、ordinary、M01 三份原服务签发，共 15/15。服务读取 465 次，候选 390 和 1440 下载共 30 次，正文和原件逐字节一致，签发和分析账本未变。历史可读文字从“返回当前周期复盘”向下核对，排除品牌和新增外观控件。沿原签发版本阅读，不给旧件补图。[旧 4.17](compat/417/old/W02/report.md) · [同份重开](compat/417/reopened/W02/history-390.md) · [4.21 示例](compat/421/reopened/M01/receipt.json) · [总核对](checks/audit.json)|

### 四个历史重开样本

每个样本首次 1 次、随后热读 30 次，p95 取排序第 29 值。计时从历史打开按钮点击到页面就绪并核对签发身份，下载另计。未清空操作系统缓存。四项均符合首次不超过 3 秒、热读 p95 不超过 1 秒。124/124 次下载按签发摘要核验，无新增分析、模型调用或写入。[汇总](scale/summary.json) · [构建摘要](scale/build.sha256) · [数据核对](scale/verify.log)

|样本|场 / 工作组|浏览器首次，秒|热读 p95，秒|首次生成，秒，仅观察|
|---|---:|---:|---:|---:|
|[周报多目标](scale/week-ui/targets.json)|71 / 213|0.847|0.392|24.497|
|[周报普通](scale/week-ui/personal.json)|2 / 16|1.517|0.415|10.469|
|[月报多目标](scale/month-ui/targets.json)|312 / 966|1.464|0.657|21.289|
|[月报普通](scale/month-ui/personal.json)|6 / 48|1.537|0.514|6.376|

## 暴露的问题与未测范围

- [图表修前 3 项失败](checks/chart-before.log)。第一轮结构化引用中有字典导致[9 项失败](checks/chart1)，修后同套[26 项通过](checks/chart2)。[首次全量](checks/full-01/summary.json)4,408 通过、7 失败。5 项仍依赖旧 Markdown 标记，另 2 项发现换序时辅助动作会抢占重点。调整断言与动作优先级后[第二轮 4,415](checks/full-02/summary.json)通过。补解释范围回归后[第三轮 4,416](checks/full-03/summary.json)通过。移除 JS 一行行尾空白后用最终文件重跑全量、Node 和规模测量。
- [首次规模读取](checks/interim/scale/scale01.log)发生菜单选项超时，另发现[深底控件对比问题](checks/interim/scale/failed.png)。修正样式和菜单实点驱动后[第二轮](checks/interim/scale02/summary.json)和[第三轮](checks/interim/scale03/summary.json)通过。最后一轮周报进程曾以 143 退出，[普通样本只完成 14 次](checks/interim/scale04-partial/week-ui/personal.json)。保留原始结果，用同一批冻结签发件重新完成周报两例，月报单独执行。表中没有拼接中断的部分。
- [首次照文档复现](checks/interim/doc-check-first.log)时，临时目录嵌在父仓库下，Git 跳过了路径。已在复现说明设置 Git 查找边界，重新从归档展开。[63 个摘要、图表测试、反向应用和目录比较](checks/doc-check.log)通过。[离线入口](checks/offline.json)验了 11 页、64 次操作、1,105 个不同文件路径，无缺失链接、外部请求、页面错误或横向溢出。
- 首次尚未准备索引的合成资料库可能出现“资料或用途审核已有更新”，即使刚签发也可能让人误读。已记录[初建与已准备索引的差别](explanation/README.md)，保留审核提示。可选解释只针对所选动作，另标周内配对范围。
- 仅使用合成数据，真实模型调用、私人或生产数据、真人试用、实体设备均为 0。独立 AI 看图 7 张，见[复述与后续修正](review.md)。[WebKit 启动检查](visual/webkit.log)缺可执行文件，未跑 WebKit 页面。未测真实 iPhone Safari、安全区、系统屏幕键盘、屏幕阅读器、训练效果和真人理解率。主矩阵为 Chromium 模拟视口。
- [起始状态](checks/initial-status.txt)的 3 个删除及 7 个未跟踪项原样保留。[打包前核对](checks/final-status.txt)与[完整清单](manifest.sha256)可查。未提交、推送或部署。
