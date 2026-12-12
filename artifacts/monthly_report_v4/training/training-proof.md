# 跨月复核与练前回顾验证

本次只用临时数据库、合成记录和模拟时钟。两个授权路径测试用本地函数截住请求，一旦调用便让测试失败。浏览器只允许访问本机应用。完整真实模型矩阵未执行。

## 可直接核对的证据

- `baseline-tests.log` 和 `after-tests.log` 使用同一份测试。旧代码 27 项失败，2 项通过。原先就通过的正例是仅修次数且资格不变、晚到记录实际发生在上次原组之前。旧代码部分失败源于缺少新字段，具体产品错误另见下列原始输出和截图。
- `before.json` 和 `after.json` 来自修复包原始的 `scripts/check_pretraining.py`。缺休息协议时显示 8→10 的记录差异，保留严格资格限制。完整协议下原计划 60 kg 和改为 65 kg 现在有不同的计划状态。
- 比较 `browser-before/changed-plan-pain-390.png` 与 `browser-06/changed-plan-pain-390.png`。旧版即使记录相关不适仍提示可沿用原计划。新版首屏显示不适限制、平板 8→10、计划从 60 kg 改成 65 kg、上斜待观察。两份 `receipt.json` 的 `set_ids` 一致。旧版从签发记录读取身份，新版另用键盘展开页面上的原组并逐一核对。
- `browser-06/receipt.json` 覆盖换计划伴不适、缺休息协议、明显疲劳、明确正常、未安排、同动作重复实例、无计划、历史第三个工作组但本场只有两个工作组。分别核对 390×844、1440×900、320×844。每种情况刷新后仍为同一份签发，数据库中都只有一条签发记录。每种宽度保留首屏及训练前回顾区域全图。
- `phase3-01/browser-results.json` 是仓库原有工作台浏览器回归。补充回归结果见 `final.log`，与 29 项新测试有重叠，不相加。

## 复现

从工作区根目录启动已经安装开发、界面依赖和 Playwright Chromium 的 Python 环境。以下命令使用临时目录，`PROOF` 指向本说明所在的证据目录。若浏览器不在 Playwright 缓存默认位置，可按脚本参数另传 `--chromium`。

```bash
export BASE="$(mktemp -d)"
export RUN="$(mktemp -d)"
git archive 9b0b3a0 app.py src tests tools .streamlit fixtures pyproject.toml | tar -x -C "$BASE"
cp tests/integration/test_monthly_followup_handoff.py "$RUN/"
(
  cd "$BASE"
  export PYTHONPATH="$BASE/src:$BASE:$BASE/tests/training:$RUN"
  python -m pytest -c "$BASE/pyproject.toml" --rootdir="$BASE" --import-mode=importlib -q --tb=short "$RUN/test_monthly_followup_handoff.py"
)
(
  cd "$BASE"
  export PYTHONPATH="$BASE/src:$BASE:$BASE/tests/training:$RUN"
  python "$PROOF/baseline_screen.py" --output "$RUN/browser-before"
)
export PYTHONPATH="$PWD/src:$PWD"
python -m pytest -q tests/integration/test_monthly_followup_handoff.py
python tests/training/monthly_handoff_browser.py --output "$RUN/browser-after"
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 python tests/training/phase3_session_review_browser.py --output "$RUN/phase3"
```

旧版测试预期返回非零。旧版截图脚本仅用于记录曾经出现的问题，不能用于新版放行。工作台的当前状态取当天且截至签发时已经可见的自报，不代表热身已经正常。较早出现的不适仍依原有安全规则核对。
