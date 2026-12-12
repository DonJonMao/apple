# 先记录哪组，轮到哪组再核对

打开 [离线对照](index.html) 看 25 组前后首屏、点击落点、正文与签发。每组用独立合成库实际启动 app.py。仅连接回环地址，模拟训练时钟。手机视口为 390×844，桌面 1440×900，另测 320×844 与 390×844 下字号放大至 150%。[逐例对照](comparison.json) 标明哪些场景跑了四种布局。

## 实际检查结果

在 24 个已有组可定位的场景里，旧版有 11 个场景落点偏离独立预期，新版为 0。第 25 个是无组的自由训练，通过明确新建一条空白草稿开始。每例都比较了原始动作及组 ID。查看历史、定位输入框没有改写原组。上述数值是给定输入下的导航结果，无法推断真人误点率。

新版本的 23 份有效训前回顾中，按钮下方的改判条件在 390×844 默认字号均能完整读到，另外两例已经开始且没有签发回顾。15 组另测桌面、320 宽及 390 放大字号。320 宽全部能看到完整记录按钮。字号放大到 150% 时有 13 例需向下滚动才能看到完整记录按钮，滚动后均可点击，落点都看得到完整的动作、工作组位与输入框。可对看[放大后首屏](after/swapped/review-390-150.png)与[点击后](after/swapped/record-390-150.png)。最密集的默认上斜反例，改判说明下缘约在第 843 像素，若使用不同的浏览器工具栏高度或系统字体，需要预留滚动空间。

本轮最终版按 4 组彼此独立的场景并行运行，逐例保留原文和截图，汇总为 [25 例记录](after.log)。之前中断的一批只有未完成的上斜例，没有纳入统计。可运行 `python verify.py` 离线复核[统计、落点与校验](verify.json)，无需启动产品。750 条检查来自同一批场景的不同断言，含布局、按键、回执和保存边界。

## 从用户需要做的事读图

1. [上斜排在第 3 项](index.html#swapped)。旧按钮只写“记录本组”，点后进入上斜每只哑铃的重量框，动作名在屏幕上方。修后绿色按钮标明平板第 1 组，落点可见平板、计划第 1 项、工作组位、外部总重和实际单位待确认。灰色按钮仍能打开上斜原组。按钮后说明轮到上斜再核对，展开“为何”可回看依据。中间夹胸的原计划、上次实绩、本组目标均显示第 4 档。
2. [签过周报的三组平板](index.html#signed)。从 [11 月 29 日周报](after/signed/prior.md) 读到首组 10→12 次、后两组 7→6 和 7→5 次。旧训前回顾把三组都写成“还没有新实绩”，点后定位第 2 组。修后首屏保留三个变化，先记第 1 组，重点核对后两组的范围、前序量和休息。[回看原组](after/signed/history.png) 优先显示第 2 个工作组。
3. 12 月 5 日 17:14，用工作台填写第 1 组 60 kg、9 次、RIR 2 并确认。原回顾锁定，重新打开后定位第 2 组，[屏幕仍能看到首组的 60、9、2](after/signed/locked-next.png)。结束本次训练，按 12 月 6 日中午截止，再生成[下一份周报](after/signed/next-week.md)。本周 1 场、1 个已记工作组，回传的动作实例、组 UUID、修订、录入时刻、负荷和次数一致。快捷完成未填开始时刻，前序完成量待确认，不推断为顺序改变。后两组没有新实绩，保留待查。
4. [仅首组已更新](index.html#partial) 保留首组新增 8→10 次，后两组仍可读到 9→7 和 8→6 次。[手动选上斜](index.html#manual) 或 [11 次草稿恢复](index.html#draft) 时，主按钮随选择走，同时留出原顺序入口。切回平板并未覆盖这份草稿。
5. [相关不适](index.html#pain) 和 [明显疲劳](index.html#fatigue) 先核对今日状态。[改为 65 kg](index.html#load) 先核对本场安排。三例均保留如实记录。训练前 [225 分钟](index.html#sleep225)、[480 分钟](index.html#sleep480) 和 [缺最新睡眠](index.html#sleep_missing) 的首屏分别说明时长短、单晚不能判断恢复或省去缺失读数，没有用 12 月的睡眠解释 11 月的动作变化。
6. [热身后补组前休息](index.html#after-warmup)。更多与详情折叠项标明休息，列表第 2 组对应第 1 个工作组。打开核对不写入。填入 145 秒和“秒表”后保存，仅这组的手工休息字段和修订改变。原计划、实际负荷、单位和完成状态保持不变。

## 范围与边界

- 期望取自输入动作顺序和组列表。用户手选、已进行中、未同步草稿有独立的预期位置。浏览器从实际焦点输入框向上取动作实例并读组 UUID。回执保留导航前后计划修订、组修订、实际字段及事件总数。自由训练尚无组时使用明确的“新建空白草稿”入口，只有此操作需要新建一条空组。
- 同一场景在两个版本各起独立数据库，业务输入逐项一致，库内随机标识各自在本次回放中比对。两例开练前未生成有效回顾且已经进行中，保留锁定状态，未补签。其他例的 issue.json.gz 保留数据库签发回执，含本次合成库的临时目录。issue-meta.json 包含未压缩 JSON 的 SHA-256。signed.json 方便直接核对签发的卡片和动作摘要。实时的记录入口说明仅在活动表单中生成。旧签发原文未改。
- 390 与 1440 检查完整标题、适用的行动、身体和跟进信息，以及主要记录按钮。320 与字号放大检验无横向溢出、控件不截字、定位后动作上下文和焦点可见，较长回顾允许纵向滚动。字号测试逐元素设置实测字号的 1.5 倍。真实手机软键盘、屏幕阅读器语音、iOS/Safari、真人完成时间和误点率未测。以上是代码代理对实际页面与原文的评审，真实模型调用 0 次，未招募真人。

## 本地复现

从仓库根目录运行。需要项目依赖、Node、Playwright 及兼容 Chromium。可通过 --chromium 指向已有二进制。本轮实际使用 Chromium headless shell 1255。基线从 HEAD d1210885 只读导出，脚本来自当前工作树。回执保存到新临时目录，应用库逐例隔离。基线按 4.19 的要求记下所有失败，修后任何一条失败会使脚本失败。

~~~bash
export PATH="$PWD/.venv/bin:$PATH"
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
work="$(mktemp -d)"
mkdir -p "$work/base" "$work/tmp"
export TMPDIR="$work/tmp"
git archive d1210885 -- src app.py .streamlit | tar -x -C "$work/base"
PYTHONPATH="$work/base/src:$PWD" python tests/training/record_navigation_browser.py --checkout "$work/base" --baseline --output "$work/before"
PYTHONPATH="$PWD/src:$PWD" python tests/training/record_navigation_browser.py --output "$work/after"
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
pytest -q tests/integration/test_{training_mode_targets_ui,training_entrypoint_ui,training_bridge,v13_training_ui,training_redesign,review_training_ui,review_candidate_flow}.py
for suite in monthly_handoff_browser phase3_session_review_browser training_option_browser
do
  PYTHONPATH="$PWD/src:$PWD:$PWD/tests/training" python "tests/training/$suite.py" --output "$work/$suite"
done
~~~

## 开发期间的问题和复测

- [Node 基线](node-before.log) 有 8 条新要求失败，旧 4 条通过。[修后](node-after.log) 共 15 条通过。另有 [AppTest 基线](diagnostics/rest-before.log)，缺实际单位时详情默认 kg。改成待确认后，两条旧用例依赖默认值，[失败记录](diagnostics/pytest-implicit-unit.log) 已保留。旧流程改为显式选 kg 并校验实际值。[定向 55 项回归](pytest.log) 通过。
- [浏览器初跑](diagnostics/before-01.log) 发现默认 Chromium 1254 未安装，改用本机 1255。[读取外置记录失败](diagnostics/before-02.log) 后改用正式 read_multi_period 取回原组。[回顾等待超时](diagnostics/try2.log) 后保留错误与页面，增加异步等待余量。未对生成速度设产品门槛。[基线缺新身体卡](diagnostics/before-04.log) 改为记录未通过并继续。详情单位占位文案在输入属性中，[初次读正文未命中](diagnostics/rest1.log)，现同时查控件与页面。
- [旧脚本待机失败](diagnostics/regress1-phase3_session_review_browser.log) 后为回环地址禁用代理。[未安排的上斜](diagnostics/regress1-monthly_handoff_browser.log) 检查改为“本场未安排，不加练”，保留对平板 8→10 与原组的核对。另一次并行浏览器复测[争用本地端口](diagnostics/port-collision.log)，两个实例均为临时合成库，增强端口隔离后[月报至训前 8 例](regressions/monthly_handoff_browser.log)、[历史回顾](regressions/phase3_session_review_browser.log) 和 [候选采纳](regressions/training_option_browser.log) 通过。
- 初版自动化全绿后，独立试读发现其他器械仍露出“4 level”，原文见 [开发中间版](diagnostics/before-setting-label.txt)。补[失败测试](diagnostics/unit-order-before.log) 后统一显示档位，补充实时记录顺序说明，再对相同输入完整重放。诊断日志仅替换本机目录和临时用户路径。
