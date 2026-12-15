# 自由训练独立留出

在 final2 上新建 9 个隔离合成库，通过 TrainingService 正式写入、独立连接读历史、issue 生成月报、analyze_questions 读取 W1。合计 11 份原始月报，按签发分别保存。这里是服务实测，浏览器见上层 E 与同名哑铃流程。

[留出预期](expected.md) · [原始脚本](replay.py) · [执行日志](run.log) · [逐组结果](results/outcomes.json)。每个同名 JSON 含输入、独立读回、原组与时间、条件、问题分析、签发 ID 和结构化原文依据。

| 输入与签发原件 | 已核对结果 |
|---|---|
| [正常](results/known.md)、[倒序录入](results/reversed.md)、[额外平板支撑](results/unrelated.md) | 相同卧推日期、资格与 12→10→8。倒序输入不把 18 日当成最新。26 日 41 秒支撑单列 |
| [只增加主睡眠](results/sleep_only.md) | 同三组卧推数值不变。与正常对照比较，睡眠覆盖由 0 组到 3 组。460、450、410 分钟为合成主睡眠，通过真实导入入口后由测试夹具固定这批新修订的历史可见时间 |
| [60→65→60 kg](results/weight_back.md) | 第一、三场同轨，中间分开。问题页写“重量有变化，暂不比较”，月报不跨条件判升降 |
| [辅助引体](results/assisted.md) · [自重引体](results/bodyweight.md) · [只填次数](results/reps_only.md) | W1 保留“助力15 kg”“徒手／无外加负荷”“负荷未记录”。仅次数组的重量、余力皆为空，无组取得同条件资格 |
| [仅改动作名](results/renamed.md) | 原组快照前二旧名、第三新名。动作定义仍为版本 1，三组同轨，按新名显示，从 12 次回落到 8 次 |
| [替换末次](results/replacement.md)与[撤销](results/undo.md) | 25 日第 1 组订正 8→13，W1 由最近 −2 改为 +3，月报写“末次从 10 次回升至 13 次”。撤销后修订从 3 变 4，原时刻、身份和 8 次恢复，旧两份签发重读与原字节相同 |

[首次断言](first.log)误读了“后续是否仍待观察”字段。原始[首轮结果](first-outcomes.json)中，旧实绩和更正后均待观察，但历史方向已经不同。修正测试后直接核对月报当期文字、问题末两次差值、逐组读数与轨迹身份。对照均已通过。此处没有修改产品。运行时从仓库根执行以下命令，将输出写到新目录。

```bash
PYTHONPATH=src:.:tests/training python artifacts/decision_424/free/holdout/replay.py /tmp/hz424-holdout
```
