# 从“今天练什么”到“这条记录对不对”

**内部体验审阅 · HealthZIP 4.24**

进健身房时，我想马上记一组。换手训练前，我想知道刚才填的肩痛还算不算。离开时，我只想确认刚才练了几次，手机断网有没有把结果弄丢。周末补导之后，我还想知道，为什么秤上是 82，页面上却能同时出现 80 和 80.5。

这次我按这些问题试读。先看 390 像素宽的画面，写下能答什么、会点哪里，再看滚动后的页面、报告原文和第二个连接读回的记录。下文的“我”是内部审阅视角。F、G 走了实际浏览器操作，其他流程交叉审阅同轮浏览器证据和读回结果。截图来自隔离的合成用户，没有招募真人。完整页面文字和离线长截图可能包含首屏以外的内容。

## E　第一次开练，能把重量和次数先记下来吗

[空库总览](free/E/00_overview.png)上方就有“开始训练”，下面写着“直接添加动作并记录，无需先创建计划。”我搜“杠铃卧推”，选杠铃平板卧推，选 kg，填 60。点开[重量说明](free/E/1_optional-panel.png)，能读到“从本次起记录”和“只填确定的条件，之前的实绩不变。”我还不清楚 60 是总重还是单边配重，可以点“返回填写实绩”，继续填 12 次、余力 2，完成并结束。后两次分别记 10 和 8 次。

**上次的数还在，今天的输入框留空。** 修前第二次开练，往下翻会看到[“有历史，条件不同”](before/root/free/21_begin.txt)，[月报](before/root/free/month.png)甚至把同一个动作分成“条件 1”“条件 2”“条件 3”。我没说换了三套器械。修后[第二场输入旁](free/E/2_before-panel.png)能核对上次“第 1 组 · 60 kg × 12 次 · RIR 2”，旁边有“补充条件”和“暂不确定”。[第三场结束](free/E/3_finished.png)先显示“60 kg × 8 次 · RIR 2”，接着是“器械或动作条件尚未确认，暂不比较”。

接下来我会看四个地方。

1. [动作进展](free/E/3_progress.txt)把最近一次定位到 11 月 25 日 18:04，可以点“查看第 1 组原组与修订 · 8 次”。[问题分析](free/E/3_questions.txt)能查 21 日 10 次和 25 日 8 次，旁边列出器械、重量口径、侧别等缺项。
2. [周报](free/E/original-week.txt)写明本周只有一场。[月报首屏](free/E/original-month.png)写“杠铃平板卧推 · 仅看实记，条件待确认”，三个日期下分别是 12、10、8 次。看见次数一路减少时，还不能说同一器械上的表现一路下降。
3. 我发现第三场记错了。从原组的更多菜单点“更正本组”，将 8 订正成 7。[更正后页面](free/E/3_corrected.txt)和[独立读回](free/E/ledger.json)仍对应 11 月 25 日 18:04 的同一组，修订从 2 到 3。[旧月报](free/E/original-month.md)和[重新下载](free/E/original-month-reopened.md)仍为 8 次，[新月报](free/E/new-month.md)才是 7 次。周报也按原签发保留，见[下载核对](free/E/reports.json)。
4. 第四场选外部总重，填杠铃 A、双侧、次数含义、幅度和设置，下滑点[“确认本次条件”](free/E/4_confirmation.png)，刚填的 60、10、2 都在。第五场点[“沿用上次条件”](free/E/5_before-panel.png)，[次数仍空白](free/E/5_reuse_blank-panel.png)，我填 11。第六场点“有变化”，[改为杠铃 B](free/E/6_confirmation.png)，填 12。能直接对照的是杠铃 A 上的 10→11。[六组读回](free/E/actual.json)中前三场仍未确认，第六场另记。

**试读发现并复查。** 第一次看[中间版本月报](checks/interim/E/new-month.png)，三条未确认条件重复出现在标题里，还写“全月 5 场 6 组”。我数了六天，担心漏算了一场。查[旧原文](checks/interim/E/new-month.md)发现末组 18:04 已完成，整场在 18:08 结束，恰好碰到报告不包含的截止时刻。[重跑后的月报](free/E/new-month.png)把未确认的三场合为一句，显示“全月 6 场 6 组”。[原文的频率表](free/E/new-month.md)另写“窗口内结束 5 场 / 6 组（按组结束时间，有完成工作组的训练 6 场）”。现在能说明两个数为何不同。前三场也从[2 场 3 组](checks/interim/E/original-month.txt)改为[3 场 3 组](free/E/original-month.txt)。

**仍容易误读。** 标题里“器械 1”和“器械 2”需要回到工作台才能核准哪台是杠铃 A。完整表单也要下滑才能确认。首轮试读时，[第五场](free/interim/5_before.txt)还要从早期未知条件里挑来源，这次已能直接沿用唯一确认过的条件。

## F　我刚做完第一组，现在该留意什么

这个人有七个日历周的训练史。两项推举先回落，后来首组从 9 到 10 再到 11 次，第二组却从 11 到 10 再到 9 次。夹胸一直是 12 次。12 月 7 日到 13 日没有训练记录。前一份[周报](train/after/F/390/timed/prior/report.md)可以回查，空白周没有补成零次。

**开练。** 12 月 14 日 17:00，我从总览选已有计划。[首屏](train/after/F/390/timed/open.png)写“先记杠铃平板卧推”，能分清计划 60 kg × 8–12 次和上次 11 次、自报余力 2。点“记录杠铃平板卧推第 1 组”。屏幕下沿刚露出“稍后关注”，要下滑才读得全上斜推举的提醒。我没有为了看第二组跳过第一组。

**等到第二组。** 填 60 kg、12 次、余力 2，点“完成本组”。[旧画面](train/before/F/390/timed/e1-p1-receipt.png)虽然已经露出第二组，旁边只看得到本组计划 60 kg × 8–12 次，看不到上次做了多少。修后[保存成功时的画面](train/after/F/390/timed/e1-p1-receipt.png)里，焦点就在第二组重量框。上方写“上次 · 2026/12/2 · 60 kg × 9 次 · RIR 2”和“重点核对 · 11→10→9 次 · 记录实际休息，看能否回升。”我记下本次 10 次、余力 2、[实休 185 秒](train/after/F/390/timed/e1-p2-draft.png)。约定的 180 秒没有自动填进实休。再经详情补录两组实际开始时刻 17:04 和 17:09。

**结束和复查。** 上斜首组点跳过，第二组留空。夹胸在第 4 档因动作技术限制中止，明确填了 0 次。结束时，[第一屏](train/after/F/390/timed/ended.png)读到“已完成 2 组 · 中止 1 组 · 跳过 1 组 · 未完成 1 组”和三个时间。17:00 开练，17:14 末组实记，17:25 结束。下滑到[后几组](train/after/F/390/timed/ended-rows.png)才分清“已跳过 · 未做”“仍待记录 · 未填实绩”“中止、动作受限”。只有最后一项写了 0 次。[从月历重开](train/after/F/390/timed/reopened.png)，点“核对/更正本次”，到[平板第一组详情](train/after/F/390/timed/actual.png)确认 12 次。此次只查看，原组没有改动。

**下一份报告会改什么。** 点“看本周变化”进入[这一周的预览](train/after/F/390/timed/week-preview.png)，[回执](train/after/F/390/timed/receipt.json)中的预览前后账本相同。再点“生成当前周期复盘”，从报告设置切到本月并生成月报。[周报首屏](train/after/F/390/timed/week-result.png)两组都多 1 次，另列夹胸中止。我原本可能就此认为后组问题也已解决，但[逐组说明](train/after/F/390/timed/week-result.txt)写的是“上次实际休息未填，本次手记 185 秒，休息待确认，不更新原判断”。[周报原文](train/after/F/390/timed/week/report.md)和[月报原文](train/after/F/390/timed/month/report.md)能核准首组 11→12、第二组 9→10。下一次要继续记录第二组实际休息，上斜仍没有新完成。本场缺练前身体配对，也不能借前几周的睡眠解释。

另跑了两个容易看错的情况。[直接快速填完](train/after/F/390/series/week-result.txt)而没补开始时刻，报告说“此前已练的组数待核对”。[修前三项都练完](train/before/F/390/compact/ended.txt)却先看到“已完成 · 2026/12/14 17:00。实际记录保留原发生时间。”和“复制到今天”，很容易把开练当结束。[修后三行实绩](train/after/F/390/compact/ended.png)能在同一屏看完，平板 10→8 少 2 次，上斜 8→9 多 1 次，夹胸 12→12 持平，下次先看平板。[只录平板](train/after/F/390/partial/ended.png)时另两项仍待记录。

## G　今天换手了，昨天的确认还能用吗

我能找到建议按钮时，最怕点完才知道它按哪一侧、哪套装备算。这里用了几套能分别复现问题的计划，每套从总览进入工作台，单独核对允许写入和拒绝写入两种结果。

| 我接下来会做什么 | 旧画面容易让我相信什么 | 新画面和实际写入 |
|---|---|---|
| 左手划船换右手 | [选项页](train/before/G/390/side/changed-option.png)仍说“本场已确认所报不适与此动作无关”，还能点“确认写入本组计划”，写入 22.5 kg × 8 | [另一窗口的旧按钮](train/after/G/390/side/stale-receipt.txt)被拒。刷新后[原话还在](train/after/G/390/side/changed-option.png)，写“核对前暂停进阶”，可以点“核对受影响的动作”或直接手记。[再确认](train/after/G/390/side/recheck-form.png)没有预选旧豁免。主动确认无关后才[改成 22.5 kg × 8](train/after/G/390/side/receipt.json) |
| 器械最高只有 55 kg | [旧版](train/before/G/390/gear/accepted-receipt.txt)允许 55 kg × 8–12 的计划改成 60 kg × 12 | [新版](train/after/G/390/gear/changed-option.png)写“本场器械没有 60 kg 这一档。只保留试算，不改计划。”恢复 60 后先核对，另一连接再改为只有 55 和 65。[确认时再次拒绝](train/after/G/390/gear/after-other-receipt.txt)。最后恢复 60 并重新核对才成功 |
| 上次因痛停下，后来只热身 | [旧版](train/before/G/390/warm/accepted-receipt.txt)能采纳 65 kg × 8 | [新版](train/after/G/390/warm/changed-option.png)同时列 12 月 13 日 18:01 中止和 11 日 18:01 完成 60 kg × 12。[展开原组](train/after/G/390/warm/originals.txt)可见当时记了 0 次。15 日热身没有解除限制。没有合成许可时也[能手记实际值](train/after/G/390/none/manual.png) |

**不能只看最后的重量。** 两边最终计划都可能显示 60 kg。需要看[按键回执和浏览器草稿](train/after/bridge/gear/receipt.json)，才知道哪一次被拒、哪一次被接受。两次操作后本机仍保留 55 kg × 8、余力 2，实际完成栏没有被填上。另一个容易错过的提醒在[问卷提交页](train/after/G/390/race/race-sent.txt)。填表期间别人换了侧，页面写“已保存不适原文和身体状态，未采用原动作确认。请重新核对受影响的动作。”这里既要保留肩痛，也要重新判断它是否影响右手。

## H　断网时改了次数，回来只想改余力

**先把记录带回来。** 在本地接收器打开离线记录页，先连一次，缓存目录，点“下载独立离线页面”。11 月 25 日 18:00 开练，填单边 30 kg、10 次、余力 2。断网刷新，再用[不含凭据的备份](offline/H/backup-no-credentials.json)在另一浏览器环境恢复 4 条待发操作。重新输入测试凭据，点“同步待发送记录”，电脑里只有一组。

**我选过 9 次，怎么手机上还是 8 次？** 手机上把这组改成 8，电脑改成 9。[旧页面](before/offline/conflict/04_conflict.png)把两端分别称为“当前”和“提交”，两个按钮是“保留当前”和“应用我的更改”。[选完保留当前](before/offline/conflict/05_keep_current.png)手机仍显示 8，电脑是 9。接着只把余力改成 1，[电脑也退回了 8 次](before/offline/conflict/results.json)。

新版顶部写“同步未完成，请查看下方同步状态。其他独立训练可继续同步。”点“查看需要处理的同步记录”，在[页尾的冲突卡](offline/H/04_conflict.png)才看见“保留电脑端 9 次”和“采用本机 8 次”。我选电脑端，测试故意让成功回执在路上丢掉。此时[“写入结果未知”](offline/H/05_lost_reply.png)下面写着“电脑可能已保存。重连后按原内容和原编号重试，不会重复添加。”实际操作只需刷新、重连，点同步。原决定已经在电脑生效，不用再填一组。随后[只改余力](offline/H/07_rir_only.png)，两端都保留 9 次、余力 1，原组结束于 18:04。另选[采用本机](offline/phone/steps.json)则保留 8 次，快速双击也只发一次决定。

**练完补一句话。** 18:45 结束，整场用力程度填 7，时长 45 分钟。旧版[只改备注](before/offline/notes/results.json)后，两个数字都空了，结束时间也跟着变。新版断网写“按计划完成，备注已更新”，[重载后](offline/H/09_draft_after_reload.png)点“保存补记反馈”。提示“只更新改动项，开始和结束时间不变。清空已填数字会先请你确认。”[提交结果](offline/H/10_note_only.png)仍是 7、45 分钟、18:45。余力 1 属于这一组，用力程度 7 属于整场。

**明天还能继续吗？** 测试专门放回一条[旧版遗留的无效添加组](offline/legacy.json)。这一步由驱动注入。修前[下一场](before/offline/copy/11_next_session.png)也被卡住。修后旧项标明[“接收器已拒绝”](offline/H/12_legacy_rejected.png)，仍可点“复制到新训练”。11 月 26 日另填单边 30 kg × 12、余力 1，结束、刷新、重启接收器，再同步。[此时两场都已写入](offline/H/14_receiver_restart.png)，只剩前一天 1 个拒绝项。点“撤销被拒绝的添加组”，[待发清零](offline/H/15_cancel_only_failed.png)，两场实绩都在。

**仍然费心的地方。** 顶部的“同步未完成”容易让人以为今天也没存上。需要到页尾核对具体日期，或点顶部跳转。重试说明里的“原编号”以及下方的英文事件名也容易让人去找输入框。[23 步本机及数据库读回](offline/H/steps.json)和[22 条请求与响应](offline/H/http.json)能对上每次同步。H 的[周报](offline/H/new-week.md)和[月报](offline/H/new-month.md)通过服务入口签发，能核对 9 次与 12 次。备注和时长还要回到场次核对。

## I　周一补导周末的 Apple 健康记录，为什么我能看到三个体重

从空库总览点“导入与同步”，在 12 月 14 日上传 12、13 日的合成压缩包，点[“流式导入”](after/apple/I/02-import.png)。回到[总览的本月](after/apple/I/03-month.png)可以看到“本月已记录 1 次运动，共 60 分钟”。点“查看体重”，先看选中的来源是家用秤。

**我会先相信秤上最后一次读数。** [修前体重页](before/apple/I/05-weight-card.png)同屏有“最近一次体重 80.0 kg”和“本期首末差 -1.0 kg”。如果我刚称过 82 kg，很难知道该信哪一个。[修后同一位置](after/apple/I/05-weight-card.png)能直接读出三种数值。

| 屏幕文字 | 能回答的问题 |
|---|---|
| 家用秤最近实测 82 kg · 12/13 20:00 | 最近一次实际称了多少 |
| 12/13 日中位数 80 kg · 2 次 | 同一台秤早晚两次 78、82，当天统计取多少 |
| 家用秤 · 本月截至当前 · 日值平均，80.5 kg · 2 天 | 两天采用的日值 81 和 80，平均多少 |

逐次实测首末差是 +1 kg，按日中位数是 −1 kg。方向不一样，分母和取值方法也不一样。旅行秤的 74 kg 应切换来源单看。默认从总览卡进来只看到家用秤，容易以为另一台秤漏了。

**周末发生和周一才知道，要分两次查。** 选“自定义”，填 12 月 12 日到 13 日并应用。旧版写[“所选范围内无称重记录，尚未找到可显示的历史称重。”](before/apple/I/06-custom-weight.txt)新版先说明[“按当前资料查看，包含后来补入的记录。”](after/apple/I/06-custom-weight.txt)展开日期设置，打开[“按当时已知资料回放”](after/apple/I/08-replay.png)，这时才读到“回放至所选范围结束时，之后补入的记录不可见。”关掉回放，切换主题或指标。[腕表](after/apple/I/09-activity.txt)两天 300、1,100 步，[手机](after/apple/I/10-phone.txt)13 日 900 步，不宜把同一天的两个设备相加。[睡眠](after/apple/I/11-sleep.txt)腕表 7.5 小时、手机 6 小时，[运动](after/apple/I/12-workout.txt)是一场跑步 60 分钟。

**再导同一个包，我只想补上新允许的类别。** 先保存并下载月报。第一次没有选周期，回到设置打开“保留周期数据导入（可选）”，原包再传。修前只说[“Apple Health · 此前已导入，未重复写入。”](before/apple/I/16-cycle.txt)这次却漏了新允许的类别。修后[回执](after/apple/I/16-cycle.txt)分项写“其他健康与运动新增 0、已存在 14。周期新增 1、已存在 0、未选择 0。”[再传](after/apple/I/17-cycle-again.txt)没有新增，[再关闭](after/apple/I/18-off.txt)不删除已导入的那一条。

**晚间读数有了新版，我需要自己核对。** 传入订正包，同一设备同一时刻有 82 和 80 两个数。点“核对体重记录”，[两条原值和版本](after/apple/I/20-options.png)一起出现，未确认前冲突点暂不进统计。选“按 80 kg 统计（记录 2）”，再点“确认体重选择”。[更新后](after/apple/I/21-revised.txt)晚间 80 kg，当日中位数 79 kg，[两天代表值](after/apple/I/25-new.md)为 80.0 kg。再传含[新运动事件的包](after/apple/I/22-added-event.txt)，[重复上传](after/apple/I/23-added-event-again.txt)没有多算一场跑步。最后从已保存的复盘重新打开，[原下载](after/apple/I/15-old.md)和[重开下载](after/apple/I/24-reopened.md)字节相同。[重新生成](after/apple/I/25-new.md)后才出现新的体重代表值。每一步的数据量和报告身份见[导入复核](after/apple/I/steps.json)。

**试读发现并复查。** 明明刚核对了跑步，为什么[中间版本](checks/interim/apple2/I/25-new.txt)又写“本月还没有已完成的训练记录。”？[这次月报](after/apple/I/25-new.png)明确写“本月没有已完成的力量工作组记录。”下面还说明“跑步等运动另列在运动记录里。缺少工作组记录，无法判断力量表现。”想查体重仍要展开“身体证据与反例”，或在下载原文查家用秤。

还有一次，页面里“下载身体与力量联合报告”上面有块[几乎看不见字的深色按钮](checks/interim/apple3/apple/I/25-new.png)。对照可滚动文字才发现它是“打开这份冻结报告的链接”。[中间版本测量](checks/interim/apple3/apple/links/controls.json)的浅色文字对比度只有 1.08∶1。复查[浅色](after/apple/links/link-light-normal.png)和[深色](after/apple/links/link-dark-normal.png)，现在能直接分清“打开链接”和“下载”。[六种状态](after/apple/links/controls.json)覆盖普通、悬停、聚焦，浅色普通为 15.75∶1。

## J　说我回升了，我能自己找回那几组吗

从[总览](after/J/rebound/390/01-start.png)进入复盘。手机点“菜单 · 总览”再点“复盘”，桌面直接点顶栏“复盘”，选择 11 月并生成。先问图上的结论，再点具体日期看当天组，随后到问题分析把范围也设为同一个月，最后下载、重开。

**划船近期在回升，还是在回落？** [修前第一屏](before/J/rebound/390/02-first.png)标题是“坐姿绳索划船回升”，下一张卡却写“4 次回落中没有可比的睡眠对照。无法据此解释近期回落。”我需要翻出中间几场才能判断它在讲哪个时段。[修后第一屏](after/J/rebound/390/02-first.png)写“坐姿绳索划船末段连续 4 次回升 7→9→10→11→12 次”，身体记录明确说“早些时候的 4 次回落中没有可比的睡眠对照。这些记录不能解释末段回升。”我知道下一次该记实际休息和努力程度，不能凭这段上升直接沿用负荷。

“从起点查看前 9 场”可以追回早期记录。点[末次柱](after/J/rebound/390/03-point.txt)，看到 11 月 27 日 11 次到 29 日 12 次。展开[原组](after/J/rebound/390/04-details.txt)才知道都是第 4 档、实际休息未填、自报余力 2。[同动作完成表现](after/J/rebound/390/07-W1.txt)列 15 场、最近 +1 次。[训练与随后状态](after/J/rebound/390/08-W2.txt)另列训练结束后 24 小时内有记录的 0 场。这说明 15 场都缺练后对照，不能说 15 场都没有疲劳。[原文](after/J/rebound/390/download.md)和[重开件](after/J/rebound/390/reopened.md)由[回执](after/J/rebound/390/receipt.json)核对同一签发。

**卧推从 8 到 9 再到 10 次，能说连续进步吗？** [修前](before/J/stopped/390/02-first.txt)最容易先看到“11/27 杠铃平板卧推 · 条件或记录受限，分开看”，容易错怪 27 日。11 月 24 日的中止其实在下方文字里。[现在的图](after/J/stopped/390/02-first.png)把断点放在 24 日，标题下写“有完成组的训练 3 场 3 组 · 另有 1 组中止”。点[中止](after/J/stopped/390/04-details.png)才知道是 60 kg、0 次、原因未记录，主睡眠未填。27 日的 10 次是真正的完成，不能跨过 24 日连成连续进步。

点[身体依据](after/J/stopped/390/06-body.txt)，21 日睡眠 445 分钟、27 日 420 分钟，页面同时提示“训练条件不可比，无法配对”。[问题页](after/J/stopped/390/07-W1.txt)能核对四场里有完成组的三场和中止一组。[随后状态](after/J/stopped/390/08-W2.txt)也标出四场都缺练后对照。[下载](after/J/stopped/390/download.md)、[重开下载](after/J/stopped/390/reopened.md)与[记录引用](after/J/stopped/390/receipt.json)可逐项对照。

**如果图打不开。** 独立大样本[文字页](after/fallback/390.png)提示“当前浏览器未能展开大型图表。”仍保留最近两条记录、判断和“可展开下方的签发原文与关键记录，或下载原件。”[下载文件](after/fallback/390.md)可继续查证。文字里的同日两组都只写日期，很难一眼区分先后。我还会回到详细时刻。浅色、深色与大字号另查同一见顶回落样例的[浅色](after/visual/A/month/light-390.png)、[深色](after/visual/A/month/dark-390.png)、[320 宽放大](after/visual/A/month/large-320.png)。这些是另外的显示对照，不能算在两条查证流程里又各走了一遍。

## A 至 D　回看四个熟悉的任务

| 我还会追问什么 | 点开后能核实什么 |
|---|---|
| A　最近推举都少做了两次，会是睡少了吗 | [月报](after/journey/A/month.md)写两项卧推 16 日到 12 次，随后 10、8 次。点[11 月 10 日主睡眠和原组](after/journey/A/month/counter.txt)，睡了 405 分钟却从 9 增到 10 次。两次回落前反而都是 450 分钟。回到全月，12 月 5 日仅录平板 60 kg × 10、余力 2。[新周报](after/journey/A/next/report.md)只更新平板 8→10，上斜继续待核。[旧签发仍可读](after/journey/A/receipt.json) |
| B　首组做了 12 次，后组的问题也解决了吗 | [第 2 组旁](train/after/B/second.png)仍有上次 9 次和休息提示。首组提高不能替第二组作答。另选 [65 kg 计划](after/journey/weight/reading.txt)写“换重的组另记”，[输入草稿](after/journey/weight/draft.png)没有变成实绩。右肩不适[影响平板](after/journey/affected/refreshed.png)时暂停进阶，[仅平板明确无关](after/journey/unrelated/receipt.json)时上斜仍需核对 |
| C　第一次导入，换手表会改掉总览里的值吗 | [重导 3 项运动](after/apple/Cdriver/C/04-repeat.txt)返回“此前已导入，未重复写入”，本周骑行、跑步共 75 分钟。身体记录增量同步后为 85→86→86 条。主手表 61.0 次/分，临时看旅行表 91.0，返回仍为 61.0。[操作读回](after/apple/Cdriver/C/results.json)可核对来源。从总览按别名找卧推，[三组](after/apple/Cdriver/C/three.png)余力分别未填、0、2。将首组 32.5 kg × 8 更正为 10 次，[原组时刻未变](after/apple/Cdriver/C/receipt.json)。这一条也用来确认原先可做的事仍可做 |
| D　改了 11 月 25 日那一组，以前的报告会跟着改吗 | [同一组修订记录](after/visual/A/revision.json)中，上斜由修订 2 的 8 次改成修订 3 的 7 次。旧周月和练前保留 8，[新月报](after/visual/A/corrected/report.md)写“上次 8 次的记录已订正为 7 次。还没有新记录，仍待观察。”[受控解释](after/controlled/receipt.json)另外检验显示时机。[已保存首组](after/controlled/locked/result-390.png)时先显示当前任务，迟到的解释没有替换它。这里用内存模拟响应，不能据此评价真实模型 |

**另从总览走一次。** [A 的菜单](after/menu/A/menu/02-week-menu.png)和[B 的第 2 组](after/menu/B/second.png)都能沿原任务找到下一步。D 中我从计划开场，再回到[日历](after/menu/D/05-calendar.png)打开 11 月 25 日的记录。把 8 改成 7，停在[输入框](after/menu/D/07-edit.png)时数据库仍是 8。保存后[本组显示 7](after/menu/D/08-corrected.png)。新月报改为 7，[重开的老月报](after/menu/D/month/reopened.md)还是 8。若只凭月份找报告，容易把两次签发混在一起，应再看生成时间和对应修订。

## 拿不同输入再试读

按既有[先验判断](checks/expected.md)、[自由训练留出预期](free/holdout/expected.md)和[离线预期](offline/expected.md)核查。以下服务和浏览器对照有交叉，仅用于检查读法，未另加到用户流程数量中。

- **改顺序或加无关记录，卧推结论应保持。** [正常](free/holdout/results/known.md)、[倒序写入](free/holdout/results/reversed.md)和[增加一条 41 秒平板支撑](free/holdout/results/unrelated.md)均能读出 12→10→8 次。把末次[订正为 13 次](free/holdout/results/replacement.md)才变为末段回升。[撤销](free/holdout/results/undo.md)后又是 8 次，同一组保留原时刻。
- **相同名字未必是相同任务。** 跨年单臂划船，[两套同名哑铃](free/sides/01_no_preselection-panel.png)先要求选来源，按时间[选左侧](free/sides/02_left-panel.png)，不应带来右侧 11 次。[60→65→60 kg](free/holdout/results/weight_back.md)也不能跳过中间那场强行比较首尾。[离线混合项目](offline/mixed/steps.json)能分清支撑 17.5 秒、单只 12.5 kg 行走 23.75 米、辅助引体助力 12.5 kg 做 6 次。支撑的余力空白和引体的余力 0 要分开读。
- **相同的实绩，身体解释应随证据变。** [三次回落都有睡眠对照](after/holdout/full/report.md)时，能读到上斜从 12 次回落至 5 次、睡眠同时缩短，仍不能认定原因。[去掉两次睡眠配对](after/holdout/removed/report.md)后，同样的训练写成“3 次回落中只有 1 次有睡眠对照。最近 2 次缺少可比记录。”缺少记录和身体状态良好是两件事。[单独选 12 月 11 日](after/apple/refresh/empty.png)没有称重，切回[周末](after/apple/refresh/current.png)才有数据。
- **数一数场次，也能查出误读。** [另一位内部审阅者](checks/independent.md)指出，卧推月报原先写 3 场，问题页写 4 场。回看 J 的 [24 日中止](after/J/stopped/390/02-first.png)和[问题页](after/J/stopped/390/07-W1.txt)，现在两处均可辨出有完成组的 3 场，另有中止 1 组。中止原因仍然未知，不能推成疼痛或睡眠不足。

## 阅读边界

本次依据是 Chromium 浏览器实操、页面截图、合成原始数据及服务回执。离线页用浏览器断网、丢弃一次应答和重启本机接收器模拟中断。字号和屏幕尺寸按浏览器测试环境设置。[320 宽大字](train/after/scale-confirmed/320-150/e1-p1-receipt.png)能看到当前组、上次实绩和保存按钮，[缩短视区](train/after/scale-confirmed/320-150/reduced-height.png)时需滚动。这些材料不能证明实体手机键盘、Safari、读屏或实际健身房网络下的体验，也没有测量真人完成时间、偏好和误读率。报告只能解释这里可核对的记录，不能据此判断个人恢复、疼痛原因或训练效果。
