# 练前决定、当前计划与跨周回读

[先看修前修后问题清单](expect.md) · [交叉审阅周月报](independent.md) · [附件重放前](before-service.json) · [附件重放后](after-service.json) · [其他 25 条入口](navigation.json) · [主题和动效](appearance.json) · [旧签发重开](legacy.json)

## 用户会看到什么

| 训练情境 | 21f2a018 实测 | 修后 Chromium 实测 |
| --- | --- | --- |
| A 从月报回到器械前 | [首屏](before/baseline-390/first.png) 的记录按钮底边为 850，原文的第 4 组和稍后卡片的第 3 组不一致 | [首屏](after/baseline-390/first.png) 先记平板第 1 组，60 kg × 8–12 次，上次 11 次。按钮底边 609，稍后第 4 组底边 786。[原组](after/baseline-390/review-later.png) 展示上次 6 次、前 3 组合计 26 次、实际休息未填。历史 RIR 2 不成为今天目标。[真实落点](after/baseline-390/land.png) 为本次首组 |
| U07 同一九组计划换睡眠 | [短睡](before/short-390/first.png) 的睡眠卡在 y=1500 至 1664，第一屏无法读到 | [短睡](after/short-390/first.png) 主睡眠 3 小时 45 分，[依据](after/short-390/review-body.png) 为此前同源 3 晚中位数 7 小时 30 分。提示先核对完整性，未宣布缺段。卡片底边 542，按钮 629，稍后重点 805。[通常睡眠](after/chest-390/first.png) 为 8 小时。两者没有改写计划 |
| U07 不同的缺项及状态 | [无睡眠](before/nosleep-390/first.png) 没有条目，自评未填仍给回落复测 | [缺主睡眠](after/nosleep-390/first.png) 明确暂无可确认记录。[未自评](after/unknown-390/first.png) 先核对状态和热身。[明显疲劳](after/fatigue-390/first.png) 的既有限制及核对入口在前，仍可如实记录 |
| U08 第 2 组改为 5–7 次 | [原文](before/different-390/signed.txt) 既说上次 8 次超上限，又写「看能否回升」。按钮底边 870 | [原文](after/different-390/signed.txt) 与[首屏](after/different-390/first.png) 均按今天 5–7 次记录。上次 8 次仅作参考。首组 8–12 次，记录按钮底边 629，稍后第 2 组底边 782。[实际焦点](after/different-390/land.png) 仍为首组 |
| B 12/05 快捷记录、12/06 签周报、12/08 再开训练 | [旧 8 次后的练前](before/eight-390/signed.txt) 仅写第 4 组 6 次待观察，首要关注转向上斜第 3 组 | [8 次](after/eight-390/first.png) 和 [5 次](after/five-390/first.png) 并列 11/26 和 12/05 第 4 组，保留手记休息 180 秒，明确缺开始时刻。不能更新同条件判断。[仅首组](after/early-390/first.png) 明确第 4 组还没有新实绩。均在新会话第 1 组落点 |

以上底边为 390×844 CSS 像素，四舍五入到整数。每个场景目录中的 `signed.txt` 是展开「查看签发原文与判断依据」读取的页面原文，`result.json` 内有关键签发字段、各工作组计划、原组来源、独立连接核对值、主睡眠来源、可见文字、键盘开合、实际焦点、只读校验及远端请求记录。副本分别签发，库间 ID 不做相等假设。截图只保留首屏及少量关键交互。

## 改动与回归

- 服务在原动作实例、工作组位、修订、口径、协议和历史资格均满足时绑定本场次数范围及计划余力。上限、固定次数、单侧范围、没有次数目标和上次低于今天下限各自处理。已有空间时仍可观察保持或回升。上限冲突不再被稍后观察、复测条件或浏览器自算文案覆盖。
- 只有同场、同动作实例、同负荷口径并且实际开始前确已完成的前组才参与合计。上一份问题与新实绩有明确身份但缺时刻时，按日期并列，只读展示。旧签发、权限与首组开始后的锁定逻辑保留。新练前版本为 `session-pretraining-review-1.13.0` 和 `pretraining-reading-9`，无需修改库表。
- UI 将首组计划和上次实绩并排，今日状态和主操作在同一卡内，剩余关注按动作实例收起。限制或手选会保留原操作优先级。初版分组展开在 iframe 刷新时会错关，原因是不同动作共用一把 DOM 键。改用实例和工作组 ID 后，经键盘逐一展开、关闭与焦点返回验证。
- 新投影初测让 6→12→12 次失去「高于」说明，在 4 种签发组合下失败。补回最近两次与再前一次的实际差异后，保留原断言通过。420 和 421 两处要求「有意进阶」的旧断言更新为核对计划并明确禁止推断意图，版本断言同步。旧浏览器脚本对睡眠空卡和所有观察都应常显的假设已替换为显式缺项、逐项展开及原 ID 校验。没有改写旧签发或历史测试输入。
- 附件 20 个练前场景修前修后各正式重放一次。专项 pytest 203 项通过，其中新增 22 项。浏览器同输入 15 对，另跑原 25 项导航及 4.22 从练前到下周的正式流程，均通过。每对首组定位和只读校验均通过，浏览器错误、控制台错误及远程请求均为 0。另从新版代码分别重开实际 4.26 合成签发，并在再次签发后比较原件。旧周报曾关注首组而旧月报关注末组时，旧关注按各自来源保留，首项可能仍为首组。
- 浅色手机 390×844、深色桌面 1440×900、深色 320×640 根字号 150% 及额外的逐元素字体放大测试均通过。小屏允许纵向滚动。使用本机 Chromium 159.0.8154.6，未测试实体 iPhone、Safari、系统读屏器、真实使用者或真实模型。

## 复现

从检出目录运行。CHROME 指向 Playwright Chromium 的可执行文件，KIT 指向解压后的附件目录，需有可渲染中文的字体。仅在隔离临时库执行。修前在独立的 21f2a018 检出目录运行，A 和 P 仍指向当前验收脚本路径，并将 after 换成 before。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export ROOT="$PWD" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export NO_PROXY=localhost,127.0.0.1
A="$PWD/artifacts/decision_427"
P="$A/pre"
D=$(mktemp -d)
python "$P/verify.py"
python "$KIT/replay.py" "$D/new.json" --group pre
python "$P/browser.py" "$D/after" after baseline:390 short:390 different:390 chest:390 nosleep:390 fatigue:390 unknown:390 short:1440 different:320 baseline:1440 different:1440 short:320
python -m pytest -q tests/integration/test_pretraining_plan_427.py tests/integration/test_training_decision_42{0,1}.py tests/integration/test_pretraining_{reading_419,sleep_420}.py tests/integration/test_review_options_421.py tests/integration/test_f1f4_target_coverage.py
python tests/training/record_navigation_browser.py --output "$D/nav" --chromium "$CHROME"
python tests/training/flow_422_browser.py --output "$D/flow422final"
```

先运行[正式快捷记录和周报页面](../web/README.md)生成三路临时库，SIGNED_B 指向其 pages 目录。随后执行以下命令。browser.py 在只读源库上执行 SQLite 备份，将副本读入新库。next.py 仅用于从同版或旧版签发副本重新核对业务层。collect.py 是本次按场景并行执行后整理回执的辅助程序，不参与正式产品逻辑。verify.py 可直接在解压目录中离线校验已交付的结果，无需连接 GitHub 或安装项目依赖。

```bash
export SIGNED_B="$D/pages"
python "$P/browser.py" "$D/after" after eight:390 five:390 early:390
python "$P/next.py" "$SIGNED_B" "$D/reopened"
```
