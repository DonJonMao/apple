# 4.24 离线核查与合成数据重跑

## 1　先看交付，再决定重跑范围

解压到一个新目录，保持全部子目录的相对位置。打开 [对照页](index.html) 与 [报告原文](library.html)。按 [验收表](acceptance_424.csv) 核对问题编号、正常对照及未通过项，另读 [验收结论](acceptance.md)、[独立评审](review.md) 和 [任务书](kit/HealthZIP_424_Codex_Prompt.md)。离线阅读不启动 HealthZIP，不需要模型、账号或个人数据。

下文用 Bash。若收到 ZIP 旁的独立摘要文件，在放有两者的目录按摘要中记录的文件名核对 `sha256sum -c HealthZIP_4.24_delivery.zip.sha256`。再进入解压后**直接包含 index.html 的目录**。这组命令只读归档，不需要项目仓库。使用 Python 3.11+ 和 GNU sha256sum，勿用 `python -O`，部分核查依赖 assert。

```bash
set -euo pipefail
export A="$(pwd -P)" PYTHONDONTWRITEBYTECODE=1
test -f "$A/index.html"
sha256sum --quiet -c SHA256SUMS
(cd kit && sha256sum --quiet -c SHA256SUMS)
python scripts/audit_delivery.py
python kit/check_first_six.py after
python scripts/verify_results.py after
python free/check_e.py
python offline/check_results.py after/offline
python offline/check_results.py after/offline-desktop
python offline/check_h.py
python train/scripts/audit.py train
python apple/verify.py
python apple/verify_questions.py
```

另装 Playwright、匹配的 Chromium 与运行库后可执行离线浏览器检查。每次指定一个不存在的新子目录。浏览原文时比对同一份签发的下载、重开和保存件，重点看图标记、弹层引用及原始行。不同新库的随机身份和输出字节可能不同。

```bash
cd "$A"
python scripts/offline_browser.py "$(mktemp -d)/offline-check"
```

归档校验可以证明文件一致和所查字段满足断言。实际操作覆盖及限制以各分域说明和截图为准。不要在原目录执行 `isolate.py`、`judge.py`、`run.sh`、`old.sh` 或交付生成脚本。它们会写文件。低层日志里的绝对路径是运行时记录。

## 2　重跑所需环境

- 另备含历史对象的本地 Git 仓库。评审产品基线 `401b4e6109a95e2b7bac29284c808e2bfd8a7618`，实际起点 `0c6025235ee4a196c1d85e92aefa04068cc4a53f`，分支 `feat/healthzip-monthly-v3`。两次提交相差 6,245 个 4.23 交付文件。起点的 `artifacts/decision_422` 和 `artifacts/decision_423` 为部分回归提供历史驱动。[起始状态](checks/start.txt) 中已有的文档删除、PDF 等未纳入产品补丁。完整源码和 Git 对象不随本包提供。
- 本轮在 Linux arm64 使用 Python 3.11.7、pytest 9.2.0、ruff 0.17.4、Node 20.19.5、Streamlit 1.67.0、Playwright 1.65.0、Chromium 159.0.8154.6。另需 Git、Bash、GNU date、tar、gcc、中文字体及浏览器所需动态库。使用具备本项目 `ui,dev,research,knowledge-pdf` 依赖和 Playwright 的独立虚拟环境。其余版本参考 lxml 4.9.3、numpy 1.26.4、scipy 1.11.4、plotly 7.1.0、orjson 3.13.0、Pillow 13.0.0、pdfplumber 0.11.10、jsonschema 4.26.0。不要在两个被测副本中运行会生成 egg-info 的安装。
- 显式传入 `CHROME`。部分旧工具另用 Playwright 默认浏览器，需准备匹配版本，切换 HOME 前固定浏览器缓存路径。先在无凭据、仅允许本地回环的隔离环境验证两种启动方式。不要启用真实模型、网络解释或导入自己的数据。本机解释成功路径使用受控回答。Chromium 视口和字号模拟没有覆盖真机、Safari、软键盘或真人试用。
- 临时区须允许执行程序及加载测试用共享库。全量默认 20 个分片，另有并发浏览器和专项。预留两个检出、历史副本、数 GB 分片输出、规模库与浏览器产物的空间。资源不足可在脚本副本中降低 workers、拆批串行并记录差异。计时测试另跑。

## 3　冻结两份源码，隔离待写目录

后续代码块在同一个 Bash 会话顺序执行。先激活专用虚拟环境，再替换下列三处本机绝对路径。`A` 始终是解压原件，`D` 专指临时可写脚本目录，`P` 指带旧交付的基线克隆。重试整轮时重新建立 `R`，单项重试使用另一新目录并保留失败日志。

```bash
set -euo pipefail
export REPO=/absolute/path/to/local/apple
export CHROME=/absolute/path/to/chromium
export PLAYWRIGHT_BROWSERS_PATH=/absolute/path/to/ms-playwright
test -x "$CHROME"
test -x "$VIRTUAL_ENV/bin/python"
test -f "$A/version.json"
umask 077
export R="$(mktemp -d)"
export BASE="$R/base" CANDIDATE="$R/candidate" D="$R/drivers"
export P="$BASE" OLD="$BASE/artifacts/decision_423" K="$A/kit"
export RUN="$R/run" HOME="$R/home" TMPDIR="$R/tmp"
export E="$RUN/HealthZIP_423_Evidence"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset OPENAI_API_KEY ANTHROPIC_API_KEY PYTHONPATH PYTHONOPTIMIZE
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
mkdir -p "$HOME" "$TMPDIR" "$D/compat"
cp -R "$A/scripts" "$D/"
python - <<'PY'
from playwright.sync_api import sync_playwright
import os
with sync_playwright() as p:
    for options in [{}, dict(executable_path=os.environ['CHROME'])]:
        b = p.chromium.launch(**options)
        print(b.version)
        b.close()
PY
export START=0c6025235ee4a196c1d85e92aefa04068cc4a53f
export PATCH="$A/source/HealthZIP_4.24.patch"
for tree in "$BASE" "$CANDIDATE"; do
  git clone --local --no-checkout --no-hardlinks "$REPO" "$tree"
  git -C "$tree" checkout --detach "$START"
  ln -s "$VIRTUAL_ENV" "$tree/.venv"
done
function select_healthzip_tree {
  cd "$1"
  export ROOT="$(pwd -P)"
  export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
  python -c 'import healthzip,pathlib; p=pathlib.Path(healthzip.__file__).resolve(); print(p); assert p.is_relative_to(pathlib.Path.cwd()/"src")'
}
function verify_healthzip_tree {
  python - "$A" "$1" <<'PY'
from pathlib import Path
from tools.monthly_pytest_shards import snapshot
import hashlib,json,sys
root=Path(sys.argv[1])
version=json.loads((root/'version.json').read_text())
patch=root/'source/HealthZIP_4.24.patch'
assert hashlib.sha256(patch.read_bytes()).hexdigest()==version['patch_sha256']
want=json.loads((root/'source'/(sys.argv[2]+'-files.json')).read_text())
have=snapshot(Path.cwd())
print(len(have['files']),have['sha256'])
assert have['files']==want['files'] and have['sha256']==want['sha256']
PY
}
select_healthzip_tree "$BASE"
verify_healthzip_tree starting
select_healthzip_tree "$CANDIDATE"
verify_healthzip_tree starting
git apply --check --whitespace=error "$PATCH"
git apply --whitespace=error "$PATCH"
verify_healthzip_tree final
git apply --reverse --check --whitespace=error "$PATCH"
```

分片工具固定读取根目录下 `.venv/bin/python`。摘要范围为 src、tests、tools、app.py、pyproject.toml 和 .streamlit/config.toml，详见 [起始清单](source/starting-files.json)、[最终清单](source/final-files.json) 与 [逐文件差异](source/files.json)。时间戳不参与内容比较。版本及中间候选关系见 [version.json](version.json)。不要把试跑和最终回归累加。若校验不符，查版本、路径、生成物和实际导入，再继续。反向演练见 [回退边界](rollback.md)。

## 4　原始评审、修前复现及修后对照

`kit/prepare.py` 会核查相邻输入压缩包及内部清单，生成原始归档和两套仅带驱动的目录。`RUN` 必须尚不存在。原始 verify 脚本只验证老现象。前六项断言对归档及修前分别应返回 1 且六项均为 mismatch，对修后应为 0。返回 2、缺截图、未到达末步或驱动异常均须定位，不能按预期失败放行。

```bash
select_healthzip_tree "$BASE"
python "$K/prepare.py" "$RUN"
(cd "$E" && python verify_evidence.py && python reports/verify.py && python apple/verify.py)
function check_healthzip_red {
  local rc=0
  python "$K/check_first_six.py" "$1" >"$2" || rc=$?
  cat "$2"
  test "$rc" = 1
  python - "$2" <<'PY'
import sys,json
data=json.load(open(sys.argv[1]))
assert len(data)==6 and all(x['result']=='mismatch' for x in data)
PY
}
check_healthzip_red "$E" "$R/archive-red.json"
for phase in before after; do
  if [[ $phase == before ]]; then select_healthzip_tree "$BASE"; else select_healthzip_tree "$CANDIDATE"; fi
  dst="$RUN/$phase"
  for name in train423 side423 gear423; do
    python "$dst/train/$name.py" >"$dst/train/$name.log" 2>&1
  done
  cp "$A/$phase/offline/isolate.py" "$dst/offline/"
  if [[ $phase == after ]]; then cp "$A/after/offline/legacy.json" "$dst/offline/"; fi
  python "$dst/offline/isolate.py" >"$dst/offline.log" 2>&1
  python "$A/offline/desktop.py" "$dst/offline" "$dst/offline-desktop"
  python "$dst/offline-desktop/isolate.py" >"$dst/offline-desktop.log" 2>&1
  for view in offline offline-desktop; do
    rc=0
    python "$A/offline/check_results.py" "$dst/$view" >"$dst/$view-check.json" || rc=$?
    cat "$dst/$view-check.json"
    if [[ $phase == before ]]; then test "$rc" = 1; else test "$rc" = 0; fi
  done
  if [[ $phase == before ]]; then
    check_healthzip_red "$dst" "$R/before-red.json"
    bash "$D/scripts/probes.sh" before
    for code in "$dst"/{root,reports}/*.exit; do test "$(cat "$code")" = 0; done
  else
    python "$K/check_first_six.py" "$dst" | tee "$R/after-six.json"
  fi
done
```

离线分支使用随包的分版驱动。新版用旧事件样本触发拒绝，核对旧决定、反馈、同批独立场次和撤销边界。修前四分支的 7 条判断应有 5 条失败、2 条正常对照通过，另见 [H 的差异说明](offline/README.md)。原始报告、问题分析等探针在修前 `probes.sh` 和下节修后 `evidence` 分别运行。查看每个日志尾部和实际页面文字，驱动有可能捕获异常后继续。

## 5　正式流程、签发、原组和正常对照

`matrix.sh` 将每个子命令、日志和退出码写入 `OUT/logs`，实际导入路径在 `loaded.log`。以下两个模式在新建同一输出根下写互补的子目录。不要重复执行同一个模式到同一处。`evidence` 包括原评审的问题、进展、控制和自由训练、组件阅读与正式下载、补充样本和两批 4.22 浏览器检查。`product` 包括 A、B、不同条件和无关变动、D 视觉流程、J 两组、受控解释、留出、长链及 4.19 生成。J 要核对两个视口中当前签发、下载、旧签发重开与原组。

```bash
select_healthzip_tree "$CANDIDATE"
export OUT="$R/matrix"
bash "$D/scripts/matrix.sh" evidence
bash "$D/scripts/matrix.sh" product
python "$D/scripts/generation.py" "$R/elapsed"
python "$A/scripts/menu_ab.py" "$R/menu" A B
python "$A/scripts/menu_d.py" "$R/menu/D"
python "$D/scripts/verify_results.py" "$OUT" | tee "$R/reading-check.json"
bash "$D/scripts/desktop.sh" "$R/desktop"
for code in "$R"/desktop/*.exit; do test "$(cat "$code")" = 0; done
python "$D/scripts/progress_open.py" "$R/proof"
python "$D/scripts/cross/run.py" "$R/cross"
python "$D/scripts/cross/check.py" "$R/cross" | tee "$R/cross-check.json"
```

E、F、G、H 可分批重跑。[E 自由训练](free/README.md) 核对只记实绩、补充条件、换器械、更正与旧签发。[留出](free/holdout/README.md) 独立运行。[训练专项](train/README.md) 含 F 与 G 新旧流程、来源、竞态、窄屏、B 及旧签发。[离线专项](offline/README.md) 包括 H 与额外五个故障或正常分支。所有结果输出在交付外。

```bash
select_healthzip_tree "$CANDIDATE"
python "$A/free/journey.py" "$R/free/E"
python "$A/free/sides.py" "$R/free/sides"
python "$A/free/check_e.py" "$R/free"
python "$A/free/holdout/replay.py" "$R/free-holdout"
bash "$A/train/scripts/replay.sh" "$BASE" "$CANDIDATE" "$R/fg"
python "$A/offline/journey.py" "$R/phone"
python "$A/offline/check_h.py" "$R/phone"
```

C 与 I 依赖修前 I 的合成数据库，须按顺序执行两轮。时钟仅偏移合成测试进程，目标为上海时间 2026-12-14，包含 12–13 日补入资料。原样本、按当前资料读取、当时可见回放、同包权限扩展、体重冲突选择、迁移中断、旧字节、控件和两种回归顺序详见 [Apple 分域说明](apple/README.md)。原 234 项节点清单用基线生成。若复制整篇分域命令，请另开子 Shell，避免覆盖本说明的 `D`、`RUN` 和 `OLD`。

```bash
export SET_APPLE_CLOCK=1
for phase in before after; do
  if [[ $phase == before ]]; then select_healthzip_tree "$BASE"; else select_healthzip_tree "$CANDIDATE"; fi
  rc=0
  bash "$A/apple/base.sh" "$phase" || rc=$?
  if [[ $phase == before ]]; then test "$rc" = 1; else test "$rc" = 0; fi
  bash "$A/apple/desktop.sh" "$phase"
  bash "$A/apple/desktop-c.sh" "$phase"
done
bash "$A/apple/exact.sh"
python "$A/apple/judge.py" "$RUN/after/apple"
python "$A/apple/verify.py" "$RUN"
bash "$A/apple/questions.sh" empty strength weight sleep sdnn combined known
python "$A/apple/verify_questions.py" "$RUN/after/apple/questions"
unset SET_APPLE_CLOCK
```

## 6　全量、顺序和历史兼容

`full` 含全量收集与分片、ruff、Git 空白检查、两份 JS 语法、Node 测试、旧版与当前专项、原离线浏览器、原顺序与调序、单跑和交叉混排。向前核对 [全量汇总](checks/full/summary.json)，还要核查收集、节点覆盖、缺失、重复、异常和源摘要。多次运行相同测试只算一次覆盖，单独保留失败记录。

```bash
select_healthzip_tree "$CANDIDATE"
OUT="$R/regression" bash "$D/scripts/matrix.sh" full
python - "$R/regression/full/summary.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]))
print(s['all_passed'], s.get('coverage'))
assert s['all_passed']
PY
verify_healthzip_tree final
```

历史重开需本地对象 `8be21816 d1210885 355e8f2f fe482581 934172a2 6560095c 401b4e61`，依次对应 4.17 至 4.23。每版先用旧源码签发，隔离保存在 `R/sealed-版本`，候选重开并与该次旧签发对读。每版普通样本、W02、M01 均需比对原文、身份、下载和账本。旧签发应保留旧文字和旧读数。验证新规则请另签发新件。旧包产物由 `old.sh` 写入 `D/compat`，请特别确认 `D` 指向本轮脚本副本。

```bash
select_healthzip_tree "$CANDIDATE"
test "$D" = "$R/drivers"
for id in 8be21816 d1210885 355e8f2f fe482581 934172a2 6560095c 401b4e61; do
  git -C "$P" cat-file -e "$id^{commit}"
done
bash "$D/scripts/old.sh" | tee "$R/issue-old.log"
OUT="$R/history" bash "$D/scripts/matrix.sh" compat
for version in 417 418 419 420 421 422 423; do
  python "$D/scripts/compat_edit.py" "$R" "$D/compat" "$R/edits" "$version"
done
```

## 7　规模、降级与结束核查

在其余并发任务结束后进行，使用新生成的两年普通库及多目标库。输入生成脚本仅接受本轮新路径。每种库各测周和月，每批 31 份签发，历史入口交替打开不同身份。首次单列，后 30 次升序第 29 项为热读 p95。首次上限 3 秒，热读 p95 上限 1 秒。计时至页面空闲且正确签发可见，下载另计并逐字节比对，共 124 次。系统缓存没有强制清空。另测禁用浏览器解压能力后的文字回退与下载。

```bash
mkdir "$R/scale" "$R/source"
cp "$A"/scale/{*.py,run.sh} "$R/scale/"
select_healthzip_tree "$BASE"
python tools/repair_personal_fixture.py --output "$R/source/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$R/source/personal.sqlite3" --output "$R/source/targets.sqlite3"
select_healthzip_tree "$CANDIDATE"
PYTHON="$(command -v python)" bash "$R/scale/run.sh" "$R/source" | tee "$R/scale-run.log"
scale_work="$(sed -n '1s/^Temporary work directory //p' "$R/scale-run.log")"
test -n "$scale_work"
test -f "$scale_work/month/targets.db"
python "$D/scripts/no_decode.py" "$scale_work/month/targets.db" "$R/fallback"
verify_healthzip_tree final
```

最后按 [验收表](acceptance_424.csv) 逐条记录输入、触发点、实际渲染、服务读回和正常对照。保留加载路径、版本、退出码、时间、失败与未验证项。检查生成的新报告与重开件时使用同库同签发身份。若本地缺历史对象、字体、浏览器能力或无法完成某步，单列该项和错误日志，不套用归档的通过结果。保留新输出至复核结束，勿用原始归档、旧交付或个人工作区作为清理目标。
