# 复现、代码边界和回滚

本轮在 `feat/healthzip-monthly-v3` 工作区执行，HEAD 是 `39379cdf09e58dd7069a54d98abb978f7778c9cb`。相对 `9b0b3a0` 的 180 个文件变化均在验收工件与文档，产品、工具与测试没有代码差异。实际起点是其上未提交的 4.17。旧交付清单中的 47 份代码 SHA-256 均匹配。通过干净的 39379cd 归档和旧补丁，核对了 4.17 的 889 份文件。本轮 60 份差异应用后，907 份文件逐一与当前工作区相符。排除 Python 缓存、包元数据和未涉及的本地目录。没有更改真实索引、重置工作区、推送或覆盖旧交付。

## 已交付材料的独立校验

进入解压后的目录运行。校验文件、签发与下载依赖 Python 标准库和 sha256sum。原始 Markdown 和截图保持字节不变。测试日志、工具回执中的本机用户名和工作区路径已作替换。分片结果中的原路径可能显示为 $REPO、$RUN 或 $HOME。保留首次失败的日志和修后结果。

```bash
sha256sum --quiet --check SHA256SUMS
python scripts/verify_delivery.py > /tmp/hz418-validated.json
cmp validation.json /tmp/hz418-validated.json
python daily/verify.py
python training/verify.py
python postfreeze/verify.py
```

## 代码重建与回滚

代码已在本机用户工作区生效，不需重复应用。两份补丁可用于在仓库另建副本。以下从仓库根目录开始，PROOF 指向本交付目录。请使用当前项目开发依赖，在 Linux 下准备 Python、Node、Playwright 和 Chromium。本机实测版本见 [静态检查](tests/static-final.log)。每次重跑使用新的临时目录。所有业务数据来自合成夹具。

```bash
export PROOF="$PWD/artifacts/weekly_pretraining_418"
export RUN="$(mktemp -d)"
export BASE="$RUN/baseline" NEW="$RUN/candidate"
mkdir "$BASE" "$NEW"
git diff --exit-code 9b0b3a0 39379cd -- src tests tools app.py .streamlit pyproject.toml
git archive 39379cd | tar -x -C "$BASE"
git -C "$BASE" apply --check "$PROOF/healthzip-39379cd-to-4.17.patch"
git -C "$BASE" apply "$PROOF/healthzip-39379cd-to-4.17.patch"
cp -a "$BASE/." "$NEW/"
git -C "$NEW" apply --check "$PROOF/healthzip-4.17-to-4.18.patch"
git -C "$NEW" apply "$PROOF/healthzip-4.17-to-4.18.patch"
git -C "$NEW" apply --check -R "$PROOF/healthzip-4.17-to-4.18.patch"
```

若已有独立的 4.17 快照，只需第二份补丁。可使用 [source.json](source.json) 中每个文件的 before 与 after 对照，空值代表该版本没有此文件。回滚先保留当前源码、签发和数据备份，在副本验证 `git apply --check -R`，再在确认与本版完全匹配的目标副本执行 `git apply -R "$PROOF/healthzip-4.17-to-4.18.patch"`。这会撤销本轮代码，不回滚业务记录，不回写旧签发，不需数据库降级。旧版没有本轮安全检查，回退期间应避免采纳旧候选。保留 4.18 阅读环境打开本轮签发，不承诺 4.17 客户端理解所有新版阅读字段。

## 版本与文件

| 范围 | 新版、兼容点和主要路径，均相对 src/healthzip |
|---|---|
| 周期身份与冻结 | workflows/multi_period.py 使用 calendar-multi-period-1.5，保留 1.4 的物理轨迹身份。workflows/period_report.py 周月签发 joint-period-report-4.18.0，日历单日维持 4.12.0。ui/report_jobs.py、review_page.py 管理范围、任务恢复与权限核对 |
| 周月事实 | analytics/muscle_judgment.py 的 muscle-judgment-facts-1.4.0 纳入缓存依赖。analytics/report_observations.py、weekly_observations.py、cross_target_report.py 使用 report-observations-4 和原有条件判定。workflows/observation_followup.py 重验跨期问题来源和新实绩 |
| 周月阅读 | workflows/report_reading.py、weekly_reading.py、observation_prose.py、report_objects.py、report_catalog.py 生成 observation-reading-4、report-reading-view-6。ui/report_observations.py、phase4_report.py、overview.py 与 assets/theme.css 展示同一签发。无明确部位时保留原阅读路径，已冻结的旧版按原版本显示 |
| 训前签发 | training/session_review.py、session_review_facts.py、session_review_reading.py、review_binding.py 使用 session-pretraining-review-1.5.0、pretraining-reading-1。解释只读绑定同一场次和签发。ui/training_bridge.py、training_workbench.py、strength_component/workbench.js 与 workbench.css 连接状态、工作组与记录入口 |
| 状态与采纳 | state_log.py、science/state.py、training/state_scope.py、current.py、daily_decisions.py、review_option.py、service.py 使用 training-state-scope-1、session-review-action-1.2.0、daily-set-options-1.2.0、current-training-2.2.0。旧问卷按指标读取，新记录保留局部原文与侧别。没有破坏性迁移 |
| 模型 | workflows/muscle_judgment.py、muscle_judgment_reading.py 沿用既有语义发布门禁，签发器 muscle-judgment-issuance-5，提示版本 2.8.0。真实调用、真实修复和额外预算均为零。仅提供内存受控和历史回放的结果 |

## 服务、反例与全量

以下命令在已有 4.18 仓库根目录运行。若使用新副本，先切换到 NEW。确保原仓库的公开合成回放工件仍能按原相对路径访问，旧版夹具使用 BASE。只用独立临时目录，不接入生产库或外部模型。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools"
export OPENBLAS_NUM_THREADS=1
PYTHONPATH="$BASE/src:$PWD:$PWD/tools" python tools/weekly_replay.py "$RUN/before"
python tools/weekly_replay.py "$RUN/after"
python tools/pretraining_replay.py --baseline "$BASE" --output "$RUN/pretraining"
python tools/pretraining_state_replay.py --output "$RUN/state.json"
python tools/monthly_repair_replay.py --kit "$PROOF/scripts/kit" --out "$RUN/monthly"
python tools/monthly_offline_matrix.py --out "$RUN/controlled"
python -m pytest -q tests/integration/test_weekly_{reading,counterexamples}.py tests/integration/test_daily_reading_418.py tests/integration/test_pretraining_state_418.py
python tools/monthly_pytest_shards.py --output "$RUN/full" --workers 12
ruff check src tests tools app.py
node --check src/healthzip/ui/strength_component/workbench.js
node --test tests/training/strength_*check.cjs
git diff --check
```

旧基线重放时测试构造和驱动来自 4.18，应用代码从 BASE/src 导入。W01–W12、仅身体、心率不变、中间换重和三个月报共 18 例。新旧各目录内的 cache.json 包含五种变更。用 [D2 重放](state/README.md) 和 [训前回执](daily/README.md) 复现问卷及同场变化。删除或变更原始输入、压缩时间窗、清除实际缓存均不属于修复方法。热冷对照中仅在第三次独立签发前清理测试进程缓存。

## 浏览器

Chromium 访问独立本机 Streamlit 服务。本机额外系统库通过 LD_LIBRARY_PATH 提供。带计划的历史周用正式日期输入选 11 月 25 日，适用计划为 11 月 30 日。普通浏览器的 W02 截止是上海时间 11 月 29 日 23:59:59，接近周末但仍属部分周。图像与下载须在同库核验，随机 ID 和浏览器栅格化因环境会不同。

```bash
export LD_LIBRARY_PATH="/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu:${LD_LIBRARY_PATH:-}"
python "$PROOF/scripts/check_index.py"
python "$PROOF/scripts/extra_boundaries.py" > "$RUN/year-and-authority.json"
python "$PROOF/compat/compat.py" --before "$BASE" --output "$RUN/compat"
python tools/monthly_reader_browser.py --checkout "$BASE" --cases M01 M04 M06 --output "$RUN/month-old"
python tools/monthly_reader_browser.py --cases M01 M04 M06 --output "$RUN/month-new"
cases=(W01 W02 W03 W04 W05 W06 W07 W08 W09 W10 W11 W12 body flat load)
PYTHONPATH="$BASE/src:$PWD:$PWD/tools" python tools/weekly_browser.py --before --checkout "$BASE" --output "$RUN/old-web" --cases "${cases[@]}"
python tools/weekly_browser.py --output "$RUN/new-web" --cases "${cases[@]}" failure
for n in 4 52
do
  PYTHONPATH="$BASE/src:$PWD:$PWD/tools" python tools/weekly_browser.py --before --checkout "$BASE" --output "$RUN/old-web" --cases W02 --count "$n"
  python tools/weekly_browser.py --output "$RUN/new-web" --cases W02 --count "$n"
done
```

训前浏览器及候选的具体命令在 [工作台](training/README.md)、[补测](postfreeze/README.md) 和 [迟到解释](daily/README.md)，规模库构造和计时在 [规模重放](scale/README.md)。频率、冷值、p95、身份和下载分别核查。脚本中使用的允许脏工作区参数仅为读取当前未提交代码，产品权限仍按原校验。

## 离线语义与受控解释

以下附加命令使用此前已有的本地许可公开测试方法库。交付不含该库的受限文本。普通合成矩阵可独立执行。模型传输均在进程内替换，受控浏览器先验证事实版可下载再返回受控选择，真实模型请求数维持零。历史选择重放按原始回答校验摘要。历史文件来自仓库已有的合成场景，不是本轮调用所得。

```bash
export METHODS=/dev/shm/healthzip-muscle-judgment-run/public-sources
python tools/monthly_offline_matrix.py --out "$RUN/public" --sources "$METHODS"
cp "$PROOF/scripts/history_replay.py" "$RUN/history_replay.py"
python "$RUN/history_replay.py" "$METHODS"
python "$PROOF/scripts/controlled_month.py" --out "$RUN/month-model" --sources "$METHODS"
python "$PROOF/scripts/controlled_week.py" --out "$RUN/week-model" --sources "$METHODS"
python -m pytest -q tests/integration/test_monthly_selection_baselines.py
```

## 独立边界与目录导航

[额外边界](tests/year-and-authority.json) 使用跨年两场实绩。第二场工作组已经完成，场次还未结束，仍按 2 场和 2 个工作组计算。4、8、52 周逐一改变权限、库、周、时区、计划、工作区上下文和范围，合法任务可恢复，全部单项篡改均拒绝。

两类补丁是相邻版本依次应用的差异。除了补丁内的工具和测试，[replay-source](replay-source) 也单独给出本轮新增构造与重放文件以便直接审阅，运行时需配合仓库完整依赖。单独展示的 test_ 文件追加 .txt 后缀，防止收集两次，补丁保留正常文件名。对照页的 [606 个链接与 14 张盲读图片](tests/index-browser.json) 已在 Chromium 离线打开。升与降的旧版首屏原本字节相同，盲读材料对每个呈现任务分别编号。解盲表单独保存在目录外的 blind-key.json。
