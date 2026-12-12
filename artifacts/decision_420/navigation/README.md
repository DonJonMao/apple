# 记录入口和只读边界复测

> 按计划先记录杠铃平板卧推第 1 组。轮到第 2 个工作组时再核对。

[原组分化](signed/review-390.png) · [原第 2 组](signed/history.png) · [第 1 组录入](signed/record-390.png) · [明确保存](signed/after-confirm.json) · [锁定后定位第 2 组](signed/locked-next.png) · [下周报告](signed/next-week.md)

[完整日志](../checks/nav.txt) · [原程序汇总](summary.json) · [逐例复核](audit.json) · [运行脚本](../../../tests/training/record_navigation_browser.py)

Chromium 159.0.8154.6 使用本机临时 SQLite 数据和上海时钟。25 条独立运行路径，其中多例与[工作台前后对照](../flow/index.html)复用同一合成输入，不据此累加用户数。这里的操作核对未使用受控或真实解释服务。另有[两个进程内受控案例](../controlled/README.md)。

- [计划变动](load/check-plan.png)、[不适](pain/review-390.png)、[疲劳](fatigue/review-390.png)时，先显示核对和状态限制。查看计划不改变计划修订或实绩。
- [手选](manual/record-390.png)和[已有草稿](draft/record-390.png)优先。按[原顺序](draft/first-in-plan.png)可以返回第一项。
- [热身未完成](warmup/record-390.png)时先定位热身组。完成热身后定位[第 1 个工作组](after-warmup/record-390.png)。另一次明确保存只改该组[组前休息 145 秒和记录方法](after-warmup/rest-recorded.json)及修订。
- 已经开始的[首组](in-progress/receipt.json)或[后组](later-started/receipt.json)进入锁定状态，未补签开练前回顾。[跳过](skip/receipt.json)或[删除](delete/receipt.json)后核对下一有效组。[同名同器械](duplicate/receipt.json)及[同名不同器械](double/receipt.json)按实例和组 ID 检查。
- [自由训练](free/receipt.json)没有已有组。此例点击新建草稿，只产生一条空草稿。另查[空草稿本地切换单位](empty-draft/local-unit.png)未回写数据库。
- [225 分钟](sleep225/review-390.png)、[480 分钟](sleep480/review-390.png)和[缺本晚](sleep_missing/review-390.png)分别显示本晚时长、近期参照或省略本晚句。手表读数不替代当日自评。

## 分母和执行环境

25/25 路径、750/750 具名核查通过。23 份实签原件已独立检查散列、ID 和首卡摘要，另 2 例按锁定规则无签发。24 条已有组路径的查看前后快照相同，1 例明确创建空草稿。15 条实际打开历史页，2 条从手选或草稿切回计划首项。

25 条都在 390×844 检查，15 条额外复测 1440×900、320×844、390 宽字号 150%。70 份首卡布局回执检查通过，含自由训练的 1 份。69 次已有组的初始记录焦点与输入指定动作实例、组 ID 相符。共保留 189 张工作台截图。浏览器视口和字号模拟不覆盖实体手机或软键盘。

本机首次使用完整 Chrome 时缺少 `libatk-bridge-2.0.so.0`，[启动失败](../checks/nav-launch-full-chrome.txt)，没有进入任何场景。随后显式指定项目所用的 Chromium 无头程序完成全 25 例，未更改测试。复现可沿用[工作台回放环境](../flow/README.md)，按日志中的 `--chromium` 路径运行，另选一个空的输出目录。
