# 练前与实填验收

[同案对照与工作台回放](index.html)　[先验预期](expectations.md)　[原始点击核对](verification.json)　[离线核验脚本](verify.py)

基线为 934172a2fbc823f871e1e8847df6f011044d82b1。合成输入只写临时 SQLite。浏览器为本机 Chromium 159.0.8154.6，上海业务时钟。原始签发 ID 每库独立产生。下面同一版本内的 ID、修订和下载字节严格核对，跨版本用相同的业务输入配对。

## 从上次的问题到今天第一组

[修前练前主行动](follow/before/blank.json)写“最近两次均为 11 次，高于 11 月 21 日的 10 次，看第 1 组的改善能否保持，记录实际休息。”上斜在[前一份周报](follow/before/blank.md)里回升，却从这句行动中消失。[修前断言](follow/before/result.txt)因此未通过。

[修后](follow/after/blank.json)在同一句后接“轮到上斜哑铃卧推第 1 组时（最近 8→10 次），看这次回升能否保持，记录实际休息。”后续问题的最后两条证据确实是上斜原组。正式工作台的相邻案例中，[平板本场换成 65 kg](after/drop-both/review-390.png)，先照平板的安排录入，之后才练上斜。[下次回顾](after/drop-both/return-390.png)仍可看到保持条件。

[另一例](after/third-first/next/report.md)将第 3 组换为 55 kg，第 1、2 组仍为 60 kg。只保存首组后，周报保留第 1 组持平和第 2 组待核对。[下次练前](after/third-first/return.txt)仍显示第 2 组 10→9→8，变化的第 3 组分开记。不能从首组结果推断其他组已经复核。

## 同一人、同一计划的真实实填

- [A 的输入](A/after/inputs.json)与[修前输入](A/before/inputs.json)相同。修后 [390 首屏](A/after/review-390.png)上，计划与上次实绩的入口纵坐标为 315–528，记录按钮 620–668，稍后上斜 702–800。1440 宽时，[三者分别为 312–525、593–641、312–410](A/after/review-1440.png)。这是视口内实际元素边界，无法说明真人理解率。
- [间隔和实际休息](A/after/review-later.png)显示“实际休息未填 · 约定 180 秒 · 时刻推算 200 秒”。展开历史后核对原组 ID、修订、日期、公斤数、次数和余力，再用 Esc 回到原控件。上斜不接管平板的入口。
- [训练前状态](A/after/check-state.png)只读后返回。[425 与 450 分钟](A/after/sleep.png)说明当晚少 25 分钟，仍看自评与热身。没有替用户确认热身正常。
- [录入](A/after/record.png)起始各项为空。先填 60 kg 和 10 次，切为深色实底，[打开上次记录](A/after/partial.png)，再切回浅色和刷新，未提交的数字、单位、当前组仍在。数据库摘要与打开时相同。随后明确填余力 2、完成本组，并在[组详情](A/after/start-0-fields.png)补记实际开始时间。仅该组两次明确编辑。下一入口落到[上斜第 1 组](A/after/next-0.png)，没有继续填写。
- [下一份周报](A/after/next/report.md)显示“杠铃平板卧推第 1 组已回升，持续回落的判断减弱，再看能否保持。”同时提示“绳索夹胸第 1 组此前持平，本次没有新记录。上斜哑铃卧推第 1 组没有新记录，是否回升仍待观察。”核对前期周报、月报、训练签发和导出，未产生计划采纳。
- [独立分支](A/rest/rest185.png)另填上斜 20 kg × 10 次、余力 0、实际休息 185 秒。[原组](A/rest/actual-1.json)的手记方法为 manual，相邻时刻推算仍为 200 秒。[新周报](A/rest/next/report.md)保留“上次实际休息未填，本次手记 185 秒，休息待确认，自报余力 2→0 次，不更新原判断。”[另例用秒表记录](rest/after/drop-both/return.txt)后，下一次练前明确写“上次秒表 185 秒”。
- [A 的实测回执](A/after/receipt.json)记录本机进入训练页到练前就绪 2.772 秒。一次键盘展开平板表约 12 毫秒，上斜表约 21 毫秒。仅此轮计时，不作统计分布推论。

## 复测分母

| 真实工作台或专项 | 完成 | 原始证据 |
|---|---:|---|
| 4.21 的 5 类输入，每类只填首组和实填两组，另加 2 条主动标注休息 | 修前 12/12、修后 12/12 | [配对证据](verification.json)，两版各 692 个浏览器核对项，原始 PNG、签发、点击与写入回执均在 before、after、rest 下 |
| 早期练前阅读、刷新与锁定 | 9/9 | [回执](reader/receipt.json)，84 项 |
| 4.19 练前 | 14/14 | [总表](replay419/summary.json)，192 项 |
| 4.20 工作台 | 10/10 | [计划变化](replay420/dropTrue/receipt.json)及同级目录，429 项 |
| 导航、草稿、手选、热身、跳过、删除、重复、锁定和状态限制 | 25/25 | [总表](navigation/summary.json)，750 项 |
| A 实填 | 2/2 | [只存平板](A/after/receipt.json)与[两组](A/rest/receipt.json)，另附 4.21 同输入读卡和点击 |
| 本地受控解释 | 2/2 | [回执](controlled/receipt.json)，分别验证成功后草稿与刷新保留，以及锁定后迟到不呈现。每例一次进程内替身调用 |
| 练前、判断和工作台桥接专项 | 263/263 | [pytest](checks/pytest.log) |
| 训练组件 Node | 20/20 | [原始输出](checks/node.log)，[相关文件 Ruff](checks/ruff.log) |

修前 12 条工作流完成表示脚本中的写入、重开和原有行为检查通过。新预期的修前失败独立保留。各套脚本有重叠输入，未合并成人数。真实模型 0、真人 0、生产数据 0。真实 iPhone、Safari、系统键盘、屏幕阅读器未在这组运行。独立方向、权限和跨期反例见上级材料。

## 视觉复核及反馈

[390 深色](A/after/dark-390.png)、[宽屏深色](A/after/dark-1440.png)、[320 宽放大 150%](A/after/review-320-150.png)、[横屏](A/after/landscape.png)、[高对比](A/after/contrast-390.png)、[强制色](A/after/forced-390.png)和[减少动态](A/after/motion-390.png)来自正式页面。原生系统偏好和宿主手选均同步到 iframe。工具栏是玻璃，数字与录入用实底。减少透明度和高对比时滤镜关闭。A 手机上能看到完整稍后上斜，睡眠需继续下滚，桌面可同时看到。大字和横屏需要纵向滚动。

[实际像素抽样](checks/contrast.json)中，明暗首屏正文、次要字、按钮文字及工具栏文字对比度最低 5.602，范围图点、区带与边界最低 3.142。工具栏选取文字周边出现至少 100 个像素的实拍背景色中对比度最低值。覆盖指定区域，不代表测遍全站所有控件。减少透明度手选实底与高对比、强制色降级有 DOM 记录。未在不支持滤镜的独立旧浏览器上测。

最后一次补拍 A 采用区分“此前持平”和“是否回升”的新版周报摘要。旧用例的复跑保留当轮签发，不改写其正文。最后一次补跑 4.21 全套时，进程在最后一条结束之前被中断，已用相同输入重跑该条。

首轮多组提示重复，三张 390 手机图的记录按钮越过首屏。[早期画面](checks/interim/signed.png)与[修后画面](navigation/signed/review-390.png)可直接比较。合并同范围差距后重跑全部导航。4.19 缺协议的普通组也曾丢失较早数值，现显示 [12、10、8 与待核对原因](replay419/ordinary/review-390.png)。4.20 的“核对本场安排”同时出现于标题和按钮，旧驱动误将标题当按钮，修正为检查真实按钮、限制顺序和点击后原组，保留[原运行记录](checks/interim/final420.log)和[该例复测](checks/interim/repeat420.log)。

## 本地重放

仓库根目录激活项目环境，确保 Playwright 可用。下列脚本只开本机临时数据库，使用全新输出目录。若使用本机 Chromium，可设 CHROME 为可执行文件绝对路径。复现基线时，用 git archive 将上述提交展开到独立目录，把 PYTHONPATH 中的 src 和测试夹具目录切至该目录，原 4.21 附带的流程脚本仍可直接运行。A 同案驱动需保留当前 tools 与 tests/training，使用 --baseline 参数。

```bash
root="$PWD"
scratch="$(mktemp -d)"
export PYTHONPATH="$root/src:$root:$root/tools:$root/tests/training"
python tests/training/flow_422_browser.py --output "$scratch/A"
python tests/training/flow_422_browser.py --output "$scratch/with-rest" --second
python tests/training/flow_421_browser.py --output "$scratch/flow"
python tests/training/flow_421_browser.py --output "$scratch/rest" --cases third drop --branches both --extra-rest
python tests/training/flow_420_browser.py --output "$scratch/replay420"
python tests/training/training_reader_browser.py --chromium "$CHROME" --output "$scratch/reader"
python tests/training/pretraining_cases_browser_419.py --chromium "$CHROME" --output "$scratch/replay419"
python tests/training/record_navigation_browser.py --chromium "$CHROME" --output "$scratch/navigation"
python tests/training/pretraining_explanation_browser.py --chromium "$CHROME" --output "$scratch/controlled"
pytest -q tests/integration/test_{pretraining_state_418,decision_419,pretraining_reading_419,pretraining_sleep_420,training_decision_420,training_decision_421,pretraining_422,training_bridge}.py
node --test tests/training/*.cjs
python artifacts/decision_422/training/verify.py
python artifacts/decision_422/training/contrast.py
```

离线核对只使用 Python 标准库，像素抽样另需 Pillow。原始截图和签发不需要启动产品。恢复本轮前状态时用交付补丁的逆向差异，先在独立工作树检查。保留现有签发和测试包，不回填历史。
