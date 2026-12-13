# 月内转折、多部位、组位和缺项

[点开 18 个分支](index.html) · [逐例核对结果](summary.json) · [合成输入](cases.py) · [Chromium 驱动](real.py) · [独立核对](review.py)

本页使用 4.22 工作区实际签发服务和正式 Streamlit 历史页。本次共 18 份签发、72 张首屏、63 次证据弹窗和 211 行原组核对，行数包括同一原组在不同入口的重复引用。所有输入来自临时 SQLite、合成训练和上海业务时钟。仅连接本机应用，未调用真实或受控模型，未联系真人。

## 核对范围

|范围|通过数|对读方式|
|---|---|---|
|V02 月报变化|3/3|[上斜换序](index.html#M06)原位置 12 次与新位置 9→8 分开。[平板换重](index.html#load)保留 60→65→60 kg，点换重标记分别打开 21、25 日。点击当日配对时不越过断点。[同日早晚](index.html#same_day_reversal)分别定位 08:03 和 18:03|
|V04 部位与组位|6/6|[胸背错峰](index.html#W06)、[胸背回落而肩部提高](index.html#third_target_counterexample)、[双目标去重](index.html#duplicate_compound)、[高位下拉与划船的周报](index.html#pull_week)和[月报](index.html#pull_month)、[未选部位的后蹲](index.html#squat)|
|V07 缺项与零|9/9|[空库](index.html#W09)、[仅身体](index.html#body)、[仅历史](index.html#W08)、[一组实绩](index.html#W10)、[未选计划](index.html#W02)、[未标部位](index.html#ordinary)、[余力未填](index.html#no_rir)、[余力 0](index.html#zero_rir)、[中止组 0 次](index.html#zero_reps)|

每份包括 390×844、1440×900、320×844 和 320×844 放大到 150% 的 Chromium 视口。整个页面和测量元素无横向溢出，复杂多组、窄屏及大字需要纵向滚动。每个范围的标题、实际工作组、日期、组位、可比资格、实绩、余力和涉及的身体配对按签发投影与原组核对。点击部位后核对本部位身体提示、下一步和改判条件。打开弹窗后复核 UUID、修订与动作实例，Esc 返回触发控件。下载 18/18 逐字节匹配签发原文。阅读前后的签发、分析、训练事件和实绩计数及签发摘要一致。无 console 或 pageerror 错误。

每例 screens/案例名/receipt.json 保留实际报告编号、页面测量、耗时、点击回执和账本。重开从历史链接导航开始，等待 Streamlit 完成渲染并核对首层标题，范围见 [summary.json](summary.json)。此处每份只打开一次，30 次热读、迟到订正、案例 A 及跨周 B 的核对独立统计。本专项不含实体 iPhone、系统读屏、真实输入法或 WebKit。

## 探针与复核

[初次服务探针](probe/service.log)暴露了三处问题。换序、换重的月报原先均无图形断点，0 次中止组阅读文字与空库相同。修复后重建签发，再在真实历史页实点核实。早晚两场曾使用“看当天 1 组”，[初次画面](probe/same-time/same_day_reversal/390.png)与[修后画面](screens/same_day_reversal/390.png)同时保留。

首轮浏览器驱动将服务端 450.0 分钟按字符串与页面 450 分钟比较，导致 W06、W02、M06 和 load 在打开原组后中断，见 [胸背](multiple.log)、[缺项](missing.log)和[月报](changes.log)。修正相同单位的数值格式后，[第二轮](units.log)还在点选月报最后一天后误要求睡眠按钮打开全月。现分别在选日前验证全月、点选后逐次核对所选日的真实配对。保留中间回执 [M06](probe/per-day/M06/receipt.json)和 [load](probe/per-day/load/receipt.json)。[月报重跑](corrected.log)、[部位重跑](scoped.log)及[同日重跑](same-day.log)均已完成。上表只计最终回执，每个样本计一次。

## 复跑

在安装项目依赖和 Playwright 的仓库根目录，CHROME 指向本地 Chromium 可执行文件，使用新输出目录。

```bash
set -eu
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export NO_PROXY=127.0.0.1,localhost
D="$PWD/artifacts/decision_422/branches"
OUT="$(mktemp -d)"
python -B "$D/real.py" "$OUT/screens"
python -B "$D/review.py" "$OUT/screens"
```

仅核对当前材料可执行 `python -B artifacts/decision_422/branches/review.py`。所有离线页面使用相对路径。
