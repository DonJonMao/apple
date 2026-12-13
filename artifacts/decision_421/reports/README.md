# 周报与月报的签发、阅读和来源

打开 [15 组离线对照](index.html)。每例先列独立预期，再并排显示两版签发正文。原组链接来自修后在正式工作台实际点开的结果。页面不加载外部脚本、样式或图片。

## 从用户视角复核

1. [先看周报和月报](index.html#main)。两项卧推相对上次各少 2 次，周内只记一场。上周同期的参照场数和中位数在展开详情内。[周三](index.html#wednesday)只有 1 场参照，差 4 次。周日有 2 场，差 3 次。两项动作不因参照场数变动而改写末次差异。
2. [月中先签周报](index.html#midweek)。此前周报使月报开头只剩跟进，现在月初 8 次、16 日高点 12 次及后两场 10、8 次都能读到。11 月 10 日练前睡眠 405 分钟，平板从 9 次增至 10 次。已在「看配对」中切换到[当日的原组](after-ui/midweek/counterexample.png)并核对修订与时间。对比[无周报](index.html#none)，前者仅多出跟进说明。
3. [只练平板](index.html#partial)时，点上斜的待查句能回到 11 月 25 日第 1 组。对照[另一人保存了上斜](index.html#rise)，该入口定位 12 月 5 日新组。再对照[新组实际休息手填 185 秒](index.html#rest_changed)，两次训练都保留 8→10 次，后者不直接更新原条件下的判断。
4. [晚补旧记录](index.html#late)、[补录早于基准](index.html#before_anchor)、[训练在截止后且签发前](index.html#before_signature)均只补充历史。最后一例要区分本周发生和签发后执行，12 月 1 日有训练，不能用它证明 12 月 2 日签发的问题已得到回答。
5. [背部对照](index.html#back)将动作和时间分开验证。三场倒序会让下一步从高位下拉改为划船。插入一次独立平板训练，月报增加这次单场记录，背部判断保持原样。

## 范围和限制

- 这组专项覆盖 15 条合成历史。服务调用每版产生 28 份签发，均在后续签发后重开核对下载正文。浏览器按相同业务参数重新建立 15 个库，查看各例最后一份报告，每版 15 次下载逐字节一致。独立运行的组 UUID、签发 ID 可能不同。脚本核对服务摘要和浏览器摘要逐字段一致。其余工作台与状态样例见上级目录，不能把有重合的样例相加作独立用户数。
- 浏览器每版覆盖 15 张 390×844 首屏，另对换重后上斜待查、月中周报后月报两例分别核对 1440×900、320×844、320 宽 150% 字号，每版 21 个版面。实测没有横向溢出。新版 15 例的结论、行动及安全条件在 390 首屏可见。月中签发和上斜已回升两例的最后一行改判条件需轻微纵向滚动，窄屏与大字号也允许滚动。未靠缩字号截断内容。15 例修后逐一用键盘进入原组，核对 UUID、组号、日期、修订及实际值。修前未逐例点击原组。
- 仅本机无头 Chromium、临时 SQLite 和本地事实路径。未使用私人训练记录、真实模型、真人盲读、实体移动设备或受控模型回答。实际可读性判断来自合成场景的产品审阅，不能说明训练有效性。
- [修前针对首屏的失败](baseline.log)、[迟到边界未修时](late-baseline.log)及[首组范围歧义](first-group-red.log)保留问题证据。按实际开发阶段分别跑过 [226 项周月定向](targeted.log)、[50 项历史与迟到复核](late-recheck.log)和[单组范围复核](first-group-green.log)。分母存在交集。后续修正只填首组时同动作其他组仍待查的指称，专项 15 条历史均不包含「同一动作多组、仅首组有新记录」的组合。该组合的工作台证据见上级的 flow 目录，最终回归采用上级全量记录。

## 文件和复现

- `before` 与 `after` 保存每例的输入、数据库中原样读取的签发载荷、展开后冻结摘要和 Markdown。压缩的签发载荷可能包含冻结对象索引，离线直接看同名 `.summary.json.gz` 或 `.md`。此处未打包完整 SQLite。
- `before-ui` 与 `after-ui` 为独立浏览器执行。各例的 `receipt.json` 保存签发 ID、几何信息、下载 SHA-256 和数据库核对结果。修后还包含实际定位的原组。对照相应目录的 `input.json.gz`、`summary.json.gz`、`download.md`、PNG 和屏幕文字。
- 从仓库根目录启动，使用已装项目依赖及 Playwright Chromium 的 Python 环境。脚本为每例新建临时数据库，输出使用全新目录。修前使用 Git 归档的产品代码，两个版本均使用当前重建夹具与本地脚本。

```bash
set -eu
root="$PWD"
scratch="$(mktemp -d)"
proof="$root/artifacts/decision_421/reports"
mkdir "$scratch/420"
git archive fe4825816a46fd01ffdaa643094e34c6ca04ae98 -- src app.py pyproject.toml .streamlit | tar -x -C "$scratch/420"
for stage in before after
do
    checkout="$root"
    if test "$stage" = before
    then
        checkout="$scratch/420"
    fi
    export PYTHONPATH="$checkout/src:$root:$root/tools:$root/tests/training"
    python "$proof/replay.py" "$scratch/$stage"
    python "$proof/browser.py" "$scratch/$stage-ui"
done
export PYTHONPATH="$root/src:$root:$root/tools:$root/tests/training"
python -m pytest -q --tb=short tests/integration/test_reports_421.py
cp "$proof/compare.py" "$scratch/"
python "$scratch/compare.py"
```

`compare.py` 生成本地对照页并核对相应文件。页面末尾的说明与阶段日志链接指向本次交付中的同名文件，如重新生成至空目录，可从交付目录一并复制。
