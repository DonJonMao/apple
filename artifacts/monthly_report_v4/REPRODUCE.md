# 离线复现与校验

从仓库根目录操作，使用项目开发与 UI 依赖、Python 3.11 或兼容环境、Playwright Chromium 和相应系统运行库。本次使用 Python 3.11.7、Chromium 159.0.8154.6 和 Node 20.19.5。以下所有生成路径指向新临时目录。不要用正式数据库做演示。读包检查只需要 Python 标准库。

## 先检查收到的交付

解压后进入含 index.html 的目录。保留目录结构，可断网打开对照页。复核脚本只读取已交付材料。

```bash
sha256sum --check --quiet SHA256SUMS
python scripts/verify_delivery.py > /tmp/healthzip-delivery-verified.json
cmp validation.json /tmp/healthzip-delivery-verified.json
python review/review.py browser/after-verified reports/after /tmp/healthzip-reviewed.json
cmp review/review-verified.json /tmp/healthzip-reviewed.json
```

对照页用原始 PNG 和 Markdown 下载文件。查看某一组的逐条原始证据，在对应的 `browser/after-verified/<情境>/receipt.json` 中查时间、宽度、元素边界、原组及下载 SHA-256。每台设备单独创建隔离库，不能按跨库签发编号要求相等。日志与测试命令中的本机主目录、临时目录和用户名已脱敏。测试回执中路径占位符分别指仓库根目录和独立验证目录。报告与下载正文保留原字节。

## 重建修改和原版

源码已在用户工作区。仅当另有一份干净的 39379cd 副本时，才需解出 `source-diff.zip`，在**副本**根目录用 `git apply --check` 和 `git apply` 依次检查并应用其中的补丁。它只含产品、测试和工具。不要在已有修改的工作区重复应用。归档版校验过正向应用、逐文件 SHA-256 和反向检查。

```bash
export PROOF="$PWD/artifacts/monthly_report_v4"
export TMPROOT="$(mktemp -d)"
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
mkdir "$TMPROOT/base"
git diff --exit-code 9b0b3a0 39379cd -- src tools tests app.py
git archive 39379cd app.py src tests tools .streamlit fixtures pyproject.toml | tar -x -C "$TMPROOT/base"
python "$PROOF/scripts/kit/replay.py" --repo "$TMPROOT/base" --out "$TMPROOT/before"
python tools/monthly_repair_replay.py --kit "$PROOF/scripts/kit" --out "$TMPROOT/after"
python "$PROOF/scripts/combined.py" "$TMPROOT/combined"
```

原始附件重放会成功生成有错误的旧报告。要比较的是两个输出目录中的 `summary.json`、`scope.json`、`timeline.json`、`pretraining.json`、`run1/results/F05.json` 及报告原文。新表解码只在临时脚本副本中适配时间、器械与名称，不修改原包或测试输入。三个新增失败组另见 `tests/red2.log`、`tests/link-red.log` 和 `tests/compact-red.log`，它们记录了中间候选的旧问题。训练专项见 [训练说明](training/training-proof.md)。

## 完整测试

```bash
python -m pytest -q tests/integration/test_monthly_{reading_revision,combined_evidence,semantic_contract,reader_routes,followup_handoff,multibody_scope,irrelevant_body_input}.py
OPENBLAS_NUM_THREADS=1 python tools/monthly_pytest_shards.py --output "$TMPROOT/full" --workers 12
ruff check src app.py tests tools
find src/healthzip/ui -name '*.js' -exec node --check '{}' ';'
git diff --check -- src tests tools app.py
```

检查全量的 `summary.json`、`source-before.json`、`source-after.json`，逐项身份记录在 `worker-*/nodes.json`。仓库快照包含源代码、测试、工具和入口，说明和大型交付证据另用 SHA256SUMS 验证。

## 模型合同与正式页面

以下矩阵程序使用内存测试传输，并拦截套接字连接。默认使用合成方法库。为完全重现本次公开许可资料的选择和字节数，指定已经备妥且具备读取权的离线公开文本目录。包不包含原许可文本、真实配置或账本。测试不向提供商发送请求，不运行真实矩阵执行器。

```bash
python tools/monthly_offline_matrix.py --out "$TMPROOT/synthetic-matrix"
python "$PROOF/model/budget_probe.py" > "$TMPROOT/boundaries.jsonl"
python tools/monthly_reader_browser.py --checkout "$TMPROOT/base" --output "$TMPROOT/browser-before" --keep-baseline "$TMPROOT/old416.sqlite3"
python tools/monthly_reader_browser.py --output "$TMPROOT/browser-after"
python tools/monthly_reader_browser.py --output "$TMPROOT/browser-after" --cases failure
python tools/monthly_reader_browser.py --output "$TMPROOT/legacy416" --cases legacy --legacy "$TMPROOT/old416.sqlite3"
python tests/training/monthly_handoff_browser.py --output "$TMPROOT/pretraining"
```

4.15 兼容性用此前生成的合成冻结库只读复制，配合上一条旧版命令的 `--legacy` 参数使用。该库未随包分发，可独立核对两种尺寸的已交付原文与其固定 SHA-256。历史 2.7.1 首答的重放脚本从仓库原验收工件读取，输出在脚本旁，因此先复制到临时目录。

```bash
if [ -n "$LICENSED_FIXTURE" ]; then
    python tools/monthly_offline_matrix.py --sources "$LICENSED_FIXTURE" --out "$TMPROOT/public-matrix"
    python "$PROOF/scripts/controlled.py" --sources "$LICENSED_FIXTURE" --out "$TMPROOT/controlled-ui"
    cp "$PROOF/scripts/history_replay.py" "$TMPROOT/history_replay.py"
    python "$TMPROOT/history_replay.py" "$LICENSED_FIXTURE"
fi
```

`--ledger` 仅适用于有合成历史授权记录的本地离线矩阵检查，程序只读其摘要。每份真实模型最多一次修复的规则和共享时间预算未变。未来真实矩阵须另有新授权。该交付不预留额度。

## 合成规模与重开

测量时与全量测试分开。下列程序只创建合成库和独立副本。服务生成一次冷样本和 30 次热样本。历史弹层在另起的应用中交替读取两份已签发报告，每次下载校对；第一次单列，其余 30 次取最近秩 p95。

```bash
python tools/repair_personal_fixture.py --output "$TMPROOT/source/personal.sqlite3"
python tools/monthly_report_v3_scale.py --source "$TMPROOT/source/personal.sqlite3" --output "$TMPROOT/source/targets.sqlite3"
python tools/monthly_reader_scale.py --source "$TMPROOT/source" --out "$TMPROOT/scale"
python "$PROOF/scripts/ui-scale.py" "$TMPROOT/scale" "$TMPROOT/reopens"
```

运行浏览器需确保 Chromium 依赖在系统动态库路径中，尤其是 ATK、AT-SPI、GBM、XKB 和音频运行库。本机使用已有运行库目录补齐依赖。页面和截图均来自本地应用，无需连接模型。
