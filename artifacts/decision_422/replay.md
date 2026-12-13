# 离线核对、复现与回滚

[并排阅读](index.html) · [验收](acceptance.md) · [63 个文件](files.md) · [补丁与逐文件摘要](checks/files.json) · [根任务书](reference/HealthZIP_422_Decision_Prompt.md)

## 只看结果

完整解压后打开 HealthZIP_4.22/index.html。图形、来源、对照与操作实录均可在本地查看。签发件、下载和回执放在 artifacts/decision_422。reference 内的交互稿仅为给定设计参考。ZIP 附 63 个变动文件的最终版本和补丁，重建产品需基线仓库、测试依赖以及浏览器。没有打包 Git 数据、依赖缓存或数据库。

在 ZIP 解压根目录 HealthZIP_4.22 或本次仓库根目录运行。只做摘要和业务数据核对可仅用 Python 3.11 标准库。第二条浏览器命令需要 Playwright 和 Chromium，可预设 CHROME 指向本机可执行文件。浏览器脚本禁止外网并将结果写到临时目录。

~~~bash
proof="$PWD/artifacts/decision_422"
python -B "$proof/scripts/audit.py" --manifest
python -B "$proof/scripts/offline.py" "$(mktemp -d)/offline.json"
~~~

[业务数据核对](checks/audit.json)包括同案输入、读到的 UUID 与修订、保存值、图形、签发与下载、兼容和历史耗时。[离线浏览器回执](checks/offline.json)覆盖明暗和尺寸切换、四个优先对照、八步记录、证据弹层与本地链接。manifest.sha256 校验验收目录中除清单自身以外的文件。代码和补丁另由 checks/files.json 校验。执行会重建 HTML 或 JSON 的模块脚本时，请用副本保存新结果。

## 在临时目录还原修前和修后

本次开发与实测基线为 feat/healthzip-monthly-v3 的 934172a2fbc823f871e1e8847df6f011044d82b1。下列 Bash 命令从持有基线对象和开发环境的仓库根目录开始，使用独立副本和临时数据库。如果交付目录单独存放，请将 proof 改为其绝对路径。实测 Python 3.11.7、Node 20.19.5、Ruff 0.17.4、Playwright Chromium 159.0.8154.6。安装相应浏览器运行库后设置 CHROME。避免使用带真实数据库或模型配置的 shell。

~~~bash
set -euo pipefail
repo="$PWD"
proof="$repo/artifacts/decision_422"
work="$(mktemp -d)"
base=934172a2fbc823f871e1e8847df6f011044d82b1
export PATH="$repo/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for key in $(compgen -A variable HEALTHZIP_ || true); do unset "$key"; done
export CHROME="${CHROME:-$(python -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p: print(p.chromium.executable_path)')}"
test -x "$CHROME"
mkdir "$work/tmp"
export TMPDIR="$work/tmp" BASE="$work/base" ROOT="$work/revised"
for dir in "$BASE" "$ROOT"; do
  mkdir "$dir"
  git archive "$base" -- . ':!artifacts' | tar -xf - -C "$dir"
  git archive "$base" artifacts/v14/knowledge artifacts/v171_phase1 artifacts/v171_phase2 \
      artifacts/decision_421/reports/replay.py artifacts/decision_421/options/replay.py | tar -xf - -C "$dir"
  ln -s "$repo/.venv" "$dir/.venv"
done
cd "$ROOT"
export GIT_CEILING_DIRECTORIES="$work"
git apply --whitespace=error --check "$proof/healthzip-4.22.patch"
git apply --whitespace=error "$proof/healthzip-4.22.patch"
export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
python -m zipfile -e "$proof/reference/HealthZIP_421_Replay.zip" "$work/kit"
export INPUT="$work/kit/HZ421"
(cd "$INPUT" && python verify.py)
~~~

旧 verify.py 含复现缺陷的相等断言，只核对内包既有材料。各库独立签发，不跨运行比较 UUID、时钟、签发摘要或截图字节。读取已签件时，在各自库内按组、修订、原始单位与字节核对。全套运行请预留测试库、浏览器和并行分片的临时空间。

## 最小重放与同输入对照

先跑针对问题的集成测试。周报和月报图形、练前、两种保存路径可以分别重跑。生成的每个目录应为新路径。

~~~bash
python -m pytest -q tests/integration/test_{observation_history_422,option_scope_422,pretraining_422,report_graphs_422}.py
python "$proof/scripts/visual.py" "$work/visual"
python tests/training/flow_422_browser.py --output "$work/first"
python tests/training/flow_422_browser.py --output "$work/rest" --second
python tools/decision_replay_421.py "$work/main" --cases A A-wed A-mid
python tools/decision_replay_419.py generate "$work/generation" --cases W02 M01 M06 failure
python artifacts/decision_421/reports/replay.py "$work/timing" before_signature
PYTHONPATH="$BASE/src:$ROOT:$ROOT/tools:$ROOT/tests/training" \
  python tests/training/flow_422_browser.py --baseline --output "$work/before-first"
~~~

重建随包训练史和四个优先对照。原脚本每次在新的目录内输出，位置由终端打印。新版连续确认驱动在入口消失后核对计划和事件，旧驱动留在内包与 options/before。下列脚本只使用本地合成授权。

~~~bash
for dir in "$BASE" "$ROOT"; do
  ROOT="$dir" bash "$INPUT/replay.sh" original
  bash "$proof/history/replay.sh" "$dir" "$INPUT" "$work/$(basename "$dir")-history"
done
python "$proof/history/check.py" "$work/revised-history"
ROOT="$BASE" bash "$INPUT/replay.sh" options
mkdir "$work/options"
cp "$proof/options/after/"*.py "$work/options/"
(cd "$work/options" && python options.py && python ui.py && python refresh.py && python stale.py)
python "$proof/branches/real.py" "$work/branches"
python "$proof/branches/review.py" "$work/branches"
OUT="$work/explanation" READY=1 python "$proof/explanation/success.py"
~~~

修前行为断言可执行 `python "$proof/history/check.py" "$work/base-history"`，预期返回非零。[多周浏览器与共用旧库](history/README.md) · [进阶与拒绝](options/README.md) · [七个输入脚本](original/README.md) · [导航、手选、草稿与锁定](training/README.md) · [缺项与多部位](branches/README.md) · [受控解释](explanation/README.md)。子页示例中的 artifacts/decision_422 请指向交付材料副本。全程使用合成数字和进程内替身。


## 自动化、兼容与规模

在同一 shell 的 revised 目录继续。使用原仓库读取旧 Git 对象，脚本只对新建合成库及其副本签发和下载。先跑回归和全量，再独立测重开。受控解释失败由测试程序注入。

~~~bash
ROOT="$ROOT" bash "$INPUT/replay.sh" tests
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/*.cjs
ruff check --no-cache src tests tools app.py
for rev in 8be21816 d1210885 355e8f2f fe482581 934172a2; do
  mkdir "$work/old-$rev" "$work/signed-$rev"
  git -C "$repo" archive "$rev" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$work/old-$rev"
  PYTHONPATH="$work/old-$rev/src:$PYTHONPATH" python tools/decision_compat_419.py \
    "$work/archive-$rev" "$work/signed-$rev"
  python tools/decision_compat_419.py "$work/reopened-$rev" "$work/signed-$rev" \
    --previous "$work/archive-$rev"
done
(unset PYTHONPATH && python tools/monthly_pytest_shards.py --root "$PWD" --workers 12 --output "$work/full")
mkdir "$work/scale" "$work/source"
cp "$proof"/scale/{*.py,run.sh} "$work/scale/"
python tools/repair_personal_fixture.py --output "$work/source/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$work/source/personal.sqlite3" --output "$work/source/targets.sqlite3"
PYTHON="$(command -v python)" bash "$work/scale/run.sh" "$work/source"
~~~

[普通合成种子说明](scale/personal.json)与[多目标种子说明](scale/targets.json)来自已核实的合成输入。本次实际用其副本，重建时先生成普通库，再派生多目标库。脚本校验 synthetic-personal-two-years-27112026 标识，禁止把该流程指向真实训练库。脚本中的主机路径和临时库名为实测记录，不是解压后的依赖路径。时间受浏览器、硬件和后台负载影响。

scripts 下另存本次 [旧版签发](scripts/old.sh)、[候选重开](scripts/compat.sh)、[冻结代码](scripts/freeze.sh)及[分片执行](scripts/full.sh)的本机脚本。它们依赖原 Git 仓库、ROOT、运行目录 RUN、独立输出目录 PROOF 和 RUN/logs，full.sh 还会读取 RUN/freeze.sh。不要将 PROOF 指到现存验收目录。上面展开的命令适合另建临时副本执行。

## 回滚

仅在上述已应用补丁、相关文件没有其他编辑的临时副本中执行。先核对 [63 个文件摘要](checks/files.json)。若已有新修改，请保留现场另建干净副本。GIT_CEILING_DIRECTORIES 使 Git 不会把嵌在原仓库下的临时目录识别为父仓库的一部分。[实测回执](checks/doc-check.log)含重新展开、逐文件核对、图表测试和反向比较。

~~~bash
cd "$ROOT"
export GIT_CEILING_DIRECTORIES="$work"
git apply --whitespace=error -R --check "$proof/healthzip-4.22.patch"
git apply --whitespace=error -R "$proof/healthzip-4.22.patch"
diff --exclude='__pycache__' --exclude=.pytest_cache -qr "$BASE/src" "$ROOT/src"
~~~

以上只还原代码。历史签发、保存事件、用户确认的计划和实绩均保留。补丁不含已有工作区改动和验收材料。本轮没有提交、推送或部署。
