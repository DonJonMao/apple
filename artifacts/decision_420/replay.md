# 离线核验和复现

## 直接看交付

解压后打开 [index.html](index.html)，可按问题切换修前、修后、允许通过的对照、计划和原组。无需启动 HealthZIP。工作台的 [125 对截图](flow/index.html)按案例和步骤切换。原始 JSON 压缩件为 gzip，解压后可按 `review.today_reading`、`review.actions` 查找组 UUID、发生日期、修订与来源事件。睡眠专项直接保存 review 对象。

安装 Python 3.11 或以上后，在本目录使用标准库离线核验。不要用 `python -O` 关闭断言。可选参数 `--zip /path/to/HealthZIP_419_Replay.zip` 会另验用户原始包及本地基线。

```bash
sha256sum -c SHA256SUMS
python scripts/audit.py
python flow/verify.py
python weekly/check_archive.py
python sleep/verify.py
```

[输入指纹](checks/input.json)记录原 ZIP、4.19 补丁和本地 HEAD 的逐路径核验。原包内的 `verify.py` 只验证原先的现象。[新核查](scripts/audit.py)独立核对本场计划、原组修订、签发文案、界面文字和点击落点。复用 `fresh/paired.py`、`signals/phone.py`、`extras/holdout.py`、`extras/check_ui.py` 四个输入脚本。未经改写的副本已保留在 before 和 after。另两份脚本只扩展界面运行名单。

## 从基线还原

下面命令在已有 HealthZIP Git 仓库根目录执行。使用已配置的项目虚拟环境和本机 Playwright Chromium。归档目录与临时库均为新建，不切换分支，不改原工作树。未携带生产数据库、密钥或完整仓库。若使用离线包，请把 `proof` 改为解压所得的绝对目录。

```bash
set -euo pipefail
root="$PWD"
proof="$root/artifacts/decision_420"
work="$(mktemp -d "$root/.local/replay420-XXXXXXXX")"
echo "$work"
export PATH="$root/.venv/bin:$PATH" TMPDIR="$work/tmp" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
unset PYTHONPATH PYTHONOPTIMIZE PYTEST_ADDOPTS
for key in $(compgen -v | grep '^HEALTHZIP_' || true); do unset "$key"; done
mkdir "$TMPDIR" "$work/base" "$work/current"
git archive 355e8f2f83738563b36279895a7133a9a7c84bf1 -- . ':!artifacts' | tar -xf - -C "$work/base"
git archive 355e8f2f -- artifacts/v14/knowledge artifacts/v171_phase1 artifacts/v171_phase2 | tar -xf - -C "$work/base"
cp -a "$work/base/." "$work/current/"
for dir in base current; do ln -s "$root/.venv" "$work/$dir/.venv"; done
(cd "$work/current" && GIT_CEILING_DIRECTORIES="$work" git apply --whitespace=error "$proof/healthzip-4.20.patch")
export CHROME="$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell"
export LD_LIBRARY_PATH="/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu:${LD_LIBRARY_PATH:-}"
for side in base current; do
  export ROOT="$work/$side" PYTHONPATH="$work/$side/src:$work/$side:$work/$side/tools:$work/$side/tests/training"
  dest="$work/rebuilt-$side"
  bash "$proof/scripts/replay.sh" "$ROOT" "$proof/before" "$dest"
  (cd "$ROOT" && python "$proof/scripts/more_phones.py" "$dest" "$CHROME")
  (cd "$ROOT" && python "$proof/scripts/extra_views.py" "$dest" "$CHROME")
done
```

其他操作系统需指定相应浏览器路径，系统库完备时无需上述本机动态库路径。统一上海时区，11 月 29 日 23:59:59 截止，12 月 5 日 17:00 开场、17:05 自评、17:10 读首卡。每次开新库，核对同输入的可读事实和记录绑定，不将 UUID 跨库相等当作通过标准。保留基线和生成物，重复执行请使用新的临时目录。

## 实际执行的验证

继续在上一步的 shell 运行。规模测试单独执行，不能与全量分片同时计时。原验收复用了 4.19 规模脚本已生成的两份合成输入副本。这里给出从种子重新生成的方法。

```bash
cd "$work/current"
python "$proof/scripts/verify_projection.py"
ruff check src tests tools app.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
python -m compileall -q src tests tools app.py
python tools/monthly_pytest_shards.py --root "$PWD" --output "$work/full" --workers 12
python tools/decision_replay_419.py generate "$work/reports" --cases ordinary load W02 W05 M01 M06
python tools/decision_replay_419.py training "$work/training"
python tools/pretraining_replay_419.py --output "$work/signed"
python tests/training/pretraining_cases_browser_419.py --chromium "$CHROME" --output "$work/history"
python tests/training/record_navigation_browser.py --chromium "$CHROME" --output "$work/navigation"
python tests/training/pretraining_explanation_browser.py --chromium "$CHROME" --output "$work/controlled"
python tests/training/flow_420_browser.py --output "$work/flow"
python "$proof/followup/run.py" "$work/followup"
mkdir "$work/scale" "$work/source"
cp "$proof"/scale/{*.py,run.sh} "$work/scale/"
python tools/repair_personal_fixture.py --output "$work/source/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$work/source/personal.sqlite3" --output "$work/source/targets.sqlite3"
bash "$work/scale/run.sh" "$work/source"
```

[工作台](flow/README.md)、[周报](weekly/README.md)、[睡眠](sleep/README.md)、[后续回升](followup/README.md)含分项步骤。下列兼容测试需仓库中已有三个历史对象。只读取合成签发及其临时副本。

```bash
for commit in 8be21816 d1210885 355e8f2f; do
  old="$work/old-$commit"
  mkdir "$old"
  git -C "$root" archive "$commit" -- src app.py pyproject.toml .streamlit | tar -xf - -C "$old"
  PYTHONPATH="$old/src:$PWD:$PWD/tools:$PWD/tests/training" python tools/decision_compat_419.py "$work/signed-$commit" "$work/db-$commit"
  python tools/decision_compat_419.py "$work/read-$commit" "$work/db-$commit" --previous "$work/signed-$commit"
done
```

4.20 补丁只包含 [27 个文件](files.md)，不包含离线验收目录。已在独立临时目录正向和反向验证每个文件的 SHA-256。要复核实际分片执行和异常，见 [完整清单](checks/full-02/all-nodeids.json)、[汇总](checks/full-02/summary.json)、[中断轮次](checks/interrupted.json)、[浏览器首次启动错误](checks/nav-launch-full-chrome.txt)及[重试](checks/nav.txt)。
