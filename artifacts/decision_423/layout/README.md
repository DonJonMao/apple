# 报告首屏和图形交互

[打开离线对照](index.html) · [冻结预期](expected.md) · [修前逐例](before/measurements.json) · [修后逐例](after/measurements.json) · [练前独立试读](training-review.md) · [报告交叉审阅](limitations.md) · [额外身体证据](index.html#bodies) · [918 行月报](scale/README.md)

## 读数口径

以 4.22 分支夹具的固定 18 例构成原分母，其中 14 例有图形卡，4 例为文字卡，另增 4 例。每例新建独立 SQLite，通过真实服务签发后用 Chromium 从应用历史入口查看。未配置真实模型，读取包装器拒绝外部解释请求。截图以常规页面为准，320 宽 150% 使用根样式的字号调整。所有训练和身体记录均为合成数据。

- 对行动、限制元素分别建立 DOM Range，读取正文文本实际下沿。容器的下沿也列在 element_bottom，保留 4.22 的并行口径。下沿在视口内且中点命中该元素才计完整入屏。大字可纵向滚动，另实测内容滚动可见、键盘打开原组、展开修订、Escape 关闭和焦点返回。未穷尽所有设备、字体和辅助技术。
- 原图形行动和限制文字下沿的 390 完整入屏数由 9 和 7 各升至 14，桌面仍为 14 和 14。320 默认由 7 和 5 各升至 14。320 大字由 0 和 0 到 10 和 4，若把上下内边距也计入则为 10 和 2。大字下部分正文仍需向下滚动。
- 7 场和 13 场月报对每个可见柱读取宽、高及实际值，分别核对同宽和单位高度。13 场月报点选 11 月 25 日，在 390→320→390 之间检查日期仍处于展开页，实点核对 9 个原组标识，再回全月。W06 周报与第三部位反例月报另检查切换主题、切换部位再返回时的对照对象、标题和日期。
- W08、W09、仅身体及仅中止单列为文字。核对签发的判断、行动、实际下载和账本。仅中止的完成工作组保持为 0。

## 复测

从本地产品仓库的独立快照运行。ROOT 指向待测产品根目录，CHROME 指向 Playwright 支持的 Chromium。使用已装项目依赖、无模型凭证的测试环境，设置好必要的字体和浏览器动态库。将 proof 指向本目录，run 的目标必须是全新路径。4.22 输出正常采集后，正确行为断言应非零退出。读取现存证据可在解压材料副本执行 check.py，它会覆盖本次测量摘要。

```bash
proof="$PWD/artifacts/decision_423/layout"
export ROOT="$PWD"
run="$(mktemp -d)/screens"
bash "$proof/run.sh" "$run"
python "$proof/check.py" "$run"
```

cases.py 与 real.py 基于 4.22 分支驱动，增加了独立密集场景、正文范围、选中态、键盘和原组核对。summarize.py 在交付副本从前后两份测量生成对照，offline.py 在断网 Chromium 检查本页内的相对路径和各案例开关，总入口返回链接由总包核对。

## 排查记录

- [初次密集驱动](initial/dense-driver/receipt.json)曾在选日后直接检查整月配对，4.22 无法返回全月，驱动当前先重开同一签发。[第二次](initial/dense-collapsed/receipt.json)的日期隐藏在中间展开区，现通过用户入口展开再实点。修前选日随窗口变化被隐藏、缺返回入口仍单列为产品失败。
- [早期 JS 版](initial/js/W02.json)把比较符与数字连写，Streamlit 的 HTML 过滤删除脚本，单独运行 JS 语法检查没有反映真实浏览器问题。修正写法并补嵌入约束测试，未放宽 HTML 过滤。随后[首轮通过版](initial/first-success/measurements.json)的[密集标题](initial/first-success/dense-390.png)仍需 11 行，继续改进同动作组位并列和各自条件标识。
- 构建对照 HTML 期间曾在说明文件生成前执行[离线自查](initial/offline-first.log)，缺 README.md，说明补齐后重测。
- [候选 03 读数](initial/candidate03.json)符合这批布局验收。随后在 A 月报发现，没有新增实绩的旧关注项加入主图后，原来的简明行动被较长的通用段落替代，主图和身体卡超出手机首屏。见[排查截图](initial/pending-first.png)和[原断言日志](initial/pending-first.log)。调整为保留本期简明判断，旧问题按原截止时间合并，在主图后仍然可见、可查。

## 交付完整性

运行 `python -B audit.py` 可复核材料类型、签发和下载一致性，并检查已测非空正文、标题、组别和数字的边界是否有超过 1 CSS 像素的相互交叠。折叠中没有文字的条目不算可见内容。检查只覆盖选择器列出的元素。参见[几何与文件核验](audit.json)和[断网操作回执](offline.json)。

## 额外七条 390 宽浏览器路径

[预置条件](bodies/expected.md)规定 11 月 21 日和 25 日两端、缺口和六个原组。原驱动只签发的五个案例在此另建独立合成库重签。加上心率与缺口同时出现、SDNN 与 RMSSD 同日输入两例。每例打开全月依据，点末次，键盘打开日期依据，逐个展开六组修订，关闭时检查焦点，返回全月并下载。检查记录包括产品账本、原始身体记录与可见时刻、实际下载、原组 UUID、实例和修订。每例均通过，共核对 42 条弹层原组。RMSSD 仅验证未混入 SDNN，当前月报日期弹层不展示 RMSSD。

首次核验程序直接截取原始列表所有组的结束日期，六例含未完成草稿导致异常。[首轮日志](bodies/initial.log)保留了错误。核验时改为只统计已完成组，完整原始列表仍保留，重新运行七例，[第一组结果](bodies/a.log)和[第二组结果](bodies/b.log)均通过。与原 13 份补测重合的案例不另计独立样本。额外批次在与布局回归相同的干净环境中，从产品根目录运行以下命令。CHROME 指向 Chromium 可执行文件。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python -B artifacts/decision_423/layout/bodies/inspect_cases.py "$(mktemp -d)/evidence"
```
