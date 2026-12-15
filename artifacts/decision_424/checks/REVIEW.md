# HealthZIP 4.23 用户体验与代码复核

2026-12-14 · 上海时间 · [GitHub 固定提交](https://github.com/DonJonMao/apple/commit/401b4e6109a95e2b7bac29284c808e2bfd8a7618)

我会用它记录训练、查原组和阅读已确认条件下的走势。暂不建议把当前版本作为唯一的离线记录副本，也不建议直接依赖它调整训练重量。优先修正会把限制套错动作、会改变已确认实绩的路径。

审阅固定在 401b4e6109a95e2b7bac29284c808e2bfd8a7618。4.23 交付包的 952 个候选文件、65 份改动文件逐个与提交核对，未发现差异。6,244 个包内文件包括校验清单本身，另外 6,243 项按清单校验均通过。

独立使用合成数据和临时 SQLite。新用户从空库经正式界面录入三场、从菜单生成本周复盘。另有七种条件对照、五个动作进展场景、四组问题分析、26 个计划试验库、七库 14 份签发与 20 个原组弹窗、四个离线同步分支，以及多源 Apple 健康 ZIP。不同矩阵的任务有交集，不累加成用户数。

空库能直接开练，三场实绩保存成功。确认日常比较条件后，未指定肌群、无专项协议的动作也能总结趋势。真换重、换器械可分段。月报能提醒最近中止。正常离线备份在新浏览器上下文中恢复 4 个事件，只生成 1 个真实组。腕表与手机的睡眠和步数按来源分开。

指定的 4.23 专项测试 40 项全部通过，Node 20 项和 Ruff 通过。扩展抽检共 234 项，包含前述 40 项。初次 233 过、1 失败，调整两个测试文件的顺序后 234 过。第 20 项给出最小复现。没有把重跑次数计作新测试。

进阶写入用合成许可、真实服务和工作台命令模拟明确确认，再从独立连接回读。没有自动改重，没有改写实绩的权限推断。浏览器使用 Chromium 158，主要视口 390×844。部分页面取自交付包，逐项标注。没有调用真实模型，没有使用个人数据、实体 iPhone、Safari、真人盲读或长期训练效果试验。未重跑 4,456 项全量、历史规模和全部页面。未修改仓库。

## 我会怎样呈现普通人的三场记录

> 本月记录了 3 次杠铃平板卧推。第 1 组都填了 60 kg，实记次数为 12、10、8。器械和重量计算方式等条件尚未确认，暂时无法判定同条件表现是否下降。下次记录前，先核对这三次的器械和重量口径。

以上是改写建议。只要比较条件缺失，就不能把这三场说成换过器械，也不能把它们当成已经确认的同条件下降。

## 20 项发现

P0 指我建议发版前解决的计划适用性或记录完整性问题。P1 直接影响用户决策和任务完成。P2 需要补足验证或控制后续风险。条目包含误读风险和测试问题，不能把 20 当成独立缺陷数。

### 01 · P0 · 换侧后，原先勾选的“无关”跟错了手臂

同场安排左右单臂划船。明确填写“右手划船时疼，左侧没问题”，分别勾选左侧无关、右侧受影响。编辑这两项的动作条件互换左右，再确认器械档位。刷新后限制落在左侧，改成右侧的第一项可以从 20 kg 调到 22.5 kg × 8。桥接命令确认后，独立连接读到计划已更新。

旧按钮会被拒绝，问题发生在重新签发后。状态只按场次和动作实例 ID 关联，实例没变，实际侧别变了。单项从左改右也能复现。此例做过明确的勾选，无需依赖系统理解自由文字。

**修改与验收**　把“无关”与回答时的动作、侧别和相关条件绑定。改变适用范围时保留原话，要求重核该项。原顺序、改单侧、双侧互换、仅重排和重新明确受影响分别验证。重签与最终写入都应检查当时有效的条件。

**证据**　受控许可 · 实际写入　train/side.json → two_sides_swap、two_sides_original、left_clear_then_right_recheck

**代码**　[training/state_scope.py:208](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/state_scope.py#L208) · [training/service.py:3251](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/service.py#L3251) · [ui/training_page.py:1181](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/training_page.py#L1181)

### 02 · P0 · 只完成热身，因痛中止的工作组提示就消失

先完成 60 kg × 12，下一场同器械因痛中止，记 0 次。再下一场只做 20 kg × 5 热身。新的练前回顾不再提示此前中止，恢复 1 个加重选项。确认后草稿计划从 60 kg × 8–12 变成 65 kg × 8，来源仍是中止以前的 12 次。

系统先选最新场次，再过滤非工作组。热身占了最新场，自己又被过滤，原限制随之消失。换成空草稿或跳过，限制仍在。无许可时同样漏提示，但写不进计划。

**修改与验收**　分开查最近有效表现和仍待复核的受限尝试。热身不替工作组回答，不能单凭另一器械的完成记录解除原条件限制。补齐后续可比完成、明确复核和订正的正反测试，避免永久锁死。

**证据**　受控许可 · 实际写入　train/history.json → aborted_warmup、aborted_None、aborted_skipped、aborted_warmup_no_permission

**代码**　[training/daily_history.py:355](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/daily_history.py#L355) · [training/daily_decisions.py:47](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/daily_decisions.py#L47)

### 03 · P0 · 冲突时选择保留 9 次，只改余力却变回 8 次

手机离线改为 8 次，电脑把相同组改为 9 次。冲突时选择“保留当前”后，库中为 9，离线表单仍为 8。刷新并重新缓存后两侧都显示修订 3。只把余力从 2 改成 1，再确认完成和同步，库中变成 8 次、余力 1、修订 4，没有新冲突。

冲突解决后，本地拿到了新的修订号，却沿用了旧内容。用户以为自己只改了一个字段。旧实绩会进入后续报告的风险需要在下一版继续检查。本次已证实当前记录被覆盖。

**修改与验收**　解决冲突后用权威行同时重建表单和编辑基线。只提交实际改动，重连先检查是否仍有分歧。验收必须从第二个连接读到 9 次、余力 1，并核对后续签发。

**证据**　浏览器 · 本机接收器　offline/conflict/results.json → 04 至 07

**代码**　[ui/offline_recorder.html:172](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/offline_recorder.html#L172) · [training/service.py:2446](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/service.py#L2446)

### 04 · P0 · 结束后补一句备注，整场用力程度和时长被清空

离线页先保存整场用力程度 RPE 7、45 分钟并成功同步。再打开结束反馈，只改文字，再次点“结束并保存反馈”。数据库当前记录中 RPE 和 2700 秒都变为空，结束时刻也被刷新。两次操作都有成功回执。

已经完成的训练仍使用初次结束表单，空字段被当成清空请求。现有证据指向当前记录被改写，历史修订是否能恢复未在本项验证。

**修改与验收**　拆开首次结束和补记反馈。修改时回填已有值，未触碰字段保持原值，主动清空需要明确操作。二次提交同一备注不能改变结束时间。检查新旧版本和导出。

**证据**　浏览器 · 本机接收器　offline/notes/results.json → 08_end 与 09_note_only

**代码**　[ui/offline_recorder.html:46](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/offline_recorder.html#L46) · [training/service.py:2132](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/service.py#L2132)

### 05 · P1 · 器械最高只有 55 kg，仍能确认 60 kg 的计划

上次 60 kg × 10，本次计划 55 kg × 8–12，把本场实际可用档位改为 40、45、50、55 kg。重签确认已读到新档位，“原重加次数”却能在二次核对和确认后写入 60 kg × 12。只列 100、110、120 lb 也能复现。

此策略跳过器械档位检查，直接复用历史负荷。改变档位前的旧方案会被拒绝，重新计算时仍有问题。无许可或没有档位时没有写入。

**修改与验收**　所有数值候选都按当前器械、重量口径、单位和可用值核验。原重量不可用时说明原因，保留原计划。用存在 60 kg 与不存在 60 kg 做成对测试，生成和采纳结果须一致。

**证据**　受控许可 · 实际写入　train/gear.json → missing_60kg、pounds_only、available_60kg

**代码**　[training/daily_decisions.py:120](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/daily_decisions.py#L120) · [science/strength.py:897](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/science/strength.py#L897) · [ui/training_workbench.py:324](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/training_workbench.py#L324)

### 06 · P1 · 上一场一个无效操作，挡住下一场全部记录

第一场结束后仍能点“复制为新组草稿”，接收器拒绝。接着开第二场，记录单边 30 kg × 12、余力 1 并结束。重载重试后仍有 6 个事件待同步，手机有两场，库中只有一场。省去复制这一步，两场入库、待发为零。

失败事件排在队首，后续独立场次也无法前进。第二场还在本机，不能说已经丢失。正常备份换浏览器上下文恢复的对照也通过。

**修改与验收**　已结束状态只展示合法操作。给失败事件提供定位、修改和重新提交入口。按场次及依赖关系重试，保证同一场次的事件顺序和幂等性，独立场次可以继续同步。

**证据**　浏览器 · 本机接收器　offline/copy/results.json、offline/normal/results.json → 12_retry

**代码**　[ui/offline_recorder.html:123](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/offline_recorder.html#L123) · [ui/offline_recorder.html:177](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/offline_recorder.html#L177) · [training/service.py:1680](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/service.py#L1680)

### 07 · P1 · 认真记了三次，月报却说条件变了三段

从空库总览点开始训练，11 月 18、21、25 日逐场搜索并添加杠铃卧推。每次填 60 kg、余力 2，次数依次为 12、10、8，不建模板、不填高级条件。结束后经菜单生成周报，图中上次 11/21 显示“—”，本次为 8。月报列出同名条件 1、2、3，正文判“负荷或执行条件改变”。

三个原组实际是 comparability_unknown。不能证明条件相同，也没有证据证明改变。另建七个合成库，仅确认口径，或再加器械，仍显示改变。补齐侧别、重复方式、幅度及设置等条件后，即使不设专项协议和目标部位，也能给出 12→8。真换器械和真换重时分段正确。

**修改与验收**　在默认录入页提供“沿用上次条件 / 有变化 / 暂不确定”，让用户看到还缺哪项。未确认时先列三次实记，不连同条件趋势线。周报把已有的 10 次和不可比原因放在一起。补全后只影响新的判断，不回写旧报告。

**证据**　空库实录 · 七组对照　root/free/rows.json、generated.txt、month.md、root/controls/result.json

**代码**　[ui/strength_component/workbench.js:257](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/strength_component/workbench.js#L257) · [training/session_review_reading.py:201](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/session_review_reading.py#L201) · [workflows/observation_prose.py:103](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/observation_prose.py#L103) · [ui/training_page.py:1181](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/training_page.py#L1181)

### 08 · P1 · 同一训练，动作进展看不到月报的中止和不适

11 月 20、24 日完成卧推 8、10 次，27 日中止 0 次。月报标明最近尝试受限，动作进展默认仍是 20 日对 24 日的 8→10。若 27 日改为完成 12 次、标记不适与技术受限，进展页写 10→12，月报却突出限制。第二组中止时，进展页只说原组序不一致。

进展页先按完成工作组筛场次，又对组做相同筛选。所列完成值可以核对，但某些读者会把“最近两次完成”理解成“最近两次尝试”。

**修改与验收**　让最近尝试和最近可比完成同时出现，标明日期、工作组、状态和原组入口。中止不计完成，不画成零次退步。动作进展和月报可以用不同时间范围，不能丢掉影响判断的限制。

**证据**　正式页面 · 五库对照　root/abort、root/limited、root/mixed_abort 下的 progress.txt 与 review.txt

**代码**　[ui/sequence_review.py:167](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/sequence_review.py#L167) · [ui/sequence_review.py:209](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/sequence_review.py#L209) · [training/sequence_review.py:57](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/training/sequence_review.py#L57)

### 09 · P1 · 完成 4 次才中止，签发原文的来源行一律写 0 次

保持其他条件相同，只改变中止次数为未填、0、4。三个摘要能区分，三份签发正文的来源行却全写 0 次。扩展至 9 个独立中止组，只有 1 组确实填了 0，其余 8 组在周月报内共出现 16 条错误来源行。这个构造集不能估算用户出错率。

来源文字把 0 次直接写进了模板。同一 UUID、同一修订在同一文件里既是 4 次又是 0 次。14 份重开完全一致，说明冻结会保留当初的错误。未见原始组被更改。

**修改与验收**　统一从原组的测量类型、值、单位和缺失状态生成摘要、图、弹窗、来源、导出。把每个原组逐字段核验作为签发测试。已签发的文件保留原件，若需纠正另发带关联的更正版。

**证据**　签发服务 · 原图表组件　reports/nonzero/month.md 第 11、49、61 行及 reports/verify.log

**代码**　[workflows/report_reading.py:879](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/report_reading.py#L879)

### 10 · P1 · 17 秒、23 米、力竭和“至少 2 次”被读成没填

为两种自定义动作分别记录中止前 17 秒和 23 米，周月报摘要和弹窗称数值未填，来源行又写 0 次。另一组明确选择力竭，摘要写原因未记录。余力下限 ≥2、≥1 在周报实绩表有值，月报关键表和两期弹窗却显示未记录或未填。

中止逻辑固定读取次数，原因枚举映射缺少 volitional_failure，余力区间的投影省掉了下限。计时计距正常完成、目标余力停止、精确 RIR 3 都有显示正常的对照。

**修改与验收**　保留测量类型、原单位、原因编码及余力限定词。从记录到签发建立统一表示。区间不参与精确差值，查原组仍必须显示下限。逐项核对秒、米、次数、未知、零及上下限。

**证据**　签发服务 · 原图表组件　reports/timed、reports/reasons、reports/interval 的 raw.json、month.md、month_reader.json

**代码**　[workflows/report_attempts.py:70](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/report_attempts.py#L70) · [workflows/report_attempts.py:78](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/report_attempts.py#L78) · [workflows/report_graph.py:268](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/report_graph.py#L268) · [workflows/report_reading.py:866](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/workflows/report_reading.py#L866)

### 11 · P1 · 问题分析把持平写成反证，三种动作都叫“同动作”

四场里平板 8→11，上斜 12→9，夹胸 12→12。点“复盘 → 问题分析 → 同动作的完成表现怎样变化”。上方列全月首末值，下方支持写“同动作第 1 组由 10 到 11 次”，削弱写“10 到 9 次”和“12 到 12 次”。用户还得自己猜动作、日期和正在解释的命题。

最近两次差值大于零即归入支持，其他都进削弱。同一逻辑也用在“哪些训练之后有睡眠或疲劳记录”。没有明确假设时，用支持／反证给次数变化分类会误导。

**修改与验收**　默认按动作名、组位、最近两场日期和负荷列增加、减少、持平。若提出具体解释，再展示针对该解释的支持或反例。问训练后睡眠时，优先回答有几场匹配、哪些日期和哪些缺失。

**证据**　正式页面与服务　root/questions/differ.txt、differ.json，另有 pain、abort、rebound 三组服务输出

**代码**　[analytics/body_questions.py:712](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/analytics/body_questions.py#L712) · [analytics/body_questions.py:733](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/analytics/body_questions.py#L733) · [ui/question_page.py:79](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/question_page.py#L79)

### 12 · P1 · 同一台秤，用户最后称了 82 kg，页面写最近一次 80 kg

家用秤首日 81 kg，次日早上 78、晚上 82。体重页“最近一次体重”显示 80.0 kg，并写“首末记录相差 -1.0 kg”。逐次记录从 81 到 82 实际是 +1 kg。另一台旅行秤被正常分开。

80 是次日两次测量的中位数，按日中位数计算的差值为 −1 kg。两种计算都可以核对，标签把它们说成了单次实测。两天数据的横轴还把 12/12 重复印在多个刻度上。

**修改与验收**　显示“最近实测 82 kg · 12/13 20:00 · 家用秤”和“当日中位数 80 kg · 2 次”。趋势明确按日值比较。短范围只标不同日期，日内变化需要时显示时刻。两条记录方向相反时也能复算。

**证据**　合成 ZIP · 浏览器　apple/backend.json → a.weight_raw、apple/browser.json → weight

**代码**　[ui/body_pages.py:675](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/body_pages.py#L675) · [science/state.py:310](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/science/state.py#L310)

### 13 · P1 · 今天导入前两天的记录，选那两天反而看不到

12 月 14 日导入 12、13 日数据。“本月”能看到体重和步数，自定义选择 12–13 日提示无记录，并引导再导入。相同范围的睡眠能看到腕表 7.5 小时和手机 6 小时。两个控件渠道均复现。

回看普通历史时，选区间的终点还限制了何时已经入库。14 日补入的记录被过滤。历史签发和练前回放确实需要当时可见的资料，日常查历史有不同的任务。

**修改与验收**　普通查询默认按发生日期筛选当前可见记录，提示补录时间。另提供按当时已知资料回看。只改普通查询路径，不能让后到记录进入当时的练前决策或旧签发。加入跨日、迟到、时区和空日对照。

**证据**　合成 ZIP · 浏览器与控件　apple/dates.json、apple/custom.json、apple/browser.json

**代码**　[ui/body_workspace.py:54](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/body_workspace.py#L54) · [ui/body_workspace.py:88](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/body_workspace.py#L88) · [db/temporal_schema.py:193](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/db/temporal_schema.py#L193)

### 14 · P1 · 第一次跳过周期数据，后来明确勾选也补不进来

同一份 Apple 健康 ZIP 首次不导入周期记录，再勾选该类别重导，回执显示“此前已导入”，周期事件数仍为 0。仅修改导出时间使文件身份改变，再按同一选择导入，周期事件为 1。

整包去重对当前已支持、首次主动跳过、这次明确选择的类别没有完整识别。界面看似处理过全包，用户无法判断某一类有没有进入。

**修改与验收**　记录每批已处理范围和用户实际选择。第二次明确授权时只补缺失类别，未勾选时继续跳过。显示逐类新增、重复、跳过及原因。相同选择第三次重放不得重复。

**证据**　合成 ZIP · 浏览器与服务　apple/browser.json → first、opt-in，apple/backend.json → reexport

**代码**　[importers/apple_xml.py:378](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/importers/apple_xml.py#L378)

### 15 · P1 · 同一份修订数据，直接导入和先旧后新的结果不同

同源同同步标识的 20 时体重从 82 改为 80 kg，同日早上仍为 78。只导新包，日中位数为 79。先导旧包再追加新包，新旧两个 20 时值都有效，日中位数变成 80。

同步标识与版本被保留为元数据，未作为这一冲突的裁决依据。这证明导入历史会改变读数。合成记录不足以证明真实设备一定按这种方式修订，也不应据此直接删掉旧值。

**修改与验收**　先识别同一来源、标识、版本、时间的疑似修订。可可靠判定时保留修订链，当前统计只取适用版本。有歧义时显示冲突和选择依据，旧签发保持原状。正序、逆序、重复包都要测。

**证据**　合成 ZIP · 服务对照　apple/backend.json → correction 与 correction_alone

**代码**　[importers/apple_xml.py:123](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/importers/apple_xml.py#L123)

### 16 · P1 · 轮到重点组时提示变少，结束后又突出旧成绩

交付包 B 的录入页在第二组显示上次 60 kg × 9 次、余力 2。完成第一组、焦点来到第二组后，这一行在留档状态消失。当前组和手记休息框还在。独立空库第三次实录保存 8 次后，结束画面先展示“复制到今天”和旧的 12、10 次，刚保存的 8 次在下方。

会话前的回顾需要锁定，但训练结束后的首要任务是确认刚刚保存了什么。B 的结束标签旁显示 17:00 开始时刻，实际结束事件为 17:25。原包用直接地址切换多个页面。我另从菜单实际生成了周报，入口可达。

**修改与验收**　在当前组旁固定显示上次值、今天计划和唯一观察点，加载时保留正确的占位。结束页先给本场每组实绩、未完成项和修改入口，分列开始与结束，旧回顾收起。突出“看本场变化／更新本周复盘”，另保留复制。测试需在录完上一组后再查值。

**证据**　独立实录 + 原包走查　root/free/25_end.txt、generated.txt，原包 after/journey/B 的 record.png、second.png、finished.png、receipt.json

**代码**　[ui/strength_component/workbench.js:965](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/strength_component/workbench.js#L965) · [ui/strength_component/workbench.js:987](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/strength_component/workbench.js#L987)

### 17 · P1 · 浅色外观下，日期和折叠标题几乎读不出来

390×844 浏览器中，体重、活动、睡眠自定义日期输入框的文字填充色为 #102439，背景 #142535，按两种实色计算约 1.01∶1。原包浅色“报告设置”也出现深底深字。相同功能的深色图更易读。

现有主题给整页换了颜色，部分原生控件仍沿用暗色底。元素在首屏内、无横向溢出，都无法保证用户读得清所选日期。仅确认这些状态，没有推断每页都受影响。

**修改与验收**　保留导航、浮层和选择器上的玻璃效果，数字表、日期框和主输入区用稳定实底。逐一验证默认、展开、悬停、聚焦、禁用及两种主题。用实际填充色和合成背景复查，另查日期框的占位、选中文本和按钮。

**证据**　浏览器读数 + 原包走查　apple/dates.json → 三个 colors，原包 after/journey/B/next/entry.png、after/rest/next/entry.png

**代码**　[ui/assets/glass.css:3](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/assets/glass.css#L3) · [ui/assets/glass.css:55](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/assets/glass.css#L55) · [.streamlit/config.toml:2](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/.streamlit/config.toml#L2)

### 18 · P1 · 标题说回升，紧挨着的身体卡却在解释“近期回落”

原包坐姿划船 15 场，11 月 21 日至 29 日为 7→9→10→11→12。标题写回升，身体卡写“4 次回落中没有可比的睡眠对照。无法据此解释近期回落。”首屏能读到的柱子是月初 8、10、6、9、9、8，支撑标题的最近几场排在下方。

身体模板取了整月下降事件，用固定的“近期”描述。另一例 11/24 中止在图下说明，图上只见 8→9→10 和 11/27 条件受限的标记。完整报告中有中止，阅读时却容易把断点归错日期。

**修改与验收**　标题、身体卡和主图共用同一时间段。展示“末段连续回升。月内早些时候的 4 次下降缺少睡眠对照”。长序列默认露出起点、关键转折和末段，断点标在中止当天，点开看组和原因。

**证据**　交付包走查 + 源码　原包 after/uneven_trend/live/month.png、month.txt、month.md，after/zero_mid/live/month.txt

**代码**　[analytics/report_observations.py:170](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/analytics/report_observations.py#L170) · [analytics/report_observations.py:202](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/analytics/report_observations.py#L202) · [ui/report_graph.js:166](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/report_graph.js#L166)

### 19 · P2 · 同一运动没有增加，统计和事件子记录却重复累积

同一腕表运动随三个不同 ZIP 导入，运动主表保留 1 条，运动统计和运动事件行数各为 1→2→3。用户层仍能看到独立运动。没有验证到页面把运动时长或热量重复加总。

主记录和附属记录对重复导入的处理不一致。后续统计若直接计数，会把相同来源事件当作多条。该项归入数据一致性风险。

**修改与验收**　明确区分导入批次审计和用于显示的有效子记录。重复同步同一运动后，独立事件数及统计值不变。补测原有运动追加新事件，确保真正的新数据不会被忽略。

**证据**　合成 ZIP · 服务对照　apple/backend.json → a、reexport、correction 的 counts

**代码**　[importers/apple_xml.py:438](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/importers/apple_xml.py#L438)

### 20 · P2 · 同一批 234 项检查，换两个文件的执行顺序就改变结果

首次 233 通过，1 失败。切到上海时区按原顺序仍失败。只调换两个测试文件后 234 通过。缩小到两个测试，A→B 为 1 过 1 败，B→A 两项通过。单跑 B 在三个时区均通过。

A 临时替换 workspace_summary，首次加载总览模块时直接导入了带固定截止时间的函数。B 仍引用 2027-01-18 的测试窗口，库中实际工作组在 2026-12-14。这个残留来自同进程测试，不能据此说真实总览会跳到未来，也不否定原分片结果。

**修改与验收**　在使用方隔离替换，恢复原绑定，或让调用时读取模块属性。两种顺序、单独、混跑都要验。报告中分开列出首次失败、对照重排与原交付全量数字。

**证据**　实跑测试 · 最小复现　tests/order-ab.log、order-ba.log、regression.log、shanghai-suite.log、reordered.log

**代码**　[ui/overview.py:10](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/src/healthzip/ui/overview.py#L10) · [tests/integration/test_workspace_summary_ui.py:88](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/tests/integration/test_workspace_summary_ui.py#L88) · [tests/integration/test_workspace_switching.py:166](https://github.com/DonJonMao/apple/blob/401b4e6109a95e2b7bac29284c808e2bfd8a7618/tests/integration/test_workspace_switching.py#L166)

## 修复顺序

**先保住用户已经确认的事实**　优先处理 01–04。每次编辑后，用最新条件复算可采纳范围。每次同步后，第二个连接和前端表单必须指向同一份内容。05、06 与其一并修复，避免不可执行的计划和跨场阻塞。

**让默认训练路径也能积累价值**　随后处理 07、08、16。先给自由训练用户看见实记变化，把待确认条件放回记录动作旁。练中关注当前组，练后先核对这次完成情况，周报看上次和同期，月报看转折、范围和下一步。

**统一不同页面和导出里同一件事的说法**　09–15、17–19 用同一份记录核验日期、单位、限定词、原因和来源。为每项指标分别保留原测量、日统计、可见时间。冻结报告不改写。深浅色可读性跟功能同验。

**把“下一次操作”放进验收**　20 与所有修复同步做。给用户一项需要完成的任务，验到下一场、一次刷新、一次冲突或下一份报告。独立复读数据库并核对页面内容、签发、原组与导出，单看按钮出现和下载哈希无法证明值正确。
