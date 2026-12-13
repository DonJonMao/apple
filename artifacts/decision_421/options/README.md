# 第 1 个工作组能不能进阶

[离线对照与回执](index.html) · [原始输入](after/apply/input.json) · [修前首卡](before/apply/review-390.png) · [修后首卡](after/apply/review-390.png) · [两份计划](after/apply/advice-390.png) · [原组](after/apply/group.png) · [许可详情](after/apply/rule.png) · [采纳后](after/apply/draft.png) · [数据库核对](after/apply/receipt.json)

> 上次 12 次恰到上限（12 月 7 日）。热身正常且状态未变时，按当前计划常规记录即可。
>
> 进阶只看本组已有条件，原计划仍保留。

“杠铃平板卧推第 1 组 · 本组有可选进阶”只在本组有可用许可时出现。点开看到原计划为外部总重 60 kg × 8–12 次、候选为 65 kg × 8 次、两者均要求 RIR 2。上次同一器械的第 1 个工作组确实记录了合计外重 60 kg × 12 次，RIR 2。两端都有 180 秒休息约定，原组实际休息留空。今天没有已完成的热身记录。

## 观察到的行为

|输入|4.20|4.21 的操作与结果|
|---|---|---|
|[无授权](after/unlicensed/review-390.png)|首卡写“暂不可比”|达到上限只作记录。进入[动作建议](after/unlicensed/advice-390.png)没有新负荷和采纳按钮。|
|[单策略](after/apply/review-390.png)|首卡没有入口，进动作建议后再展开依据|“暂不采纳，保留原计划”没有写操作。再次打开后点“确认写入本组计划”，仅目标组计划改到 65 kg × 8 次，实绩仍空。|
|[补录左胸不适](after/pain/expired-390.png)|“训练已开始或回顾已更新”|提示状态记录变化，原按钮消失。[重新核对](after/pain/pain-390.png)后先处理左胸不适，保留如实记录入口。|
|[另一连接改计划](after/plan/expired-390.png)|与补录不适的拒绝文字相同|提示本次计划已修改，保留另一连接设置的下限 10 次，不写旧选项。|
|[两个策略](after/multiple/second-choice.png)|可看到两个选项，原组藏在详情里|双进阶和较高负荷、较低次数给出相同数值，按策略名称展示。点第二项，[回执](after/multiple/receipt.json)中只有第二个候选的采纳。|
|[未填状态](after/unknown/review-390.png)|可查看数值，状态需核对|仍需先核对疲劳、不适和热身反应。只打开和关闭，计划不变。|
|[两个活动会话、热身及同名双器械](after/warmup/review-390.png)|工作组写成[第 2 组](before/warmup/advice-390.png)|先记录第 1 个热身组。[可选进阶](after/warmup/advice-390.png)只对应第 1 项第 1 个工作组。另一器械已跳过，不发生改写。|

七个分支先在浏览器写下 57.5 kg、9 次、RIR 1 的本机草稿。看过建议再返回，所有组、修订和采纳事件均未变。三次明确采纳均只改一组计划。两次跨连接失效均拒绝旧选项，七份草稿仍在。另用原有工作台脚本实际完成一组 45 kg、9 次、RIR 1，覆盖采纳后保存、失效后保存和填表后保存。[4.20 原回执](before-basic/receipt.json)与 [4.21 回执](after-basic/receipt.json)可单独核对。

## 验证边界

- 七组前后对照使用同一批合成 SQLite 备份。每对原始输入的组 UUID、修订、条件与实绩相同，独立签发各自的回顾。前五组的原始训练记录、器械档位和当天自评完全相同。保留实际浏览时刻，记录日期由脚本运行日产生。
- 使用真实训练服务、规则计算、选择器、权限校验、浏览器交互和 SQLite 事务。六个分支的许可由仓库的 synthetic_authority 在隔离目录中建立，仅供软件验收。无许可分支不安装该夹具。没有向产品添加许可，没有伪造可写数值。真实用户是否拥有同一授权、训练效果和安全性都未验证。无模型请求、无人体验、无实体手机。
- 页面详情可见原组、策略、授权依据和版本 0.1.0。该夹具的完整理论编号没有显示在界面，保存在[原签发](after/apply/signed.json.gz)的 actions → groups → options → basis → rules → theory_id。旧版本、失效版本和受限状态不能借此获得采纳按钮。
- 7/7 正式工作台主分支、3/3 既有脚本分支。主分支均核查 390×844。双策略另核查 [1440×900](after/multiple/advice-1440.png)、[320×844](after/multiple/advice-320.png) 和 [390×844 字号 150%](after/multiple/advice-390-150.png)。同一组的多个视口只计一个分支。
- [定向 pytest 70/70](pytest.txt)含另一个动作在真实开始时刻启动后原选项失效的检查。[Node 20/20](node.txt)，[Ruff](ruff.txt)，工作台 JS 语法和本组 Git 差异检查通过。定向测试与全量有重合。

## 复现

在项目 Python 环境中安装已有浏览器测试依赖。下面带入 Chromium 可执行文件路径，指定的临时目录用于两版共享合成输入。使用同一上海自然日内的新目录，按顺序运行。脚本每次签发新的回顾，保留原有验收目录。原有工作台脚本可另外运行 tests/training/training_option_browser.py。

```bash
set -eu
: "${CHROME:?请指定 Chromium 可执行文件}"
root="$PWD"
tmp="$(mktemp -d)"
mkdir -p "$tmp/base"
git archive fe4825816a46fd01ffdaa643094e34c6ca04ae98 | tar -x -C "$tmp/base"
script="$root/artifacts/decision_421/options/replay.py"
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
for phase in before after; do
  tree="$tmp/base"
  flags=()
  if [ "$phase" = after ]; then
    tree="$root"
    flags=(--after)
  fi
  (
    cd "$tree"
    export PYTHONPATH="$tree/src:$tree:$tree/tools:$tree/tests/training"
    python "$script" --seed-dir "$tmp/seed" --output "$tmp/$phase" --chromium "$CHROME" "${flags[@]}"
  )
done
pytest -q tests/integration/test_review_options_421.py tests/integration/test_pretraining_state_418.py tests/integration/test_v171_phase3_workbench_review.py tests/training/test_v171_session_review.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
ruff check src/healthzip/training/{review_option,session_review}.py tests/integration/test_review_options_421.py "$script"
```
