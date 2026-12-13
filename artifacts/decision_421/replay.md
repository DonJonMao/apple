# 在独立工作目录重放

分支 `feat/healthzip-monthly-v3`。4.20 基线 `fe4825816a46fd01ffdaa643094e34c6ca04ae98`。本轮没有提交、推送或部署。仓库无本任务所称的 HealthZIP_420_Replay.zip。原 28 例使用本仓库 `artifacts/decision_420/after` 存档及与之逐字相同的 4 个输入脚本，已在 [legacy_420](legacy_420/fresh/paired.py) 留下核对所需副本。新增的多组、余力和其他独立样例按任务书重建。没有使用 4.19 的回放包，不推断缺包的 UUID、原截图或单例对应关系。

## 仅核验离线材料

解压 ZIP 后打开根目录 `index.html`。进入 `artifacts/decision_421` 执行以下命令。校验文件记录的是交付时的版本，先核对再运行会更新 HTML 的核验脚本。所有 ID 来自独立签发，不能跨数据库拼接。

```bash
sha256sum --quiet -c manifest.sha256
python scripts/audit28.py
python scripts/audit39.py
python scripts/site.py
```

## 复现候选与旧版

在有基线对象、项目 Python 环境、Playwright Chromium 及其系统依赖的仓库根目录使用 Bash。下面的工作目录新建于临时路径，基线和候选分别展开，现有分支和工作区保持不变。ZIP 单独解压时将 proof 指向其绝对路径。原验收是同一基线下的只读归档及未提交工作树，下面通过已验过双向还原的补丁复现。

```bash
set -euo pipefail
repo=$PWD
proof="$repo/artifacts/decision_421"
work=$(mktemp -d)
export PATH="$repo/.venv/bin:$PATH" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
while read -r name; do unset "$name"; done < <(compgen -A variable HEALTHZIP_ || true)
export CHROME="${CHROME:-$(python -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p: print(p.chromium.executable_path)')}"
start=fe4825816a46fd01ffdaa643094e34c6ca04ae98
for side in base revised; do
  mkdir "$work/$side"
  git archive "$start" -- . ':!artifacts' | tar -xf - -C "$work/$side"
  git archive "$start" artifacts/v14/knowledge artifacts/v171_phase1 artifacts/v171_phase2 | tar -xf - -C "$work/$side"
  ln -s "$repo/.venv" "$work/$side/.venv"
done
cd "$work/revised"
git apply --check "$proof/healthzip-4.21.patch"
git apply "$proof/healthzip-4.21.patch"
for side in base revised; do
  checkout="$work/$side"
  export PYTHONPATH="$checkout/src:$work/revised:$work/revised/tools:$work/revised/tests/training"
  bash "$proof/scripts/replay28.sh" "$checkout" "$work/$side-original" "$proof/legacy_420"
  python tools/decision_replay_421.py "$work/$side-new"
done
```

新增 39 组由真实训练服务写入隔离 SQLite，正式工作台打开时调用本地签发，时钟按上海时区推进。工具读取实际签发、原组和焦点，并保留每例的 `receipt.json`。A 点击后只在服务层明确保存第 1 组，再生成周报及下一次练前。工作台端完整保存见[单独流程](flow/README.md)。正式工作台的浏览器另有[可选进阶](options/README.md)和[周月专项](reports/README.md)，均使用其各自的隔离库和重放命令。旧签发与 HTML 核对的脚本只对本次保留的合成数据成立。

## 自动测试、旧版兼容及性能

在同一 shell 中继续。下方解释响应只用进程内测试替身，不接入模型网络服务。全量测试完整记录每个节点的发现、启动、结果和退出码。正式测试的临时文件与 Python 环境独立于验收材料。仅计历史重开，生成耗时留作观测。性能与全量测试错开执行。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python -m pytest -q tests/integration/test_{training_decision_421,reports_421,review_options_421}.py
ruff check src tests tools app.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
python tests/training/pretraining_explanation_browser.py --chromium "$CHROME" --output "$work/controlled"
python tests/training/record_navigation_browser.py --chromium "$CHROME" --output "$work/navigation" --cases manual draft warmup after-warmup in-progress later-started skip duplicate double
python tools/decision_replay_419.py history "$work/regression" --cases W02 M01 M06
python tools/decision_replay_419.py generate "$work/generation" --cases W02 M01 M06 failure
for rev in 8be21816 d1210885 355e8f2f fe482581; do
  mkdir -p "$work/$rev" "$work/signed-$rev"
  git -C "$repo" archive "$rev" src app.py pyproject.toml .streamlit | tar -xf - -C "$work/$rev"
  PYTHONPATH="$work/$rev/src:$PYTHONPATH" python tools/decision_compat_419.py "$work/old-$rev" "$work/signed-$rev"
  python tools/decision_compat_419.py "$work/reopened-$rev" "$work/signed-$rev" --previous "$work/old-$rev"
done
unset PYTHONPATH
python tools/monthly_pytest_shards.py --root "$PWD" --workers 12 --output "$work/full"
mkdir "$work/scale" "$work/source" "$work/tmp"
export TMPDIR="$work/tmp" PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
cp "$proof"/scale/{*.py,run.sh} "$work/scale/"
python tools/repair_personal_fixture.py --output "$work/source/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$work/source/personal.sqlite3" --output "$work/source/targets.sqlite3"
bash "$work/scale/run.sh" "$work/source"
```

本轮规模输入复用了已核实为合成的两份种子库副本。输入说明见[普通记录](scale/synthetic-personal.json)及[多目标记录](scale/synthetic-targets.json)。重建环境中浏览器版本、时钟、随机身份和硬件均可能影响图片、摘要散列和时间。不要将新测结果和旧验收包交叉覆盖。

## 回滚

仅在已应用本补丁、且相关文件没有后续编辑的副本中执行。先核对[文件哈希](checks/files.json)，检查失败时保留现场。代码回退不会回写数据库或撤销训练者主动保存的计划和实绩。交付材料可以单独移出目录保存。

```bash
git apply -R --check "$proof/healthzip-4.21.patch"
git apply -R "$proof/healthzip-4.21.patch"
```
