# 本期共同观察与独立标明范围的探索性关联

本轮新问题分析和周月报告默认不读取旧行动、执行反馈或待复评对象。W4 直接使用可见的训练与身体记录；未设目标、未选行动仍有内容。旧行动表、独立历史入口及冻结正文保留；需要复现旧 W4 行动观察的内部调用可显式使用 `analyze_questions(..., legacy_actions=True)`，不改变旧定义。普通页面不传这个兼容参数。

W6 观察的是**实际已记录睡眠事件的时长，和该事件结束后、同一本地日期内采样的 SDNN**。这不自动意味着前一整晚或已确认的主睡眠。保留睡眠开始/结束、SDNN 实际采样时间、原始记录引用和来源；匹配到最近一次午睡仍保留午睡身份。显式确认且完整的主睡眠与普通观察事件分组。缺设备或协议、来源不唯一、同日采样前没有睡眠结束等情况保留原值与具体原因；同日发生不等于训练前已经知道。

按 SDNN 来源、设备、协议/版本、实际测量条件、睡眠来源和预先固定的六小时时段分别配对。只记录了姿势等情境但协议未知时可保留共同观察，不能把情境补成协议后估计。睡眠来源设备/协议未知时也只描述实际配对。每组保留日期数、观察数、SDNN 样本数与未匹配原因；不同组不能汇总成独立支持票数或挑选最大系数。

`association.groups` 始终属于报告本期。正常周最多有七个唯一日配对，因此本期常常只提供原始点、共同观察及核对入口。周/月问题另在同一可见性截止和来源筛选下，使用**报告结束时向前固定八个本地日历周**，存入 `association.exploratory_history`。其独立 `scope`、各组实际配对日数和“近 8 周探索性关联”标签不能替代本期覆盖。没有扫描多个窗口挑结果，也没有用周汇总冒充日配对。

现有 `fit_daily` 未放宽：含睡眠因素至少需要十个可比日期，还须满足实际日期间隔、因素与时间可分离、残差、影响度等诊断。这是软件适用条件，并非医学最低观察日数。通过后给 ms/小时、区间、配对日期与限制；模型只调整经过时间，实际训练、压力、感染和其他生活因素没有全部控制。不能据此写个人预测准确率、疾病风险、恢复因果或训练处方。

本轮的 `question-period-context-2` 进入问题事实和缓存身份；旧 `body-questions-1.5` 方法身份不改写旧行动定义。新报告模板另有自己的冻结身份。没有添加表或迁移历史报告。

验证材料：

- [原 4937b23 的反例回执](../artifacts/product_20261130/association/baseline-4937b23.txt)：新七例中五例失败、两例通过，复现默认行动读取、缺少分离历史范围、情境协议错误放行及事件身份缺项。
- [专项回归](../artifacts/product_20261130/association/targeted-r3.txt)：108 项通过，包含三日周报与 56 日历史分别计数、十日门槛未降低、旧截止之后更正不可见、仅 W6 不读取训练/行动、默认 W4 不读写行动、不能配对时保留每个 SDNN 原值和睡眠事件，以及旧行动分析显式兼容。中间一轮变量名覆盖导致的失败保留在 `targeted-r1.txt`，已修正后重跑。
- [已知方向验证](../artifacts/product_20261130/association/synthetic-validation-r2.json)：正、负、零、时间混淆、结构化缺测、协议未知与多睡眠来源冲突七个合成场景。只证明程序能识别指定数据中的条件关联与降级，标记 `simulation_only`，不构成人体或设备效度。
- [训练分组配对诊断](../artifacts/product_20261130/association/strength-grouping-profile-r2.json)：保留原 100,001 条健康记录/10,000 组夹具及未知条件，已解码训练分组结果和全部来源引用逐字节哈希相同；`daily_identity` 从 20,000 次变为 10,000 次。五次交替配对的阶段中位数为 1.093 → 0.814 秒。该结果只涉及已解码分组阶段，不是完整报告、冷页面或 P95 成绩。共享主机、其他任务和保留的 OS 缓存均已记录；上一轮原始计时仍保留。

可复现命令：

```bash
PYTHONPATH=src:. .venv/bin/python tools/product_association_validation.py \
  --output artifacts/product_20261130/association/synthetic-validation-new.json
.venv/bin/pytest -q tests/science/test_product_period_context.py \
  tests/science/test_repair_association_training.py tests/science/test_master_science.py \
  tests/science/test_question_context.py
```

源码哈希写在各自回执中。全量回归、浏览器呈现、最终报告及三档完整性能另以最终交付回执为准，不把本页专项与全量测试数量相加。
