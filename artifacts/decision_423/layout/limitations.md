# 报告数据与判断交叉审阅

按[候选源码指纹](source.json)复核 4.23 候选 06 的合成签发。审阅者参与报告图形前端开发，未实现报告后端判断。以下是对后端的交叉核对和对前端的自审。已知任务书及案例，没有招募真人。练前录入界面另有[独立试读](training-review.md)。

## 最近一次到底发生了什么

从 `zero_latest`、`zero_mid`、`unusable_end`、`gap_most`、`timing_inversion` 和 `rir_drop` 的 `live/raw.json` 分别读取 4、4、4、7、4、4 条工作组。逐条按组 UUID 查冻结月图的标记，27 条修订与实际次数都相符。上述 6 例各有周、月两份浏览器回执，12 份均记载下载与原件相同，账本未变，错误列表为空。这是原批次的复核，样本数不另计。

- [最后一次中止](../after/zero_latest/live/month.txt)的第 1 组在 11/24 做了 10 次，相比 11/21 多 1 次。11/27 实填 0 次并标记中止。月报保留 3 场 3 组，行动先核对原因，未推断疼痛。[弹层原组](../after/zero_latest/live/month-attempt0.json)对应 [11/27 与 11/24 的原始记录](../after/zero_latest/live/raw.json)，两者修订均为 2。读者看见标题中的“提高”时，仍应把它限定在中止之前的完成记录。
- [中途发生中止](../after/zero_mid/live/month.txt)时，11/27 的 10 次是有效完成。11/24 中止可查，不能跨过这次中止说 9→10 连续提高。当天图下的“条件或记录受限”容易让人以为 11/27 本身有不适。结合分段提示与历史中止记录才能确认受限的是跨段比较。
- [最后一次有不适且动作质量受限](../after/unusable_end/live/month.txt)时，11/25 实做 5 次，属于已记录的完成组。最近可用于比较的完成是 11/21 的 11 次。“最近完成”和“最近有效完成”在同屏有两个日期，需要一起阅读。新的可比记录出现前不能依据 11 次进阶。
- [不同动作](../after/holdout/isolated/report.md)可以分别处理。平板中止时，原有顺序可比的上斜仍能确认 8→10。若此前完成的工作组数也改变，[上斜 10 次](../after/holdout/mixed/report.md)只能单列。

## 哪些身体记录支持解释

- [七个训练日](../after/gap_most/live/raw.json)读得 8、10、9、8、7、6、5 次。六个相邻区间中五个下降。睡眠只有 450、405、405 分钟，故五个回落区间里仅 11/5 至 11/8 可核对，最近四个无对照。11/5 睡眠变短反而多做两次，应保留为反例。[点击末日](../after/gap_most/live/month-last.txt)仍可看到全月范围。
- [完整四场](../after/holdout/full/report.md)和[去掉 11/19 的睡眠](../after/holdout/removed/report.md)均为上斜 12→10→7→5 次。三次下降的睡眠对照从三次变成一次。去掉一个内部端点影响两个相邻区间。这两组是独立合成签发。另有[同库删除回执](../after/removed-night/receipt.json)，删除 11/19 的一条睡眠后，[重新签发](../after/removed-night/reissued.md)只剩 11/4 至 11/13 可比，训练轨迹未变，[原签发](../after/removed-night/original.md)未变。
- [静息心率](../after/probes/rhr_M08/selected-popup.txt)里，11/21 至 11/25 的两项卧推各 10→8，夹胸 12→12。三项动作共用一对心率记录。[冻结数据](../after/probes/rhr_M08/summary.json)中 11/16、21、25 的静息心率分别来自 `health_sample:44`、`health_sample:49`、`health_sample:53`，原单位为 count/min，摘要以 bpm 表示 60→68→70。末次原时刻为 11/24 23:30 UTC，上海时间 11/25 07:30，07:35 已可见，早于当日 18:03 工作组。原始时刻保留 UTC 后缀，跨日时读者需自行换算。
- [同向](../after/probes/signals_aligned/day.txt)的两端主睡眠 405→375 分钟，静息心率 68→70。[相反线索](../after/probes/signals_opposed/day.txt)的睡眠变化相同，静息心率 60→60，单列为反例。两者的 SDNN 都为 46→45 ms，不能当作 RMSSD，也不能推出恢复程度。[只有末次](../after/probes/only_last/day.txt)显示 11/28 的 450 分钟和上次缺记录，整月两次回落均无睡眠对照。
- 原补测驱动只签发了以下五项，已在[额外浏览器批次](index.html#bodies)分别重签、实点、下载。[缺失](../after/probes/signals_missing/summary.json)和[晚到](../after/probes/signals_late/summary.json)在末两次工作组中没有可用心率，缺口说明不同。[换源](../after/probes/signals_changed/summary.json)和[协议未确认](../after/probes/signals_no_protocol/summary.json)保留单点值且不拼接心率趋势。[M09](../after/probes/rhr_M09/report.md)在回落前心率持平，70 bpm 发生在表现上升时。这五例分开核对签发身份，不与原批次混算。八份有浏览器下载的补测分别为 M08、同向、冲突、仅末次、单夜、常规、休息变化和密集月报，逐一比较下载文件与签发原文，均逐字节相同。

## 比较对象会怎样改变下一步

- [最近一次和同期方向相反](../after/timing_inversion/live/week-aligned.txt)时，先看标题比较对象。最近一场为 9−6＝3 次，同期则为 (6+9)/2−(13+12)/2＝−5 次。切换后标题按同期，行动仍说明要看最近的回升能否保持。
- [W02](after/W02/raw.json)上次为 10 次，本次 8 次。若在[周三](../visual/A-wed/wed/aligned.txt)截止，上周同期只有 12 次，差 −4。到[周日](../visual/A/week/aligned.txt)纳入 12 与 10，中位数 11，差 −3。本周只有一场，不能判断周内趋势。[W06](after/W06/screen.txt)全周两场，胸和背各一场。[背部](after/W06/area-1.png)下拉的参照为 11/20 的 9 次，11/26 做 10 次。
- [上斜休息变化](../after/probes/rest/day.txt)是手记 185→60 秒、自报余力 2→0，不能套用给平板。[当日原组](../after/probes/rest/popup.txt)中上斜的推算间隔为 200 秒，夹胸手记为 185 秒。另一个[跟进案例](../after/rest/next/report.md)约定 180 秒，平板最近两次实际休息都未填，上斜本次手记 185 秒且余力改变，需保留原判断。三个数值来自不同字段及案例。[高位下拉](../after/rir_drop/live/month.txt)虽从 8 增到 11 次，自报余力从 3 降到 0。下次核对相近努力程度下能否保持，不从中推断肌肉变化。

## 兼容与尚未排除的风险

- 对 4.17 至 4.22 各自的 W02、ordinary、M01，逐份比较旧版本与 4.23 重开的 `signature.json`、`report.md`、`history-390.md`、`history-1440.md`。18 份签名均保持原值，每份对应的原文与两种宽度下载字节一致。另查 [4.22 跟进](../compat/follow/new/next/receipt.json)，签名、原文和下载亦一致。19 份重开回执中，前后账本相同。这些结果只支持新版重开所测旧签发，不证明旧程序可读取升级后的库。
- `report_attempts.py` 的中止值取 `reps`。分组使用动作、组位、侧别、设备及负荷口径，未把完整协议和负荷值纳入该分组。计时或距离中止、同一时刻多份可用完成与中止并存、同器械变负荷后中止的归属，本次未独立验证。最后一种情形尤其应避免把“最近有效完成”理解成同一负荷可以继续进阶。
- 本次新增[心率完整且睡眠仅覆盖一半](bodies/partial_sleep/first.txt)的联合样本，保留 11/16→11/21 主睡眠 450→405 分钟。[末次点击](bodies/partial_sleep/day.txt)能看到心率 68→70 和 11/25 睡眠缺失，[签发正文](bodies/partial_sleep/report.md)与首卡均说明 1/2。换源、缺协议时，单点心率仍可让图卡标题列出心率，是否可以配对应以逐项理由为准。多个动作各缺不同夜晚且有多种设备的组合未穷尽。
- [同日导入两类心率变异性](bodies/hrv_pair/samples.json)时，RMSSD 是另一来源的 31、33 ms，修订分别为 31、32。原始输入和 SDNN 的 46、45 ms 分开保存。[日期弹层](bodies/hrv_pair/selected-popup.txt)里只有 SDNN，未混入 RMSSD 的数值。当前月报训练日的生理证据选择范围见 `workflows/multi_period.py`，仅含静息心率及 SDNN。不能据此宣称 RMSSD 能在该处展开。
- 评审读取了交付目录内的冻结件和回执。未单独对每个弹层重新访问数据库，也未开展真人理解率测试。手机宽度模拟不覆盖 iOS 软键盘、VoiceOver 或真实设备的安全区。
