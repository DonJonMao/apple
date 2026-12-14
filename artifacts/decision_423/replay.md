# 在隔离环境复验 HealthZIP 4.23

先用浏览器打开同目录的 [index.html](index.html)。静态页只读，原文库保留原始 Markdown 及下载链接。交互回放取自真实签发的图表对象，其余是 Chromium 实际操作截图。要核对签名、原组和文件内容，可在解压目录使用 Python 3.11 标准库执行以下命令。

```bash
python -B scripts/audit_delivery.py
python -B scripts/assert_reading.py after
python -B scripts/assert_reading.py before  # 正确行为在旧版的预期失败，返回 1
sha256sum -c manifest.sha256
```

## 准备独立树

要求本地 Git 已有指定历史，使用已安装项目依赖、pytest、ruff、Node 和 Playwright 的解释器。以下以 Bash 为例，先将当前目录切换到交付证据根。ROOT、BASE、D、R 均用绝对路径。P 需指向本地 Git 仓库。CHROME 指向可用 Chromium。快照基于 6560095c30386640405d8bb02d04144921d7c0a1，未带入原机的删除、PDF 或忽略文件。未运行 git pull、提交、推送、部署。整个流程不需要真实模型。目录中不得放真实用户数据库、许可包索引和凭证。

```bash
set -euo pipefail
export D="$PWD" P=/path/to/apple CHROME=/path/to/chromium
export R="$(mktemp -d)" BASE="" ROOT=""
export BASE="$R/base" ROOT="$R/candidate06"
export HOME="$R/home" TMPDIR="$R/tmp" PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
mkdir -p "$HOME" "$TMPDIR" "$R/logs"
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
unset OPENAI_API_KEY ANTHROPIC_API_KEY
for f in "$BASE" "$ROOT"; do
  git clone --quiet --local --no-checkout "$P" "$f"
  git -C "$f" checkout --detach 6560095c30386640405d8bb02d04144921d7c0a1
done
git -C "$ROOT" apply --check --whitespace=error "$D/source/HealthZIP_4.23.patch"
git -C "$ROOT" apply --whitespace=error "$D/source/HealthZIP_4.23.patch"
export OLD="$BASE/artifacts/decision_422"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
cp -r "$D/scripts/HZ421" "$R/HZ421"
```

实测为临时隔离树，复制当时所有受测产品、测试与工具文件及所需夹具，候选带独立 Git 元数据。完整树可用上面的命令重放。临时磁盘需供分片工作目录、规模副本和截图使用。若浏览器使用指定动态库，先配置运行机器自己的库搜索路径。

## 先复现修前

原附件解包后先在其根运行 SHA256SUMS 校验，进入 evidence 解包目录后另核对其 SHA256SUMS。旧 verify_review.py 用于确认旧证据，结果见 checks/old.json。包内新驱动由原 QA422 中 probe、live 与 inspect_cases 等改编。基线和候选都使用 scripts/assert_reading.py 的相同验收条件。原始时间、受控返回与真实写入分别留在各自的回执。

```bash
(
  cd "$BASE"
  export ROOT="$BASE" PYTHONPATH="$BASE/src:$BASE:$BASE/tools:$BASE/tests/training"
  bash "$D/scripts/reports.sh" "$R/baseline"
  python "$D/scripts/assert_reading.py" "$R/baseline" || test "$?" = 1
  python "$D/scripts/journey.py" "$R/before" A B weight
  python "$D/scripts/visual.py" "$R/oldvisual"
  mkdir "$R/follow06"
  ARCHIVE_FOLLOWUP="$R/follow06/next.sqlite3" python "$D/scripts/journey.py" "$R/follow06/old" A
  python "$D/scripts/sealed_views.py" "$R/follow06"
)
```

基线中 6:45 在弹层显示 405 分钟。修前图没有新版中止入口和选日返回，驱动按实际存在的控件记录，另由独立判据识别失败。受影响与明确无关的动作选择仅新版提供。旧路径的问卷失败证据来自 train/before。

## 复跑最终候选

使用新的输出目录，不往交付原件写。scripts/old.sh 需要本地已有六个历史提交。用 D 的临时副本装它生成的基线签发，下面的命令通过复制脚本和签发材料分离运行目录。完整候选执行命令与返回状态保存在 checks/logs 及 checks/full。

```bash
cd "$ROOT"
mkdir -p "$R/verification"
cp -r "$D/scripts" "$R/verification/"
(
  export D="$R/verification"
  bash "$D/scripts/old.sh"
)
python "$D/scripts/followup.py" "$R/follow06"
python "$D/scripts/remove_sleep.py" "$R/removed06"
bash "$R/verification/scripts/regression.sh"
```

regression.sh 启动全量 20 分片，运行两条工作台、5 个同库流程入口、历史兼容、53 项跟进、受控失败与成功、布局和专项。完整命令见脚本。全量可单独执行 `(unset PYTHONPATH && python tools/monthly_pytest_shards.py --root "$ROOT" --workers 20 --output "$R/full-retry")`。检查实际收集、启动、结束与重复，不合并专项数字。旧 inspect_cases.py 会捕获异常继续运行，所以还要核对全部 13 份原文、8 份下载和回执内 errors。真实复跑中个别驱动失败另开新输出目录重新跑，保留原日志。

训练、动作与状态写入见 [train/README.md](train/README.md)、[中止跟进](train/attempts/README.md) 和 [跨年输入](train/extra-history/README.md)。报告正文下沿、读图和焦点见 [layout/README.md](layout/README.md)。导入、模拟业务日期、实际 SVG 和自由记录见 [nav/README.md](nav/README.md)。每个入口使用隔离临时库。训练许可及受控回答只在夹具作用域中提供。问卷业务时钟和 SQLite 修订可用时间须一起固定，避免把测试回答写到截止之后。

## 四组规模

先结束全量和其他高并发回放。普通库和多目标库均从合成夹具创建。绝不将 source 参数指向已有个人工作区。与本次相同，可先在基线创建合成源库，再在候选运行以下规模脚本。

```bash
mkdir "$R/scale" "$R/source"
cp "$D"/scale/{*.py,run.sh} "$R/scale/"
(
  cd "$BASE"
  export PYTHONPATH="$BASE/src:$BASE:$BASE/tools:$BASE/tests/training"
  python tools/repair_personal_fixture.py --output "$R/source/personal.sqlite3"
  python tools/monthly_report_v3_scale.py --source "$R/source/personal.sqlite3" --output "$R/source/targets.sqlite3"
)
cd "$ROOT"
PYTHON="$(command -v python)" bash "$R/scale/run.sh" "$R/source"
```

每库 31 份新签发，真实历史入口交替重开两份不同 ID，首次单列，其余 30 次升序第 29 个值为热 p95。计时到页面空闲且对应签发身份可见，下载在计时外，逐次检查内容和账本。系统缓存未清空。生成时间只记录。低层回执中的绝对路径均为当时临时目录，不是离线浏览依赖。上一次失败与调优预试另存 checks/interim。勿将重试累加为新样本。
