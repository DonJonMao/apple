# 周报专项复核

以 `d1210885` 的独立源码副本与本次工作区分别运行。同一组 60 个断言在 [4.18](red-final-tests.txt) 有 19 项失败、41 项通过，在 [4.19](green.txt) 全部通过。[专项 Ruff](ruff.txt) 通过。失败数包含旧版尚无新引用字段的断言，不能当作 19 个不同的用户问题。本目录的六份 Markdown 均为本地正式签发原文，重开校验通过。数据库、训练、身体样本和业务时钟均为隔离合成输入。真实模型请求 0 次。

|核对内容|4.18|4.19|
|---|---|---|
|11 月 30 日 17:16 签发，平板计划 60 kg|[原文](before/plan-60.md) · [回执](before/plan-60.json)|[原文](after/plan-60.md) · [回执](after/plan-60.json)|
|用户在 17:30 将这组改成 65 kg，12 月 1 日 00:02 再签发|[原文](before/plan-65.md) · [回执](before/plan-65.json)|[原文](after/plan-65.md) · [回执](after/plan-65.json)|
|平板换重，上斜同条件回落，主睡眠与静息心率同时可用|[原文](before/body.md) · [回执](before/body.json)|[原文](after/body.md) · [回执](after/body.json)|

## 阅读复核

1. 两次签发均复盘 11 月 23 至 29 日。周内只记 1 场，上周 16 日高点起的连续下降属于跨周对照。平板和上斜各比上次少 2 次，完整周中位数各比上周同期低 3 次。将截止改为周三，最近变化仍各少 2 次，同期差改为各低 4 次。
2. 旧版两份回执中平板目标均为 60 kg，行动写“今天的计划”。新版按 [当时可见的组修订](after/plan-input.json) 读取 60 和 65 kg。第二份写明计划日期，只把平板按新条件另记，上斜仍可核对实际休息、执行及前序完成量。重开第一份仍保留先前签发内容。
3. [双指标用例](after/body-input.json) 里，平板最近两场 65→60 kg，不能跨条件判升降。上斜两次练前主睡眠均为 450 分钟，静息心率 68→70 bpm。两句的证据均指向 21 日和 25 日上斜第 1 个工作组，各取自己的身体记录与修订。相同睡眠时长不足以解释实绩，心率同时变化不能确定原因，未据此调整计划。
4. 多组平板逐组核对 10→12、7→6、7→5。文本只共享一次动作名和负荷，每组实绩保留各自两端的原组 ID。现场只填结束时刻时，前序完成量保留为待确认。旧版将未知写成已改变。
5. 此处是软件断言与代理逐份阅读，未做真人盲读、人体效度或真实模型验证。没有给生成或重放设置速度结论。

## 重放

在仓库根目录运行。使用本项目 Python 3.11 开发环境。脚本会拒绝覆盖已有输出目录。工作区可指向另一个含相同代码与测试的副本。

```bash
export PATH="$PWD/.venv/bin:$PATH"
export OPENBLAS_NUM_THREADS=1
export TMPDIR="$(mktemp -d)"
export RUN="$TMPDIR"
mkdir "$RUN/base"
git archive d1210885 src | tar -x -C "$RUN/base"
export PROOF="$PWD/artifacts/decision_419/weekly"
export PYTHONPATH="$RUN/base/src:$PWD:$PWD/tools"
python "$PROOF/replay.py" "$RUN/before"
python -m pytest -o pythonpath= -q --tb=short tests/integration/test_weekly_{419,counterexamples,reading}.py
```

上一个命令预期在旧版失败。随后对照工作区。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
python "$PROOF/replay.py" "$RUN/after"
python -m pytest -q --tb=short tests/integration/test_weekly_{419,counterexamples,reading}.py
ruff check src/healthzip/{analytics/weekly_observations,workflows/weekly_reading}.py tests/{weekly_419_fixture,integration/test_weekly_419,integration/test_weekly_counterexamples}.py "$PROOF/replay.py"
```

保留 [最初复现](red.txt)、[现场补测](red-entry.txt)、[新增反例基线](red-extended-baseline.txt)、[迭代时的两项失败](red-extended.txt)、[多组重复描述](red-worksets.txt)、[同期措辞重试](first-run.txt) 和 [修改计划回执重试](plan-retry.txt)。最后一项误将服务返回的事件编号、保存状态也当成了组字段，已改为核对签发前后同一组的完整持久记录。日志里的工作区前缀用 `$REPO` 代替。复现时新生成的标识和执行耗时可能不同。
