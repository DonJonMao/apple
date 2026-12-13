# 上次到这次，比较的是哪两组？

打开 [签发件与实点截图对照](index.html)。下方每例的周报、月报、练前原话均取自实际服务签发。画面取自真实应用的历史重开。点击图片可查看对应尺寸的原图。

## 三条同库分支

|同一组的记录|4.21|4.22|可打开的证据|
|---|---|---|---|
|每周签发，12 月 19 日未填休息|“已回升，持续回落的判断减弱”|“12 月 12 日到 12 月 19 日，11→9 次，末次少 2 次。对照 11 月 25 日的 8 次，多 1 次。”|[旧首屏](browser-before/fall_after_omit/week/390.png) · [新首屏](browser-after/fall_after_omit/week/390.png) · [最近两组](browser-after/fall_after_omit/week/recent.png) · [旧问题的四组](browser-after/fall_after_omit/week/question.png)|
|同一训练史，跳过 12 月 6、13 日两份周报|“休息待确认，不更新原判断”|“此前 2 场实际休息均为手记 185 秒，本次未填，11 月 25 日原组休息未填，休息待确认，不更新原判断”|[旧周报](browser-before/fall_after_omit_no_intermediate_week/week/download.md) · [新周报](browser-after/fall_after_omit_no_intermediate_week/week/download.md) · [点击结果](browser-after/fall_after_omit_no_intermediate_week/week/question.png)|
|每周签发，12 月三次都记 185 秒|“上斜哑铃卧推先记下实际休息”|“最近 3 场（12 月 5 日至 12 月 19 日）10→11→9 次，末次少 2 次。”“按最近的执行条件看能否回升，与早先原组分开看。”|[旧周报](browser-before/fall_after_gain/week/download.md) · [新周报](browser-after/fall_after_gain/week/download.md) · [月报轨迹](browser-after/fall_after_gain/month/track.png) · [手记对照](browser-after/fall_after_gain/month/question.png)|

第一条和第二条最近相邻、旧题资格和下次行动一致。周报新增数分别为一组和三组，12 月 14 至 20 日实际训练都只有一场。12 月月报截至 20 日，实际覆盖 5 至 19 日。上斜从 10 次到 11 次再回落到 9 次，平板一直 11 次。[月报首屏](browser-after/fall_after_omit/month/390.png)的日期可切换至 [5 日](browser-after/fall_after_omit/month/day-05.png)、[12 日](browser-after/fall_after_omit/month/day-12.png)、[19 日](browser-after/fall_after_omit/month/day-19.png)。对照[原组](browser-after/fall_after_omit/month/raw.json)可见协议 180 秒、时刻推算间隔 260 秒、手记 185 秒或未填分别保存。

短对照中的[上斜回升](index.html#blank)保留“轮到上斜哑铃卧推第 1 组时（最近 8→10 次），看这次回升能否保持，记录实际休息。”[休息及余力同时改变](index.html#rir_and_rest)时，练前明确“再前一次实际休息未填，上次手记 185 秒，休息待确认，自报余力 2→0 次，不更新原判断。”[两端方法不同](index.html#same_value_different_method)时，手记与计时器分别列出。平板换到 [50 kg](index.html#front50) 或 [65 kg](index.html#front65) 仍保留上斜的下一步。

## 材料范围

- 基线为 934172a2fbc823f871e1e8847df6f011044d82b1，候选为同分支工作区。使用独立合成 SQLite 和上海业务时钟，无生产库、真实模型、模拟模型或真人试用。
- [预期](expected.md)与 [check.py](check.py) 独立于原包旧断言。两版各执行原脚本 11 条多周训练史与 14 个短对照。[修前](before/check.log) 36/53，[修后](after/check.log) 53/53。多周每版 11 份 11 月起始周报、27 份 12 月周报、11 份 12 月部分月报和 33 次练前。短对照每版 14 份起始周报、14 份后续周报和 14 次练前。原脚本重开核对上述 77 份周月报正文，并输出后续周月报原件。起始周报参与重开核对，脚本没有单独输出起始正文。
- 两份脚本逐字节相同，业务输入、原组字段和方向由 [audit.py](audit.py) 另行核查。[回执](audit.json)列有两份脚本摘要、各链的新增日期和可单独对照的最近段。服务原脚本每次从空库造数。浏览器加验另外复用同一份 4.21 的 11 月底起始库，分别在原代码和候选代码上按相同输入继续写入和签发。独立运行的新 UUID 和报告 ID 允许不同，原组只在各自签发件内核对。
- Chromium 三条分支 × 周月 × 两版，共 12 份。每份 390×844、1440×900、320×844 及 320×844 放大到 150%，共 48 张首屏。12 份下载与对应签发正文逐字节相同。候选另实点 21 个证据弹窗、展开 57 行原组（含同组多处引用），核对 UUID、组位、实例、修订、实记休息、余力、下载中的原组和 Esc 返回焦点。点击和下载前后签发、分析、训练记录、事件计数和签发摘要不变。每例 browser.json 有首屏几何、重开耗时、点击结果和前后账本。390 宽 B 的完整行动和安全条件要向下滚动。此专项没有做 30 次热读、实体设备、WebKit 或读屏，性能及其他浏览器以总验收为准。
- 新增集成测试 test_observation_history_422.py 覆盖高位下拉、同日早晚倒序录入、无关记录、订正、无效组、条件改变后返回、方法与余力、补录时间等。[隔离基线](red-targeted.log) 13 失败、2 通过。中间阶段 [257 例](first-targeted.log) 有一条原文约束未满足，补回原条件限制语后 [272 例](recheck.log) 通过。[定稿复核](final-targeted.log) 56/56，含首批 15 条新增用例。训练工作台手填方法后，另加“秒表”“手记”“计时器”三条方法名保留用例。[增补修前](chinese-method-red.log) 三种中文均被写成“其他记录方式”，[修后](chinese-method-green.log) 历史专项 18/18。各轮有重叠，不累加。

## 重放

在仓库根目录使用已安装仓库依赖及 Playwright 的 Python。BASE 指向独立的 934172a2 只读代码目录，INPUT 指向原包 HZ421，CHROME 指向本地 Chromium。脚本只向新建临时目录写入合成样本。建议在独立测试终端执行。

```bash
set -eu
ROOT="$PWD"
PROOF="$ROOT/artifacts/decision_422/history"
OUT="$(mktemp -d)"
export PYTHONDONTWRITEBYTECODE=1
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
for stage in before after; do
  checkout="$ROOT"
  flags=()
  if [ "$stage" = before ]; then checkout="$BASE"; flags=(--before); fi
  bash "$PROOF/replay.sh" "$checkout" "$INPUT" "$OUT/$stage"
  (
    cd "$checkout"
    export PYTHONPATH="$checkout/src:$checkout:$checkout/tools:$checkout/tests/training"
    python "$PROOF/browser.py" "$INPUT/chain/longitudinal.py" "$OUT/seed" "$OUT/browser-$stage" "${flags[@]}"
  )
done
cp "$PROOF/audit.py" "$OUT/"
python "$OUT/audit.py"
python "$PROOF/check.py" "$OUT/after"
python -m pytest -q tests/integration/test_observation_history_422.py tests/integration/test_monthly_followup_handoff.py tests/integration/test_reports_421.py
# 基线断言会返回非零，用于核对修前的失败项。
python "$PROOF/check.py" "$OUT/before"
```

只读复核现有回执可执行 `python artifacts/decision_422/history/audit.py`。页面由 `python artifacts/decision_422/history/site.py` 生成，所有链接和图片均使用相对路径。重新生成会覆盖本目录的 index.html。
