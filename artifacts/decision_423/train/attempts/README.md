# 02 追加验收 · 从中止追到下一周

服务链路为训练服务新开场次、建立草稿、编辑实际组并结束，11 月 29 日周报签发，12 月 2 日模板开场、签发练前回顾、如实编辑第 1 工作组并结束，12 月 6 日周报签发，最后从独立 SQLite 连接重开上述全部签发。三条分支分别使用新库。采用与 QA422 zero_latest 相同的四次合成训练和主睡眠输入，业务时钟固定在 2026 年。额外提供合成训练许可，未调用模型。此处验证正式服务入口与签发 Markdown，浏览器下载见报告主验收。

| 分支 | 12/2 练前 | 12/2 实际写入 | 12/6 周报 |
|---|---|---|---|
| stop | 点明 11/27 第 1 组中止，暂停进阶 | 0 次，中止，未填原因 | 0 个已完成工作组，保留中止尝试与原组修订。没有把中止写成次数下降 |
| recover | 同样暂停进阶，保留手记 | 11 次，合格 | 本周 1 个已完成工作组。断点后单列 11，不从 11/24 的 10 次直接比较 |
| resume | 11/28 已重新合格完成 11 次，11/27 中止记录仍保留 | 12 次，合格 | 本周 1 个已完成工作组，与 11/28 的合格记录比较为 11→12，多 1 次 |

before 是 4.22 工作树修前重放，检查 33/43。旧练前只提及 11/24 的 10 次。intermediate04 保留候选 04 出现的新问题，检查 42/43，stop/next.md 在同一份签发写了“没有新记录”和 12/2 的中止。after 为候选 06 实际重测，检查 43/43，已在摘要与下层写明“有中止尝试，没有新完成组”。三次执行是相同三条路径的重放。

- 先看 expected.md 的预期，再看各分支 inputs.json 与 receipt.json 的 records、ledger。所有原始工作组以同一 set_uuid、修订 2 重开。12/2 的目标和实绩分别保存在 new_set.json。
- summary.json、next_summary.json 是先后两份完整阅读对象，含图标记、原始引用、修订和记录。week.md、next.md 为完整签发原文，week.json.gz、next.json.gz 是签发对象，review.json.gz 是练前签发。state.json 的 candidate_permitted 是动作适用性，实际提供的数值方案还受策略、许可、计划与组位约束，不能把动作允许等同于持有进阶许可。
- receipt.json 的 old_hash、new_hash 是两个 Markdown 的 SHA-256，与同库重开的 reopened_old、reopened_new 核对。old_summary_equal、new_summary_equal 对比包含全部记录的读取结果，frozen_review_equal 对比当时的完整练前签发。checks.json 由 check.py 独立重算。
- initial/receipt.json 保留最早试跑的驱动问题。直接拿默认重开对象与完整阅读对象比较，前者只带 record_count，后者带 records，故相等检查为假。改为对两个对象都经 read_multi_period 展开完整原组后复验。最终脚本同时导出 update_session 事件。修前及中间版日志只导出了组级事件，结束场次仍走正式服务。

在 train/README.md 的隔离环境下设置对应源码树，执行以下命令，新建空输出目录即可。

~~~bash
python "$TRAIN/attempts/attempts.py" "$RUN/attempts"
python "$TRAIN/attempts/check.py" "$RUN/attempts" > "$RUN/attempts/checks.json"
~~~
