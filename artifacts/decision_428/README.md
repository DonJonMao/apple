# HealthZIP 4.28 · 同一组训练，后来怎样了

先用浏览器直接打开 [index.html](index.html)。保留目录结构即可离线审阅。两栏来自实际签发的报告或工作台可见文字，栏外是审阅提示。原文可直接在文本编辑器打开。

| 要查的问题 | 证据 |
|---|---|
| 平板第 4 组多两次或少一次，能否推翻原判断 | [实际 8 次](chain/new/eight.md) · [5 次](chain/new/five.md) · [仅首组](chain/new/early.md) · [原先 7→6](web/origin.png) · [时间和手记实休齐备时](new-qualification.json) |
| 今天先记哪组，核对哪组 | [练前实测](pre/README.md) · [两端](pre/after/eight-390/review-later.png) · [主按钮落点](pre/after/eight-390/land.png) |
| 不同训练日期与历史订正 | [完整连续回执](chain/new/journey.json) · [分开跟进](chain/new/distinct.json) · [更正周报](chain/new/corrected.md) · [重签月报](chain/new/reissue.md) |
| 首次动作、缺组、反向、余力或睡眠反例 | [月报](month/README.md) · [六动作](month/reports/new/complex.md) · [回落与反例](web/new/m01/month-390/body.png) |
| 如何独立复核 | [逐项结果](issues.csv) · [预期](expectations.md) · [复现](replay.md) · [验收](acceptance.md) · [试读原话](review.md) · [必要时回退](rollback.md) |
| 技术记录 | [浏览器](web/README.md) · [解释交互](explanation/README.md) · [实现与科学边界](../../docs/training_decision_428.md) · [回归](tests.json) · [源码与文件校验](source_manifest.json) · [全文与证据量](metrics.json) |

本次只使用隔离合成数据。4.27 对照来自 afc1a0bf 的独立执行。工作台回顾、图表专项、月报矩阵和跨周链路使用各自独立库，核对 UUID 和签发哈希时只在同一份回执内比对。规则版独立成立。真实模型调用与历史模型回答重放均为零。受控回答仅验证练前解释交互。不能据此宣称真人理解率、医学正确率或训练效果。浏览器整页热读未达到 1 秒，详见验收记录。
