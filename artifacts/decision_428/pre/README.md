# 练前回顾、原组核对和首组落点

[执行前预期](expect.md) · [新增正式服务测试](../../../tests/integration/test_pretraining_followup_428.py) · [定向回归摘要](pytest.txt) · [导航回执](navigation.json) · [旧库重开](frozen.json) · [浏览器重放](replay.py)

## 从用户的问题进入

本表各行直接链接正式工作台。每个 390 宽样本均保留展开的签发原文 `signed.txt`、首层文本 `visible.txt` 和浏览器原始回执 `result.json`。文中的“首层”包括自然向下滚动可见的内容，截图为首屏。

| 情境 | afc1a0bf 复现 | 4.28 核对 | 证据与限制 |
|---|---|---|---|
| 12/05 平板末组 8 次 | [原文](before/eight-390/signed.txt) 的标题只说上斜和夹胸。原有 [末组入口](before/eight-390/review-later.png) 有三行历史 | [首屏](after/eight-390/first.png) 写明原问题由 11/20 的 7 次降至 11/26 的 6 次。12/05 记录 8 次，增加 2 次。上次手记 180 秒，再前一次未填。缺组开始时刻，原判断未更新 | [原组](after/eight-390/review-later.png) 首先显示 6、8 两行，均有 60 kg 和自报 RIR 2。约定 180 秒、时刻推算 200 秒与手记分别列出。更早原组仍可查。查看后 [真实落点](after/eight-390/land.png) 为本次第 1 组 |
| 仅把末组改为 5 次 | [原首层](before/five-390/visible.txt) 和 8 次分支的核对提醒相同 | [修后](after/five-390/visible.txt) 写明减少 1 次，观察同条件下是否仍少 | [原文](after/five-390/signed.txt) 中上斜和夹胸仍为 11/26，此后暂无新增。不能宣布退步 |
| 仅完成首组 | [修前](before/early-390/visible.txt) 已保留末组等待状态，未填零 | [修后](after/early-390/visible.txt) 明确第 4 组最近为 11/26，12/05 首组仅更新首组。第 4 组仍待新实绩 | [实际按钮与证据](after/early-390/result.json) 保留原计划核对优先级，可直接记录本次第 1 组 |
| 首组自报至少 2 次 | [原组](before/reserve-390/review-pair.png) 只显示“范围值” | [新原组](after/reserve-390/review-pair.png) 显示 RIR ≥2 | 此样本只修改首组自报限定词，不能据此设置新目标 |
| 训练前对照 | [基准](before/baseline-390/signed.txt) 已区分第 1 组和第 4 组 | [主线](after/baseline-390/first.png) 仍为首组 8–12 次、上次 11 次，轮到第 4 组核对。另见 [改计划](after/different-390/signed.txt) 和 [短睡](after/short-390/signed.txt) | 保留第 2 组 5–7 次的界限，短睡提示核对，不判断整体恢复 |
| 第 3 组旧问题，实际休息变化，已知开始时刻 | [修前运行](pytest-before.txt) 中 7 到 9 次被第 2 组的持平盖过。7 到 6 次遗漏差值 | [集成测试](../../../tests/integration/test_pretraining_followup_428.py) 将第 3 组置于第 2 组之前，保留两条独立问题。只更改次数的旧实绩修订与改重量失格也分别验证 | 完整起始时刻不等于实际休息相同。仅更正次数须重新核对同一原组的新修订，不计新训练 |

## 判定与回归

- 按动作归属分别取实际发生时间。原组以 ID、修订、工作组位置及可用的场内实例核对，不能用动作名或首行猜测。缺组开始的原值差异与计划资格、同条件表现、原问题是否更新独立。当前计划和今日状态的限制保持原有优先级。练后只为已有提示补“本场提示”范围。
- `session-pretraining-review-1.14.0` 和 `pretraining-reading-10` 仅用于新签发。三条旧分支均从 4.27 合成库的只读来源复制，在新会话签发后重读原件，原事件文本及反序列化内容一致。见 [旧签发摘要](frozen.json)。旧事件未迁移，也没有改写历史资料。
- 练前专项 224 项通过，包括 11 项新增。[基线重跑](pytest-before.txt) 在独立源码副本中放入相同测试文件，11 项均失败。日志只移除临时路径。其中 7 项因缺少新投影字段中止。另用四组计划的浏览器回执核实主要阅读影响。按 7 类输入和 3 种宽度共 9 对前后回放，窗口宽度不同的同一输入不重复计算为独立情境。原 25 种导航另跑一遍，均通过，含手选、在途、草稿重载、同名实例、热身、跳过、删除、疼痛和疲劳。导航回放跨越最后一次仅调整日期列换行的界面修订。最终 9 对回放中的修后记录均在该修订之后复验。
- Chromium 159.0.8154.6，390×844 浅色，1440×900 深色 [桌面](after/eight-1440/first.png)，320×844 和 320×640 深色根字号 24 px。390 常规样本重点卡底边最高 809 CSS px，当前组操作高度 48 或 69 px。窄屏大字需纵向滚动，改前日期断行，修后 [原组](after/eight-320/review-later.png) 日期和时刻分别保持一行。回执中 `steps.full-height` 为 320×844 度量，`steps.first` 为缩短高度。
- 真实键盘 Enter 展开、Escape 收起、焦点返回，核对环线与控件落点。每次打开重点组、首组及其他关注后再按首组记录按钮。检查 `route`、`landing` 和 `clicks`。另用独立连接读取所有展示原组的修订和次数，见 `verified` 及 `review-later-refs`。快照摘要 `before_check` 与 `after_check` 相同。不同合成库之间不比较随机 ID。
- 无真实模型、受控模型或历史模型回答请求。本项只验证规则版及重开既有合成签发。未实测实体手机、Safari、系统读屏器或真人理解。首次浏览器试跑缺少中文字体，切换到本机已有中文字库后重新完成前后截图和布局实测。

## 重放

从仓库根目录运行。使用已有 Python、Playwright、中文字体与本地 Chromium。将 CHROME 指向已有可执行文件，OUT 指向空的隔离目录，SIGNED_B 指向本轮完成周报签发的合成副本目录，包含 `{eight,five,early}/week-390-menu/signed.sqlite3`。该目录由上层连续流程生成。浏览器阻断临时回环应用之外的网络请求。不会修改来源库。历史测试在独立的 afc1a0bf 源码目录运行，使用相应的历史签发副本和本版脚本绝对位置，增加 `--before`。复现时保留本轮测试工具的回环就绪探测。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python artifacts/decision_428/pre/replay.py "$OUT/ui"
python artifacts/decision_428/pre/replay.py "$OUT/navigation" --navigation all
python artifacts/decision_427/pre/next.py "$SIGNED_B" "$OUT/reopen"
python -m pytest -q -p no:cacheprovider tests/integration/test_pretraining_followup_428.py
```

`replay.py` 复用 4.27 归档的 [合成输入](../../decision_427/pre/samples.json) 和 [正式浏览器流程](../../decision_427/pre/browser.py)。新增 reserve 在 baseline 上将所有平板首组设为自报至少 2 次。新测试另用 [三组计划](../../../tests/followup_fixture_427.py)，11/27 末组为 7 次，12/05 分别为 9、7、6 或未完成，防止固定组数或日期成为产品规则。
