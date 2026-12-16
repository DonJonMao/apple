# 本地重放

仓库根目录使用现有虚拟环境、中文字体和 Chromium。CHROME 指向本地已有可执行文件。输出只放新的临时合成工作区，不指向日常数据库。不要开启 Python 的 -O 参数。本次复用 4.27 的单项驱动，不运行其中设置网络环境的包装脚本。

```bash
set -e
R="$PWD"
export PATH="$R/.venv/bin:$PATH"
export A="$R/artifacts/decision_428" K="$R/artifacts/decision_427"
D="$(mktemp -d)"
export D HOME="$D/home" TMPDIR="$D/tmp" PYTHONDONTWRITEBYTECODE=1
mkdir "$D/base" "$D/home" "$D/tmp"
git archive afc1a0bf196ec05f834cfec3007a1fb6cb3ae340 | tar -x -C "$D/base"
ln -s "$R/.venv" "$D/base/.venv"
cp tests/training/strength_workbench_browser_check.py "$D/base/tests/training/"
use_healthzip_tree() {
    cd "$1"
    export ROOT="$PWD" PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
}
for phase in before final
do
    use_healthzip_tree "$R"
    if [ "$phase" = before ]; then use_healthzip_tree "$D/base"; fi
    X="$D/$phase"
    mkdir "$X"
    python "$K/input/replay.py" "$X/readings.json"
    python "$K/input/summarize.py" "$X/readings.json" > "$X/summary.json"
    python "$K/issue.py" "$K/input/cases.json" "$X/issued"
    python "$K/web/extra.py" "$X/issued"
    python "$K/follow/compare.py" "$X/follow.json"
    python "$A/qualification.py" "$X/qualification.json"
    if [ "$phase" = final ]; then
        sed 's/working-set-graph-5/working-set-graph-6/g' "$K/validate.py" > "$D/recompute.py"
        python "$D/recompute.py" "$X/issued" "$X/summary.json" "$X/proof.json"
        python "$K/holdouts.py" "$X/held"
    else
        cmp "$X/summary.json" "$K/evidence/new.json"
    fi
    for n in eight five early
    do
        python "$K/follow/quick.py" "$K/input/cases.json" "$X/quick" "$n"
        python "$K/web/browser.py" "$X/quick" "$X/pages" "$n:390:week:menu"
    done
    python "$A/journey.py" "$X" "$X/chain"
    if [ "$phase" = before ]; then
        python "$A/audit.py" "$X" "$X/audit" --before
    else
        python "$A/audit.py" "$X" "$X/audit"
        python "$A/distinct.py" "$X/second.sqlite3" "$X/twofocus"
    fi
done
use_healthzip_tree "$R"
mkdir "$D/evidence"
python "$A/collect.py" "$D/before" "$D/final" "$D/evidence"
```

基线产品取自 Git 归档，浏览器测试启动器使用同一回环就绪探测。4.27 的独立复算程序仅在临时副本将图表版本断言改为 6。次数、组位、各期分母、合计、身份、修订和其他断言原样执行。新签发受随机 UUID、来源和时钟影响，只比较同一次签发与重开的字节。开场、可见、签发与更正时间由合成时钟控制。

## 追加验证

- [独立月报](month/README.md) 的 old 与 new 输出分别对应这里的 D/month/old 和 D/month/after。结合[浏览器矩阵](web/README.md)的命令，选择 P 为本轮 web 目录，另执行 `python "$P/origin.py" "$D/final/quick" "$W/controls" "$D/initial-question"`。报告图表各自签发内核对原组和修订。
- [练前](pre/README.md) 使用 SIGNED_B 指向 D/final/pages，按 [解释交互](explanation/README.md) 在另一个新输出目录重放 3 次本地受控尝试。基线使用 D/before/pages 和基线代码。
- 历史复核只在拥有旧合成归档的本机可重做。ARCH 指向含 hz424 至 hz426 子目录的临时合成根，DB427 为 4.27 的 baseline 合成签发库，SCALE 为既有 personal、targets 两份合成规模库所在目录。禁止替换为私人数据。运行 `python "$K/history.py" archive "$ARCH" "$D/originals.json"`、`python "$K/old_browser.py" "$ARCH" "$D/old-read"` 和 `python "$A/history.py" "$DB427" "$SCALE" "$D/history"`。本轮只保存哈希和度量。原始数据库不随仓库交付。
- 在临时副本执行 `python "$A/build_page.py"` 和 `python "$A/offline.py"` 可重新生成并核查离线页。两者在自身目录写文件。已留存的 HTML 无需运行 Python。

## 回归

```bash
python tools/monthly_pytest_shards.py --workers 23 --output "$D/full"
python -m pytest -q -p no:cacheprovider tests/integration/*42{4,5,6,7,8}*.py tests/integration/test_{reports_421,weekly_counterexamples,monthly_followup_handoff,report_graphs_422,report_graph_interface_423,pretraining_sleep_420,training_decision_421,report_daily_reading_projection}.py
node --test tests/training/*check.cjs
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
ruff check src tests tools app.py artifacts/decision_428
git diff --check afc1a0bf HEAD
```

专项实测按文件运行，最多五个进程。最终全量在规模测量结束后启动。快照覆盖 src、tests、tools 及现有测试工具指定的根文件。验收目录另外做文件哈希。所有大输出放在临时目录。
