# 随包 49 组原输入复核

[打开并排对照](index.html) · [逐例回执](receipt.json) · [附件输入摘要](comparison.json) · [只读核对与页面生成](audit.py)

原始 7 个输入脚本在 934172a2 和本次工作区分别运行。4.21 原件放在 ../before/original，新签发件在 ../after/original。每次使用全新合成库、上海业务时钟和回环服务。签发时间、报告和训练组的身份不跨库复用。附件中的 comparison.json 由 HZ421 提供，里面的 before 和 after 是历史 4.20 与 4.21。此页另外以 4.21 重跑和 4.22 新签发并排。

## 核对方法

- 服务输入覆盖 fresh 13 组、extras 15 组、plans_holdout 11 组和 rir_holdout 10 组。复算脚本、输入和签发件哈希，核对 4.21 阅读文字。4.22 从签发计划重新计算组位、目标范围、下限和上限，换重及状态限制时不算次数差。核对实际值及余力到原组记录，每个观察项的日期、原组、修订和数值对应本实例轨迹。最后核对每组行为预期，包括签报与未签报、下降后持平、反向余力、计划变化、睡眠、状态优先。
- Chromium 390 × 844 的 signals 9 组、new_ui 11 组点击录入。对照记录前后实际数据库，核对预期第 1 组 UUID、焦点、按钮可访问文本、计划和草稿行。extras/browser 6 组保持原脚本只读。原始 signals 的页面文本在 receipt.json 的 visible_text 中。首屏截图和可滚动文字分开核对。
- 4.22 图形首卡保留签发原文折叠入口。验证面板的实际读数、目标、余力、观察、睡眠和界面文字与签发事实匹配，不强求首卡原样显示旧长段。全部点击动作只定位，不保存。余下实填链路另见总览。
- 补充对照期间发现出界说明重复组号，详见 [首次检查](reproduced-duplicate-alert.log) 和 [首次截图](duplicate-alert/level_after_drop/review-390.png)。修复后重新运行原脚本，保留首轮 signals 原始证据。
- 同一用户场景在多组间可重合，不能相加视作独立用户数。未用生产库、真实模型、真人或实体手机。这是已列行为的逐例程序核对与关键案例人工阅读，不代表每句话都经受试者验证。

## 复现

在已安装项目开发依赖和浏览器的干净检出目录中设置 ROOT 为当前仓库绝对路径，CHROME 为本机可执行 Chromium。下列命令在单独临时目录生成材料，分别在两个版本运行。无须运行旧 verify.py 来判断新版。

~~~bash
export ROOT="$PWD"
export CHROME=/path/to/chromium
bash artifacts/decision_422/before/original/replay.sh original
~~~

可以使用原附件 HZ421/replay.sh 代替上面的脚本。要复核归档，运行 python artifacts/decision_422/original/audit.py。仅依赖 Python 3.11+ 标准库，从两个归档目录生成本页和 receipt.json。若需对新一轮结果执行核对，请复制整个验收目录，在副本中用新输出替换 before/original 和 after/original 对应目录。
