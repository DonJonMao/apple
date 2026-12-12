# 周报回放与阅读评审

## 第 2 项　连续两次持平前发生了什么

> 21 日到 25 日，杠铃平板卧推、上斜哑铃卧推、绳索夹胸（均为第 1 组），最近 2 场均为 6 次，低于上周 16 日的 12 次。
>
> 下次有安排时，杠铃平板卧推、上斜哑铃卧推、绳索夹胸，看同条件下是否回升，记录实际休息和动作执行。

[4.19 手机首屏](before/level_after_drop/history-390.png) · [4.20 手机首屏](after/level_after_drop/history-390.png) · [看原组，11 月 16 日的 12 次](after/level_after_drop/finding-2026-11-16.png) · [看依据，11 月 25 日的 6 次](after/level_after_drop/action-2026-11-25.png) · [4.20 签发原文](after/level_after_drop/report.md)

在 4.19，[三场都是 6 次](before/level_alone/history-390.png)与先前做过 12 次的用户都看到“近期持平，暂无需要调整的表现依据，常规记录即可”。这次把历史参照放回开头，末两场仍写持平的事实。“若回升，持续偏低的判断就会减弱。不必追平旧记录。”给出改判条件。[三场均为 6 次的对照](after/level_alone/history-390.png)仍建议常规记录。两组都只有一场属于本周，摘要都标出“本周 1 场，无周内走势”。

[桌面](after/level_after_drop/history-1440.png) · [320 宽](after/level_after_drop/history-320.png) · [大字号纵滚后](after/level_after_drop/history-320-150-safety.png) · [原始输入](after/level_after_drop/inputs.json) · [各入口的日期、修订与数据库指纹](after/level_after_drop/checks.json)

## 第 4 项　次数相同，余力发生变化

> 16 日到 25 日，杠铃平板卧推、上斜哑铃卧推、绳索夹胸（均为第 1 组），最近 3 场均为 8 次，自报余力 3→2→0 次。
>
> 下次有安排时，杠铃平板卧推、上斜哑铃卧推、绳索夹胸，一起记录自报余力和实际休息。

[4.19 手机首屏](before/more_effort/history-390.png) · [4.20 手机首屏](after/more_effort/history-390.png) · [看原组，11 月 16 日 RIR 3](after/more_effort/finding-2026-11-16.png) · [11 月 21 日 RIR 2](after/more_effort/finding-2026-11-21.png) · [看依据，11 月 25 日 RIR 0](after/more_effort/action-2026-11-25.png) · [4.20 签发原文](after/more_effort/report.md)

4.19 三组余力输入都得到相同的 8 次持平提示。4.20 能从摘要区分[减少](after/more_effort/history-390.png)、[增加](after/less_effort/history-390.png)和[三场不变](after/steady_effort/history-390.png)。反向的更新条件是“看余力增加是否重复。自报不能证明实际努力相同。”没有要求在下一次训练达到给定余力。每组只看可连续比较、次数相同的最近至多三场，自报缺失或只有下限时不作精确比较。

独立补了一组[只有上斜余力减少](after/incline_effort/history-390.png)。平板和夹胸仍记为 8 次，正文、身体配对与下一次核对对象都指向上斜。从上斜这句直接点入，[11 月 25 日原组](after/incline_effort/finding-2026-11-25.png)显示每只 20 kg、8 次、RIR 0 和修订 3。窄屏日期选择框的长选项在收起时只显示前半段，框下紧邻的完整文字展示日期、动作、组位、负荷和次数。

[桌面](after/more_effort/history-1440.png) · [320 宽](after/more_effort/history-320.png) · [大字号纵滚后](after/more_effort/history-320-150-action.png) · [原始输入](after/more_effort/inputs.json) · [各入口的日期、修订与数据库指纹](after/more_effort/checks.json)

## 核对范围

- [首次基线复现](first-reproduction.txt)在修改周报前运行。用最终 27 项测试复核 [4.19 基线](pytest-419.txt)，17 项失败，10 项通过。失败中 16 项涉及产品输出，另 1 项是旧版没有新增的自报余力筛选函数。
- [4.20 专项与原回归](green-final.txt)共通过 115/115，含新增 27 项和原 88 项。测试过程中发现，若优先给出另一动作的换重提示，默认原组会从上斜切到平板。现已保留默认原组、身体配对和复核任务的一致排序，另列须核对的器械负荷。[Ruff](ruff.txt)检查本专项 3 个源码、1 个测试和 2 个回放文件。
- [修前](browser-before.txt)和[修后](browser-after.txt)均独立创建临时 SQLite。上海时区，样本来自 11 月 16、21 和 25 日，截止 11 月 29 日 23:59:59。六组输入逐一比较，修前修后训练输入 JSON 字节一致。[离线校验](archive.txt)对照复测包的五份原周报，摘要五项均一致，全文差异仅限独立导入的睡眠来源修订散列。所有签发 ID 均由对应代码自行生成。
- Chromium 159.0.8154.6 本机工作台。12 份签发分别重开，下载 12/12 与各自签发原文逐字节相同。点击摘要和下一步，在合并的结论中选“上斜”，切换 3 个日期，72/72 次对上原组、修订、次数、RIR。检查前后工作组与事件全表散列、报告载荷和签发正文散列、版本记录计数均未变。跨版本读取另见总验收。
- 390×844、1440×900、320×844 和 320×844 根字号 150% 共 48 次检查。桌面与 390 宽的首屏完整展示五段摘要。320 宽大字需要纵向滚动。按段滚动后检查每行中央是否被遮挡、能否在视口内阅读和有无横向溢出。对照屏幕截图另行检查了手机、桌面、窄屏及放大后的重点样本。
- 本目录仅统计 6 组合成样本，未调用真实或受控模型，未访问生产数据。未做真人试用或实体设备测试。每组的 `report.md` 为签发原文，`history.md` 为实际下载，`signature.json` 含签发摘要和引用，`history.json` 为初始视口，`checks.json` 为滚动、点击和只读核对记录。

## 在仓库根目录复核

离线检查只需 Python 标准库。未携带原始 ZIP 时省略 `--zip`。

```bash
python artifacts/decision_420/weekly/check_archive.py --zip HealthZIP_419_Replay.zip
```

重新出具报告使用仓库虚拟环境、本机 Chromium 及其系统动态库。下列命令新建输出目录。脚本使用本地临时工作区并禁用解释请求。

```bash
source .venv/bin/activate
out=$(mktemp -d)
mkdir "$out/base"
git archive 355e8f2f83738563b36279895a7133a9a7c84bf1 | tar -x -C "$out/base"
proof="$PWD/artifacts/decision_420/weekly"
export PYTHONDONTWRITEBYTECODE=1
common="$PWD:$PWD/tools:$PWD/tests/training"
PYTHONPATH="$out/base/src:$common" python "$proof/replay.py" "$out/before" --before
PYTHONPATH="$PWD/src:$common" python "$proof/replay.py" "$out/after"
python "$proof/check_archive.py" --root "$out" --zip HealthZIP_419_Replay.zip
python -m pytest -q --tb=short tests/integration/test_{weekly_420,weekly_419,weekly_reading,weekly_counterexamples,decision_419}.py
```

本机 Chromium 用到的附加动态库位于 `/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu`，运行时已加入 `LD_LIBRARY_PATH`。
