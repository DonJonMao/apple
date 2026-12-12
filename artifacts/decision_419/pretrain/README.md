# 从上次实绩到本场首组

[离线对照](index.html) · [可校验的原件](verify.py) · [核验日志](logs/verification.log)

## 读者能回答什么

| 走查问题 | 看到的结果 | 原件 |
|---|---|---|
| 哪一组需要关注 | 11 月 25 日平板合计外重 60 kg。首组 10→12 次，后两组 7→6、7→5 次。旧版重复三次待观察。新版在同一卡上保留三组变化，写出要记前序完成量和实际休息。主按钮先记第 1 组，副按钮查看原第 2 个工作组。 | [旧卡](browser-before/diverge/review-390.png) · [新卡](browser-after/diverge/review-390.png) · [原组](browser-after/diverge/history.png) · [落点](browser-after/diverge/record.png) |
| 重点动作排第三，先记哪里 | 上斜每只 20 kg，首组 12→10→8 次。平板、夹胸持平。旧版会聚焦上斜，新版显示先记平板，轮到上斜再核对。进入平板输入框时仍能看到动作名、计划项、工作组位、外部总重和实际单位待确认。 | [首页](browser-after/swapped/review-390.png) · [落点](browser-after/swapped/record.png) · [判定依据](browser-after/swapped/receipt.json) |
| 什么会改变判断 | 只更新首组时显示 8→10 次末次回升，后两组仍列 9→7、8→6。改判条件现在直接显示在按钮下方。下次哪组回升就只更新哪组。补录、原组订正和资格失效分别处理。 | [只更新一组](browser-after/only_first/reading.txt) · [补录](browser-after/backfill/reading.txt) · [订正](browser-after/revised/reading.txt) · [资格失效](browser-after/ineligible/reading.txt) |
| 睡眠说明什么 | 225 分钟显示 3 小时 45 分。此前同源 3 晚中位数 7 小时 30 分，不足以代表常态。自评不疲劳时，先核对完整性并留意热身。480 分钟不能证明恢复充分。缺失、晚到或时间不明时不补零，来源改变时不沿用原参照。 | [225 分钟](after/sleep225.txt) · [480 分钟](after/sleep480.txt) · [缺失](after/sleep_missing.txt) · [晚到](after/sleep_late.txt) · [新来源](after/sleep_other.txt) · [时刻不明](after/sleep_unknown.txt) |
| 未声明部位如何接续 | 原始平板 60 kg，工作组 12、10、8 次均保留。周报可描述记录差，训前另按本场条件核对。休息约定或执行协议未记，会提示先确认。换重到 65 kg 时已有计划另列。没有借助肌肉归属加强比较。 | [周报](browser-after/ordinary/week.md) · [训前](browser-after/ordinary/reading.txt) · [有热身](browser-after/warmup/history.txt) · [无协议](browser-after/no_protocol/reading.txt) · [换重](browser-after/new_load/reading.txt) |

## 证据边界

- 仅使用隔离合成库、模拟业务时钟和正式本地服务。服务回放的 48 对输入逐字节相同，有 96 份训前签发和 64 份周报或月报。六种组位变化分别比较未签周报、已签周报、未标记首组。余下样例覆盖动作方向、身体状态、更新范围及签发先后。两侧在独立临时库中运行，固定请求号可生成相同的回顾 ID，须连同版本、原始回执和摘要哈希核对。
- 另用 Chromium 在 390×844 重建 14 对输入并实际点击查看原组和主记录按钮。主按钮落点按独立计划实例和组 UUID 核对，旧版 9 次偏离预期，新版 0 次。两侧的只读导航均未改变计划、实际值或签发。此处 14 对与其他验收矩阵有重叠，不能汇总成独立人数。另有 [9 组工作台回归](readers/receipt.json)，含 320 宽、390 宽、1440 宽、390 宽并放大字体 150%、录入与锁定。
- 受控核验使用进程内桩。旧版手动刷新使桩调用累计两次，新版保持一次且复用签发。迟到说明不能覆盖已锁定记录。检查 [旧版所在轮次](controlled/receipt-before418.json) 的 before418 和 [新版最终轮次](controlled/receipt.json) 的 attached、locked。真实模型请求 0 次，没有真人或真机结论。
- 签发 JSON 压缩件保留合成路径和原始 UTF-8 内容。周报、月报的 JSON 为签发账本清单，Markdown 为原文。服务 .txt 按签发字段导出，含折叠理由。浏览器 reading.txt 按实际页面顺序采集，why.txt 保存展开后的理由。两条路径独立建库，报告 ID 可不同。
- 实际复读发现，默认字号下换序样例的改判句下沿约为 843 px，接近 844 px 视口底部。长动作名或大字号可能需要继续滚动。设置不明时字符“单位未知”容易让人犹豫，应查看同组计划并据实选单位。尚未测真人首答、找依据耗时、误点频率或持续使用效果。

## 失败、修正和复跑

第一批 [原版失败](logs/red-01.log) 有 22 个断言未通过。其中包括原版缺少新的签发字段。普通训练和刷新、时钟与早期高点、休息条件、签发时间边界分别保留在 [第二批](logs/red-02.log)、[第三批](logs/red-03.log)、[第四批](logs/red-04.log)、[时钟回归](logs/red-05.log)。早期测试使用的会话已在报告发布前开场，后来改成新建一场训练，并保留开场前、同时、开场后和截止边界的断言。最终 [50 个专项断言](logs/green-10.log) 与 [Ruff](logs/ruff.log) 通过。

浏览器默认寻找缺失的 1254 可执行文件，[首次失败](logs/controlled-01.log) 和 [续跑失败](logs/after-browser-06.log) 均保留。显式指定本机 1255 后运行成功。另一次并发启动串到另一个合成实例，[超时](logs/controlled-03.log) 与 [现场截图](logs/controlled-03-error.png) 单列，结果未用作验收。修正端口占用后重新核验。中断前未完成的 after-04、after-browser-05、controlled-05、readers-03、green-09 仅保留日志。最终结果见 [服务](logs/after-06.log)、[手机](logs/after-browser-07.log)、[受控](logs/controlled-07.log)、[多视口](logs/readers-07.log)。日志只隐去了本机工作路径。

## 离线复现

在已应用补丁的仓库根目录，用现有 Python 环境和 Chromium 执行。下例仅从基准提交导出源码，不改工作区和索引。先确保本地具备浏览器所需动态库。基线脚本允许记录旧行为偏差，候选版会在发现偏差时退出。

```bash
set -eu
root="$PWD"
mkdir -p .local
out="$(mktemp -d "$root/.local/replay-training-419-XXXXXX")"
mkdir -p "$out/base" "$out/tmp"
git archive d1210885 -- src app.py .streamlit pyproject.toml | tar -xf - -C "$out/base"
export PATH="$root/.venv/bin:$PATH" TMPDIR="$out/tmp" PYTHONPATH="$root/src:$root:$root/tools"
for key in $(compgen -v | grep '^HEALTHZIP_'); do unset "$key"; done
chromium="$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell"
PYTHONPATH="$out/base/src:$root:$root/tools" python tools/pretraining_replay_419.py --output "$out/before"
python tools/pretraining_replay_419.py --output "$out/after"
PYTHONPATH="$out/base/src:$root:$root/tools" python tests/training/pretraining_cases_browser_419.py --checkout "$out/base" --baseline --output "$out/browser-before" --chromium "$chromium"
python tests/training/pretraining_cases_browser_419.py --output "$out/browser-after" --chromium "$chromium"
python tests/training/pretraining_explanation_browser.py --output "$out/control" --handoff-baseline "$out/base" --chromium "$chromium"
python tests/training/training_reader_browser.py --output "$out/readers" --chromium "$chromium"
python -m pytest -q tests/integration/test_pretraining_reading_419.py tests/integration/test_observation_publication_visibility.py
```

只核查随附工件时，可直接运行本目录的 `python verify.py`。脚本只用标准库，核对原始签发、输入、定位、受控记录及回归结论。
