# HealthZIP 4.24 开发与验收报告

2026 年 12 月 14 日 · DonJonMao/apple · feat/healthzip-monthly-v3 · 隔离合成数据

**结论为 19 项已通过，1 项部分验证。** P0 四项、P1 十三项、P2 两项通过。第 17 项保留触控尺寸和跨设备验证缺口。十条流程均有操作回执，覆盖有重叠。可在本地合成副本试用，暂不作线上发布判断。未提交、推送或部署。

[按用户任务对照](index.html) · [报告全文](library.html) · [逐项记录](acceptance_424.csv) · [体验审阅](review.md) · [复跑](replay.md) · [恢复](rollback.md) · [补丁](source/HealthZIP_4.24.patch)

## 先看这四次操作

1. [换侧后看计划](index.html#01)。先前为左手确认的“无关”曾允许右手从 20 kg 加到 22.5 kg。现在看到原回答与待核对提示。旧按钮不能写入，重新明确确认无关且器械可用时仍可单独改计划。
2. [中止后只做热身](index.html#02)。过去一次热身会让 65 kg × 8 的选择重新出现。现在能同时查到 60 kg × 12 的最近完成和后来因痛中止的那一组。热身后仍能手记，不能据此加重。
3. [离线只改余力](index.html#03)。以前选了电脑端 9 次，手机仍显示 8 次，下一次保存又把 8 写回电脑。现在重连后两端都是 9 次，只改余力为 1 时原次数和发生时刻保留。
4. [练完补一句备注](index.html#04)。旧版会清掉整场感受、时长并更新结束时刻。现在补记后仍是 7 分、45 分钟、18:45 结束。主动填写 0 与主动清空另有实际操作。

## 验收基准与证据规则

独立评审产品为 `401b4e61`，本地起点为 `0c602523`，其间 6,245 项差异都在旧验收目录。保留旧交付、已有三份文档删除、未跟踪资料和原索引状态。工作区初态见[原始列表](checks/initial.txt)及[分支记录](checks/start.txt)。以起点的隔离源码副本跑修前，以最终冻结副本跑全量、专项和主要流程。最终改动共 69 个文件，含 11 个新增。归档提供文件清单与补丁，完整重跑需要另备上述仓库与依赖。

- [原任务](kit/HealthZIP_424_Codex_Prompt.md)、[独立评审](checks/REVIEW.md)、[原始问题](checks/findings.json)、[先验判断](checks/expected.md)和[合同审查](checks/contracts.md)分开保留。4.23 归档先跑出[六项不符](checks/archived.json)。另起副本真实复跑也得到[六项不符](checks/before-six.json)，退出码 1。最终[六项匹配](checks/after-six.json)，退出码 0。只用这些结果核对脚本覆盖字段，业务状态另看写入和对照。
- 每条主线使用独立合成库，长历史、指定业务时刻与许可由夹具预置。浏览器操作使用本地 Chromium 以及正式入口。跨库核对动作、器械、侧别、组位、日期和业务输入，同库核对 UUID、修订、发生与可见时刻。独立连接核对关键写入。下载和重开按同库同一签发查字节。错误发生时保留日志和现场，不将打开页面、组件试读、直接服务调用折算成整条浏览器流程。
- 第一层看任务和实际变化，第二层看可比条件和反例，第三层查原组或原文。实记可以保留缺项，只有符合条件的实绩用于相应比较。计划采纳仍须许可、器械与状态均有效，并经本人确认。普通回看使用当前已知资料，专门的回放、签发和练前记录使用各自截止时间。
- [CSV](acceptance_424.csv)保留原表的编号、复现输入、原始断言和对照要求。下表每行从“首败”查看原始结果，从“修后”查同口径复跑，从“对照”查对应分支或复核。图中仅列实测到的尺寸和操作，旧版没有的按钮单列新版证据。第 20 项的图仅示总览，证据是同进程测试日志。

## 01 至 20 逐项结果

### 01　换侧后，旧的“无关”还能用吗 · P0 · 已通过

[首败](before/train/side.json)　换成右侧后仍可把 20 kg 计划改为 22.5 kg。

[修后](after/train/side.json)　同一实例换侧后要重新核对。旧按钮被拒，手记仍可用。 state_log、state_scope、review_option 绑定原物理条件、修订和场次，重新读库核对。 复核见 tests/integration/test_training_guard_424.py、train/scripts/audit.py。

[对照](after/G/390/side/receipt.json)　原侧有效确认仍能采纳，双侧交换、切回、并发修改不继承豁免。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#01)

### 02　一次热身能消除上次中止吗 · P0 · 已通过

[首败](before/train/history.json)　60 kg 因痛中止后只热身，仍给出 65 kg × 8。

[修后](after/train/history.json)　保留最近完成和受限尝试，只有热身时不再恢复加重。 daily_history 和 daily_decisions 分别检索完成组与未复核尝试，按组位和时刻更新。 复核见 tests/integration/test_training_guard_424.py、train/scripts/audit.py。

[对照](after/G/390/warm/receipt.json)　无中止可到 65 kg。热身、草稿、跳过和无许可都不能作为解除依据。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#02)

### 03　保留电脑端后只改余力 · P0 · 已通过

[首败](before/offline/conflict/results.json)　电脑端 9 次，离线页仍显示 8 次。再填余力，电脑端也变成 8。

[修后](after/offline/conflict/results.json)　保留电脑端 9 次，重连仍是 9 次。只改 RIR 为 1，次数与发生时刻不变。 training/offline、service 和 offline_recorder 用实际接受行重建编辑基线，按字段提交。 复核见 tests/training/test_offline_recovery_424.py。

[对照](after/H4/H/http.json)　选本机 8 次也已操作。复验丢回执、后继草稿、再修订和近期列表外的记录。 未测同一设备多标签同时操作。 [同屏实测与更多原件](index.html#03)

### 04　结束后只补一句备注 · P0 · 已通过

[首败](before/offline/notes/results.json)　补备注后整场感受、时长丢失，结束时刻变化。

[修后](after/offline/notes/results.json)　仅保存备注，RPE 7、2,700 秒和结束时刻保持原值。 update_session 逐项合并，阻止重复 end_session，补记草稿独立保存。 复核见 tests/training/test_offline_recovery_424.py。

[对照](after/H4/H/frozen.json)　明确清空、0、重试、双端并发和旧客户端另验。 旧客户端需更新才能补记。 [同屏实测与更多原件](index.html#04)

### 05　这台器械有这个重量吗 · P1 · 已通过

[首败](before/train/gear.json)　只有 40、45、50、55 kg，仍能采纳 60 kg × 12。

[修后](after/train/gear.json)　只读的上次 60 kg 仍可查，计划维持 55 kg，不能写入缺失档位。 daily_decisions 和 option_scope 核对真实单位、口径和可用集合，确认时再验。 复核见 tests/integration/test_training_guard_424.py、train/scripts/audit.py。

[对照](after/G/390/gear/receipt.json)　含 60 kg 的对照可采纳，55/65 空档、磅制、无许可和并发改档分别检验。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#05)

### 06　上一场出错，下一场还能同步吗 · P1 · 已通过

[首败](before/offline/copy/results.json)　结束后复制新组被拒，下一场也堵在队列里。

[修后](after/offline/copy/results.json)　第二场先落库，单边 30 kg × 12、RIR 1。撤销旧坏事件后，保留两场，无待发。 离线页区分拒绝与未知结果。接收端按独立场次维护顺序，重试沿用原事件。 复核见 tests/training/test_offline_recovery_424.py。

[对照](offline/assert-after.json)　正常连续两场、遗留队列、备份恢复、同 ID 异内容都有单独结果。 不涵盖设备丢失、浏览器主动清除存储。 [同屏实测与更多原件](index.html#06)

### 07　随手记三次，能看出什么 · P1 · 已通过

[首败](before/root/controls/result.json)　只录重量和次数时，月报把缺条件说成“条件已变”。

[修后](after/root/controls/result.json)　60 kg 三场依次为 12、10、8 次。先列实记，再指出器械和重量口径未确认。 free_recording 与工作台记录条件选择，报告按原组和缺项组织，保留日常比较。 复核见 tests/training/test_free_recording_424.py、tests/integration/test_work_reading_424.py。

[对照](after/E/new-month.md)　只补口径或器械仍不判下降。补足日常条件即可判断，换重和换设备分开。 缺的条件不追认历史，确认自本次起生效。 [同屏实测与更多原件](index.html#07)

### 08　最近一次中止去哪了 · P1 · 已通过

[首败](before/root/abort/progress.txt)　进展只列 8 → 10 次，11/27 中止没有出现。

[修后](after/root/abort/progress.txt)　先看 11/27 的 0 次中止和原组修订，再看 11/24 的 10 次和已完成对比。 sequence_review 依工作组实记选最近尝试，分别保留可比较完成组。 复核见 scripts/progress_open.py。

[对照](after/proof/abort/progress.txt)　另测只有中止、次组中止、受限完成 12 次、两次完成之间中止。 演示以当前可见修订回查，历史签发单独核验。 [同屏实测与更多原件](index.html#08)

### 09　中止前撑了多久、走了多远 · P1 · 已通过

[首败](before/reports/timed/month.md)　18 条来源行有 16 条把已做、未填或非次数写成 0 次。

[修后](after/reports/timed/month.md)　17 秒、23 米、未填、0 次和 4 次分开保留。力竭和动作限制分别呈现。 report_attempts、report_reading 与 report_graph 使用实际测量字段、限定信息和原原因。 复核见 tests/integration/test_work_reading_424.py、tests/integration/test_report_graph_interface_423.py、scripts/verify_results.py。

[对照](checks/final-green.json)　9 个独立中止组、18 条引用未删除。图表、原组弹窗和正式下载逐一核对。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#09)

### 10　“至少两次”还是正好两次 · P1 · 已通过

[首败](before/reports/interval/month_reader.json)　原始余力有下限，弹窗和部分表格写成未填。

[修后](after/reports/interval/month_reader.json)　按原记录显示 3、≥2、≥1，明确下限。已知的零保留，未填写不补零。 rir_bounds、rir_label 和冻结图形复用限定词与区间。 复核见 tests/integration/test_report_graph_interface_423.py、scripts/verify_results.py。

[对照](after/reports/interval/month.md)　周月表格、对话框、历史重开、真实下载分别核查，另有未填和 0 的自由录组。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#10)

### 11　问训练后的睡眠，能得到答案吗 · P1 · 已通过

[首败](before/root/questions/differ.json)　动作方向混成支持和反证，练后没有记录时仍用完成次数回答。

[修后](after/root/questions/differ.json)　平板最近 +1 次、上斜 −1 次、夹胸持平。另一个问题回答 4 场中 0 场有练后对照。 body_questions、work_set_reading 和 question_page 用动作与时间方向分别组织 W1、W2。 复核见 tests/integration/test_work_reading_424.py、tests/integration/test_questions_sdnn_424.py。

[对照](after/J/stopped/390/08-W2.txt)　练前不计练后，疲劳 0 是已填。同一晚对照多场只算一夜。抽查 W4、W5、W6。 练后 24 小时是观察范围，未验证真实生理效应。 [同屏实测与更多原件](index.html#11)

### 12　最近实测还是日中位数 · P1 · 已通过

[首败](before/apple/I/05-weight-card.txt)　12/13 的 80 kg 日值被当成最后一次称重。

[修后](after/apple/I/05-weight-card.txt)　家用秤 20:00 实测 82 kg，日中位数 80 kg，2 次。旅行秤另列。 身体工作区保留来源与逐次原值，问题分析区分最新读数和日统计。 复核见 tests/integration/test_apple_history_424.py、apple/verify.py。

[对照](after/apple/judge.json)　按实测 +1 kg，按日值 −1 kg。并列时刻、单位、主测量和修订另测。 另见 after/apple/browser.json。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#12)

### 13　回看上周末补导的两天 · P1 · 已通过

[首败](before/apple/I/06-custom-weight.txt)　12/14 补导后，用普通自定义范围查 12/12–13 仍为空。

[修后](after/apple/I/06-custom-weight.txt)　普通查询可查迟到资料。切到当时回放，截止 12/13 仍看不到后来导入的数据。 body_workspace、workspaces 和缓存分开使用事件区间和可见截止时刻。 复核见 tests/integration/test_apple_history_424.py、apple/verify.py。

[对照](after/apple/I/08-replay.txt)　腕表 300 / 1,100 步、手机 900 步。睡眠 7.5 和 6 小时分来源核对。 历史回放只代表当时可见资料。 [同屏实测与更多原件](index.html#13)

### 14　同一个 ZIP 后来同意补导 · P1 · 已通过

[首败](before/apple/I/steps.json)　整包指纹命中后，扩大选择仍未写入新类别。

[修后](after/apple/I/steps.json)　按关、开、开、关重导同一文件，周期记录数为 0→1→1→1。 apple_xml 以成功覆盖范围补查明确选择的类别，保留真实到达时间。 复核见 tests/integration/test_apple_history_424.py、apple/verify.py。

[对照](after/apple/I/16-cycle.txt)　重复授权不重复写入，最后关闭不删除旧事实，失败可重试。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#14)

### 15　同晚体重出现两个版本 · P1 · 已通过

[首败](before/apple/backend.json)　旧包加新包静默混算为 80 kg，单独新包为 79 kg。

[修后](after/apple/backend.json)　冲突进入待核对。选择晚间 80 后当日为 79 kg，旧签发仍为原件。 apple_history、weight_review 与账本保留两条候选和选择记录，弱身份不自动覆盖。 复核见 tests/integration/test_apple_history_424.py、apple/verify.py。

[对照](after/apple/I/21-revised.txt)　同版本不同值、不同来源、次序反转及同秒多次分别核查。 选择前后独立查库见 after/apple/I/steps.json。 弱身份仍需本人选择，不能自动证明同一测量。 [同屏实测与更多原件](index.html#15)

### 16　录完首组后，看哪一组 · P1 · 已通过

[首败](before/journey/B/receipt.json)　首组保存后，次组失去上次 9 次的上下文。结束页先显示复制和旧回顾。

[修后](after/journey/B/receipt.json)　下一组旁显示 60 kg × 9 次、RIR 2。结束先看实绩和更正。开练 17:00、末组 17:14、结束 17:25。 training_context、工作台与总览按阶段展示计划、原组、建议与本场小结。 复核见 train/scripts/audit.py、apple/verify.py。

[对照](after/F/390/timed/receipt.json)　第 1 组先录，不跳组。另有平板少 2、上斜多 1、夹胸持平及未做对照。 键盘遮挡按缩短可视区域模拟，未在实体机测试。 [同屏实测与更多原件](index.html#16)

### 17　日期、输入和焦点看得清吗 · P1 · 部分验证

[首败](before/apple/controls/controls.json)　浅色日期实测对比度约 1.01∶1，折叠标题也难辨。

[修后](after/apple/controls/controls.json)　日期与输入对比度 15.75∶1。保留玻璃导航，正文、文字和输入有独立底色。 glass.css、主题、工作台和冻结图形调整控件、焦点、字号与压缩失败时的文字。 复核见 apple/verify.py。

[对照](after/fallback/390.txt)　浅深色、窄屏、150% 字号、焦点和禁用态实测。未做完整无障碍认证。 Chromium 实测。无 Safari、实体机、读屏器或全面控件状态组合认证。 [同屏实测与更多原件](index.html#17)

### 18　月初下降，最近回升 · P1 · 已通过

[首败](before/J/rebound/390/02-first.txt)　末段已经回升，旁边的文字仍在解释“近期回落”。

[修后](after/J/rebound/390/02-first.txt)　最近五场 7→9→10→11→12 次，连续回升四次。早期四次下降缺睡眠对照。 report_observations 与 report_graph 分开近期方向和全月覆盖，按真实日期标中止。 复核见 tests/integration/test_work_reading_424.py、tests/integration/test_report_graph_interface_423.py。

[对照](after/J/stopped/390/receipt.json)　11/24 中止可点，11/27 正常完成。另测月中高点、仅 1/5 配对及换序。 合成数据和本地环境，未评估真实训练效果。 [同屏实测与更多原件](index.html#18)

### 19　重复运动会重复计数吗 · P2 · 已通过

[首败](before/apple/backend.json)　父运动只有 1 项，统计和子事件各从 1 项增至 3 项。

[修后](after/apple/backend.json)　相同子事实都保持 1 项。真正新增的事件多 1 项。 按父身份、原始字段与同包重复次数核对，保留旧审计行。 复核见 tests/integration/test_apple_history_424.py、apple/verify.py。

[对照](after/apple/migration.json)　重复包、不同区间、同值多次、空字段和逆序。旧库批次身份不足的保留待核。 老库部分子项缺批次来源，仅保留审计并标待核，不主张可推回真实重复次数。 [同屏实测与更多原件](index.html#19)

### 20　调换测试顺序是否改变结果 · P2 · 已通过

[首败](before/apple/ab.log)　同一进程先跑总览替换用例，下一例沿用测试日期。反序正常。

[修后](after/apple/ab.log)　两个顺序的原 234 项和现有 239 项分别全过。单跑、混排也通过。 overview 在使用时读取模块中的函数，避免首次导入长期持有临时替换。 复核见 apple/verify.py、tests/integration/test_workspace_summary_ui.py、tests/integration/test_workspace_switching.py。

[对照](after/apple/regression-234.log)　未结束训练完成数 0，结束后 1。本问题只证明测试污染。 对照图展示总览正常入口，顺序问题以两次测试日志为准。 复现的是测试污染，不能据此推定线上日期错误。 [同屏实测与更多原件](index.html#20)

## 十条用户流程和单项的关系

下面每行都给出本人要做的事、下一次操作和实际结果。相关问题编号表示复用证据，不再累计为新的测试项。每条流程的逐屏读数、容易误点处和第二层才可读的限定条件见[体验审阅](review.md)。

| 流程与关联项 | 从入口到下一步 | 读到什么，实际改变了什么 |
|---|---|---|
| [A](index.html#A) · 16、18 | 周月签发，点 11/10 睡眠与原组，返回全月，再去训练只录平板，结束后看下周 | [405 分钟](after/journey/A/month/counter.txt)时推举 9→10 次。12/5 只新增 60 kg × 10、余力 2。[下周](after/journey/A/next/report.md)只更新平板，上斜待核，原下载不变 |
| [B](index.html#B) · 01、02、16 | 先录平板首组 12 次，再到第 2 组，结束后查报告。另试换重、刷新草稿、肩部影响和明确无关 | [两项推举首组 10→11、次组 10→9](after/journey/B/receipt.json)。首组已记，次组输入仍空且有 9 次参照。[65 kg 仅为草稿](after/journey/weight/receipt.json)，[受影响](after/journey/affected/receipt.json)和[明确无关](after/journey/unrelated/receipt.json)只改变相应范围 |
| [C](index.html#C) · 12、13、16、20 | 空库实际上传、重导、跳过，增量同步，查看心率、换表、返回，别名找动作，再更正 | [三组](after/apple/Cdriver/C/three.txt)区分余力未填、0、2。[更正](after/apple/Cdriver/C/corrected.txt)保留原发生时刻。另库总览[未结束 0 场、结束 1 场](after/apple/resume/resume.json) |
| [D](index.html#D) · 08、09、10、18 | 查 11/25 上斜原组，订正，再打开旧周月、练前和新报告，检查可选解释 | 同组[修订 2 的 8 次改为修订 3 的 7 次](after/visual/A/revision.json)。旧件仍为 8，[新月报](after/visual/A/corrected/report.md)为 7。解释[迟到与附加](after/controlled/receipt.json)另库受控验证 |
| [E](index.html#E) · 07、08、11、16 | 空库总览开始，不建模板，六次开练。看进展、问题、周月，第四次确认条件，第五次沿用，第六次换器械，回到历史更正 | [26 步](after/E/ledger.json)中前三场 60 kg × 12、10、8 次只列实记。补足条件后才比较适用场次。第三场改为 7 次，旧件不变。[新月报](after/E/new-month.md)列 6 场 6 组 |
| [F](index.html#F) · 02、08、16、18 | 跨七周，空一周后从总览开始。先记首组，再录次组和休息，跳过上斜一组，夹胸中止，结束、重开、预览、签发 | [首组 11→12、次组 9→10](after/F/390/timed/week/report.md)，手记休息 185 秒。上次未填休息，仍待核对。[月报](after/F/390/timed/month/report.md)分开空周、跳过、未填和中止 |
| [G](index.html#G) · 01、02、05 | 从模板进工作台，换侧和换档各用独立对照。点旧候选、刷新、重核，第二连接改条件，再确认 | [换侧](after/G/390/side/receipt.json)不继承豁免。[撤掉 60 kg 档](after/G/390/gear/receipt.json)后拒旧确认，恢复并重新核对才改本组计划。草稿和实绩不动。[仅热身](after/G/390/warm/receipt.json)不恢复加重 |
| [H](index.html#H) · 03、04、06 | 从接收器下载离线页，断网、冲突、丢回执、重试、补记，注入原版遗留事件，重启接收器后继续第二场 | [23 个快照](after/H4/H/steps.json)和[22 条 HTTP 收发](after/H4/H/http.json)对齐。选 9 次后只改余力为 1。补记保留 7 分和 2,700 秒。次场 30 kg × 12、余力 1 入库。撤销被拒项后 0 待发 |
| [I](index.html#I) · 12–15、17、19 | 总览上传周末 ZIP，查本月和两日，换来源、回放、扩大许可、核对晚间读数，再导运动新事件并重开旧月报 | [独立读库](after/apple/I/steps.json)显示家用秤最近实测 82、日值 80。选定晚间 80 后日值 79。重复包不增加计数。新增事件只多一项。[旧件](after/apple/I/24-reopened.md)保持，[新月报](after/apple/I/25-new.md)使用现有修订 |
| [J](index.html#J) · 08–11、17、18 | 总览进复盘，点图和原组，查身体与同月问题，下载和重开。另禁用浏览器解压能力 | [15 场划船](after/J/rebound/390/receipt.json)末五场 7→9→10→11→12。另一库[11/24 中止](after/J/stopped/390/receipt.json)，11/27 完成。查看不改数据。[图形解压失败](after/fallback/390.json)仍可查关键记录和下载 |

### 哪些是点击，哪些是服务验证

- 10 条主线均有真实产品按钮操作，A、B、D 增补了从总览开始的独立浏览器流程。[A](after/menu/A/menu/steps.json)和[B](after/menu/B/menu/steps.json)各留 14 张导航视口图，依次经菜单进入周、月、训练、下周，再点已保存复盘。各 12 项导航检查均通过，6 份签发共下载 8 次。历史和初始计划会话由服务夹具建立。旧驱动的 A、B 和三个变体从正式工作区 URL 直达，单列在 [journey](after/journey/)。
- D 的首轮按[服务订正](after/visual/A/revision.json)和浏览器回看分别取证。另起一库，在 11/29 20:01 和 20:02 从菜单实际签发周月、20:03 从总览开计划、20:04 点[工作台日历](after/menu/D/05-calendar.png)，[输入 7](after/menu/D/07-edit.png)时另一个连接仍读 8，保存后为[修订 3](after/menu/D/08-corrected.png)。20:06 从界面重签。原组 UUID 与起止时刻未改，旧周月回到已签页面刷新并下载，练前从服务重开。新开的训练未录新组。详见[同库回执](after/menu/D/receipt.json)。
- [C、I](apple/README.md)都从空库跑手机和桌面，I 每个视口修前 21 步、修后 25 步。旧版没有当时回放和体重冲突选项，不能在旧版完成这些点击。[E](free/README.md)六场都在真实工作台操作。F 练前状态预置，G 的问卷和候选有实际点击。G 的侧别、档位、仅热身分支各用独立对照，未把独立库串成一人连续改变全部条件的证据。另有服务命令和桥接重放，两类证据见[训练说明](train/README.md)。
- H 通过浏览器离线模式模拟网络变化。电脑端改值通过另一个服务连接，旧坏项从 4.23 实际点击采集后映射合成身份注入，复现存量队列。签发周月用服务完成。[离线说明](offline/README.md)另列五条附加浏览器路径。J 的两个例子各在 390、1440 实际点击。截图试读、直接 URL、服务和桥接探针都没有折算为额外的完整流程。

## 回归及独立核验

| 项目 | 最终结果与证据 |
|---|---|
| Python 全量 | [4,518 / 4,518](checks/full/summary.json)，20 分片。每项收集、执行、结束身份及计数一致，起止源码摘要一致，无跳过、预期失败或意外通过。[所有节点](checks/full/all-nodeids.json) |
| 新旧用例 | [与原 4,456 项对比](checks/test-changes.json)，新增 62，删除 0。训练条件 28、实记阅读 12、Apple 9、自由训练 6、离线恢复 5、SDNN 2 |
| 交叉专项 | [本轮新增及关键旧入口](checks/logs/targeted.log) 120/120，[4.23 专项](checks/logs/prior.log) 40/40，[Apple](after/apple/apple-tests.log) 54/54，[W6](after/apple/W6-tests.log) 25/25。各项互有重叠 |
| 进程顺序 | [修前 233 过 1 败](before/apple/regression.log)，[反序 234 过](before/apple/reordered.log)。最终原节点[原序](after/apple/regression-234.log)和[反序](after/apple/reordered-234.log)各 234/234。当前脚本[原序](checks/logs/regression.log)和[反序](checks/logs/reordered.log)各 239/239。A、B 单跑各 1，两序各 2，[混排一](checks/logs/mixed.log)和[混排二](checks/logs/permutation.log)各 18。未靠调序消除污染 |
| JS 与静态检查 | [Node 20/20](checks/logs/node.log)，工作台和图表语法退出码均为 0。[Ruff](checks/logs/ruff.log) 和 git diff --check 均通过。[原离线浏览器驱动](checks/logs/phone.log)通过 |
| 原始组与下载 | 7 库、14 份周月、20 个弹窗，9 个独立中止组共 18 条引用。[旧版 2 条正确](checks/first-red.json)，[新版 18 条正确，115 项核对全过](checks/final-green.json)，没有删去未填与中止。另在[桌面](after/desktop/reports/)重跑相同样本。正式下载与签发原文字节相同，数值与单位也独立检查 |
| 留出与追问 | [补充阅读](checks/reading.json) 14/14、[跨年等六库](after/cross/checks.json) 97/97、[历史跟进](checks/logs/history.log) 53/53。[另 9 库 11 份月报](free/holdout/README.md)核对重排、只加睡眠、换最近值及撤销。另测秒、米、单侧、同名器械、缺余力和空周 |
| 工作台 | [F、G 多分支](train/logs/audit.json)共 45 路，含基线 20 路和阶段候选 25 路，24 份下载逐份核对。最终重跑 [F](after/F/390/timed/receipt.json) 和 [G](after/G/390/) 的换侧、档位、热身主例。真实点击和消息核对相互独立 |
| 离线 | 同一组断言修前手机与桌面各 2/7，修后各 7/7。[独立连接](after/H4/H/steps.json)和[冻结读回](after/H4/H/frozen.json)见 H。另测选择本机、第二次并发修订、后继草稿、超出最近列表、旧版事件、同编号异内容、备份无凭据及恢复 |

原有 8 个测试或驱动文件随实现更新。三处分别断言新的练前、阅读视图和问题算法版本。图表测试同时保留 1、2 并覆盖 3。复用测试的包装函数透传新增关键字。工作台驱动改为聚焦后核对常驻的重量、次数、余力与修订。离线驱动允许显式选择本地 Chromium。Node 检查新增的延后确认条件字段。详见[补丁](source/HealthZIP_4.24.patch)和[文件清单](source/files.json)。既有反例仍在，测试总数不与专项、旧版或中间版本相加。

## 试读中额外发现并修复的情况

1. [独立试读](checks/independent.md)发现图上四场和标题三场不易对齐，且夹胸持平也可能被当成回落的反例。根因是完成场数与出现过的场次共用表述，身体证据又没有限在相应动作。最终[分列三场完成和一次中止](after/J/stopped/390/02-first.txt)，[反例核对两项推举](after/visual/A/month/2026-11-10-sleep.txt)。
2. [中间月报](checks/interim/E/new-month.md)在训练结束恰好等于窗口右界时把六组写成五场。首页现在按窗口内实际完成的工作组所属场次计数，[新报告为六场六组](after/E/new-month.md)。按整场结束计的明细单独标明口径。条件未确认也不重复逐场宣告条件改变。
3. [只有跑步的旧表述](checks/interim/apple2/I/25-new.txt)会误称没有训练，还假设有计划。根因是以力量工作组代替全部训练。[修后](after/apple/I/25-new.txt)说清力量记录为空，跑步另列，下一步只要求记录必要信息。
4. 试读 W6 时，未配对数据用空值占了原测量栏，且时区不直观。[最终页面](apple/questions/known/W6-unpaired.png)保留 06:15 的 99 ms，明确早于 07:00 睡眠结束。[08:30 的 46 ms](apple/questions/known/W6-pair.png)进入配对，1 天数据不判关联。W4–W6 在七库抽查 43 组页面。W4 主界面沿用默认合同，未启用旧行动目标入口，旧合同的目标和跟进只按服务测试覆盖。
5. [冻结报告链接](checks/interim/apple3/apple/links/controls.json)在浅色仍只有约 1.08∶1，因该链接未跟随同组控件使用前景色。最后一轮只调整 glass.css，[复验](after/apple/links/controls.json)浅色 15.75∶1、深色 14.22∶1，链接高 44 px。之后重新执行全量、专项、主流程、兼容、规模与离线核对。

## 视觉、可用性和仍有缺口的地方

[日期等公共控件](after/apple/controls/controls.json)测 34 组状态，另有 6 组冻结链接。浅色日期由约 1.01∶1 改至 15.75∶1，焦点 6.14∶1，禁用 6.25∶1。核对系统深色、浅色、降低透明、减少动效、表单焦点、禁用、日历及错误，保留顶栏与导航的玻璃效果。周报可对照上次和上周同期，月报按实际日期提取最近段和受限断点。没有可比条件的场次并排列实记。支持[离线周图](after/visual/A/week/replay.html)、[月图](after/visual/A/month/replay.html)和[解压不可用的文字路径](after/fallback/390.txt)。

浏览器为 Chromium 159.0.8154.6。包含 390×844、1440×900、320×844，320 与 390 的 150% 模拟字号，另用 514 px 可视高度点输入与保存。允许纵向滚动。**第 17 项部分验证**。部分日历格仍为 24–32 × 24 CSS px，低于 44 × 44 目标。未穷举所有前景、图形和背景的组合，不作完整无障碍认证。没有 WebKit、Safari、实体机、真实软键盘、读屏器、真实 Wi-Fi 断续或同机多标签离线并发的验证。未招募真人，未做专业医学、健康或训练效果审查，不能由本次结果推断用户偏好、误读率、肌肉增长或恢复状态。

## 版本、兼容和恢复

- [版本表](version.json)列出产品基线、实际起点和各候选差异。新周月签发为 `joint-period-report-4.24.0`。观察、阅读、冻结视图和图形分别为 `report-observations-10`、`observation-reading-10`、`report-reading-view-12`、`working-set-graph-3`。旧图按原字段读取，普通日报保持 `joint-period-report-4.12.0`。
- 练前回顾、阅读、状态范围、历史依赖分别为 `session-pretraining-review-1.11.0`、`pretraining-reading-7`、`training-state-scope-4`、`session-review-exercise-history-1.3.0`。签发和采纳核对状态、动作条件、有效档位与计划修订。旧凭据不授权新写入，[4.23 旧问卷和重新确认](train/compat/checks.json)分开检查。问题和上下文改用 `body-questions-1.6` 与 `question-period-context-3`。查询区间、可见截止、来源和修订分别影响读取。事件身份规则保留。
- SQLite 的 schema_version 为 5，仓库迁移修订 9→10，附属账本 1→2。范围写入 import_batch.apple_scope_json，体重选择单独入账。老库缺少足以确定批次的事实时保留审计和待核标识，不能复原同一包内所有真实重复次数。见[中断、升级、重开和恢复](after/apple/migration.json)。独立离线 HTML 需重新下载才能使用新补记逻辑。先保存本机备份，不要直接以旧程序打开新库。程序反向补丁和数据库恢复分别演练，步骤见[回退说明](rollback.md)。
- 从 [4.17](compat/417/) 至 [4.23](compat/423/) 各用原版本代码重建 3 份合成签发，共 21 份。每份服务重开 31 次，390 与 1440 下载和原件字节相同。另在[21 份独立副本](compat/after-edit/)中实际订正工作组并由新 SQLite 连接核对，每份服务重开 3 次。随后 390 宽实际展开旧版全部轨迹 3 份、关键记录 12 份、原组图形弹窗 6 份。所有旧签发对象、原文与下载仍一致。只读期间账本不变。新更正单独签发，不静默重写历史错误。

## 生成与可选解释

事实先出。无外部模型配置时，点击到事实可读、下载可用的观测秒数分别为 [W02](after/elapsed/W02/result.json) 1.9009 / 1.9344、[M01](after/elapsed/M01/result.json) 2.2075 / 2.2764、[M06](after/elapsed/M06/result.json) 1.6287 / 1.6690。[模拟失败](after/elapsed/failure/result.json)在 1.4302 秒可读事实，4.7093 秒显示失败。

受控回答下，点击到事实预览、解释完成的秒数分别为[周报 390](after/explanation/week-390/receipt.json) 1.508 / 3.131、[周报 1440](after/explanation/week-1440/receipt.json) 1.474 / 3.241、[月报 390](after/explanation/month-390/receipt.json) 2.484 / 4.109、[月报 1440](after/explanation/month-1440/receipt.json) 2.536 / 4.777。完成件关联事实件且身份不同。两版重开与各自下载一致，事实和权限未被改写。[练前等待与锁定后迟到](after/controlled/receipt.json)使用受控回答。无效来源、无效数字、跨修订缓存失效与失败保留事实另见[全量节点](checks/full/all-nodeids.json)中的 muscle_judgment_model、monthly_reading_revision 与 monthly_reader_routes。

生成无耗时门槛。以上时间均为一次实际观测，不能推算真实模型速度或质量。真实模型调用 0 次。真实首答分母、通过率、拒绝理由、修复次数和额度均未验证。

## 历史重开性能

在 [Linux arm64、Kunpeng-920、192 逻辑 CPU](scale/host.txt) 上，开始负载为 52.95 / 41.32 / 31.67。生成准备与部分回归重叠，后续用 Chromium 实测点击历史至正确冻结身份出现且 Streamlit 空闲。每库新应用首次 1 次，未清操作系统缓存。再热读 30 次，升序第 29 个为 p95。门槛分别为 3 秒和 1 秒。

| 样本 | 场数 / 工作组 | 首次秒 | 热读 p95 秒 | 下载与原件一致 |
|---|---:|---:|---:|---:|
| [周报多目标](scale/week-ui/targets.json) | 71 / 213 | 1.0592 | 0.3996 | 31/31 |
| [周报普通](scale/week-ui/personal.json) | 2 / 16 | 1.4833 | 0.5026 | 31/31 |
| [月报多目标](scale/month-ui/targets.json) | 312 / 966 | 1.5514 | 0.5123 | 31/31 |
| [月报普通](scale/month-ui/personal.json) | 6 / 48 | 2.0130 | 0.5997 | 31/31 |

[四组汇总](scale/summary.json)全部满足本机门槛，124 次下载无差异。浏览器读取前后账本一致。月多目标 966 组中，918 组归入当前目标，48 组未归入。服务计时留在各自原始文件中。

## 失败记录和再次验证

| 发生阶段 | 原因、处理和复测 |
|---|---|
| [中间全量](checks/interim/mid/full/summary.json) | 4,452 过、4 败。冲突组被误当成参考、旧 API 许可入口受影响，另有版本预期和包装函数关键字不匹配。修正两处产品回归、更新两个测试合同，再收集新增节点 |
| [第一版](checks/interim/f1/full/summary.json)和[第二版](checks/interim/f2/full/summary.json) | 各 4,514 过。首轮 [Node 19/20](checks/interim/f1/logs/node.log)、[旧驱动缺默认浏览器构建](checks/interim/f1/logs/phone.log)。分别核对延后条件字段、显式使用已安装 Chromium。另一个浏览器驱动停在中止弹窗，保留[原始失败](checks/interim/f2/browser.log)，改为核对原组后按 Escape 关闭再下载 |
| 核验程序 | 首次[数值显示判断](checks/interim/decimal-notation.json)误要求整数的尾随小数，改按实测格式核对数值和单位。[复制时遗漏旧队列](checks/interim/missing-legacy/)导致缺件退出 2，补齐后在新目录复跑。首轮[原文页等待](checks/interim/gallery1.log)过早，改为等候选项加载后实读和校验摘要 |
| [第三版](checks/interim/f3/full/summary.json)和[最终版](checks/full/summary.json) | 补入边界与 W6 共四项后均 4,518 过。二者仅 glass.css 有差异。最终[桌面一次应用启动中断](checks/interim/f4/desktop.log)，保留现场并在新目录重跑全部四分支。4.17 和 4.18 原格式没有 observation_summary，[初次脚本取键失败](checks/interim/f4/edit-417.log)。改按原签发实际字段集合逐项比对，并继续核对全部对象摘要和下载，全部 21 份重跑通过 |

## 交付和完整性

[源码快照](source/final-files.json) SHA-256 为 `6c66981f4af2ff7c7cf2beb4bf7e7590d9ef3688ee438de175ddb8d0a4bc0034`。它是文件摘要映射按固定格式序列化后的摘要。[补丁](source/HealthZIP_4.24.patch) SHA-256 为 `e7f688eaebe1af9855c11fd5f235be0447459f41cd6ec0fbaf2a5850690877f0`。在临时克隆中[反向、正向、再次反向](checks/patch.log)逐次核对全部 69 个文件，没有改动用户索引。最终[工作区核对](checks/final-worktree.json)另列。

断网打开 [index.html](index.html)，10 条用户任务、20 个问题入口、332 组同宽图像对照。默认先看不建模板的 E。原文库含 806 个文件，计入下载副本、重开、历史版本及受控解释，不代表 806 次独立签发。图像对照也含跨问题复用。见[离线浏览器回执](checks/offline/result.json)与[标准库核对](checks/delivery-audit.json)。文件级摘要见 [SHA256SUMS](SHA256SUMS)，仅排除清单自身。ZIP 旁单列压缩包摘要和解压后验证结果，避免把自身摘要写入包内。复核从[这里](replay.md)开始。
