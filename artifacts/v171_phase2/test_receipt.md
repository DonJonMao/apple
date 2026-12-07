# Phase 2 测试回执

基线 `916ebdea25a8dd1c82ae2856bb172946abf5c426`。所有运行使用隔离源码和临时 SQLite。合成映射只通过临时工作区审核账本创建。pytest 的每组 `--basetemp` 各自独立。回环地址绕过测试环境的 HTTP 代理。

## 专项及相邻回归

最终源码快照中 **409 项通过**。其中本阶段新增四个测试文件共收集并通过 68 项参数化或独立测试。冻结报告完整重建测试验证了元组改为 JSON 数组后的源事实与冻结对象一致。

```bash
NO_PROXY=127.0.0.1,localhost,::1 no_proxy=127.0.0.1,localhost,::1 \
  python -m pytest -q --tb=short \
  tests/integration/test_v171_activity_progress.py \
  tests/integration/test_v171_phase2_performance.py \
  tests/integration/test_v171_training_associations.py \
  tests/training/test_v171_phase2_muscle_exposure.py \
  tests/integration/test_master_report_performance_contract.py \
  tests/integration/test_report_daily_reading_projection.py \
  tests/integration/test_longitudinal_report_reading.py \
  tests/integration/test_v14_anatomy_history.py \
  tests/integration/test_v171_outcome_goals.py \
  tests/training/test_v171_phase1_governance.py \
  tests/science/test_v14_science.py \
  tests/integration/test_workout_workspace.py \
  tests/science/test_contracts_and_strength.py \
  tests/integration/test_analysis_advice_time.py \
  tests/integration/test_daily_advice_contract.py \
  tests/integration/test_final_sleep_zip.py \
  tests/knowledge/test_v171_phase1_source_rights.py \
  tests/training/test_exchange.py
```

## 全量及既有失败

全量先以 `python -m pytest -q --collect-only` 收集全部测试，再以 `python -m pytest -q --tb=short` 按文件分 12 组执行，每组使用单独的源码路径和数据库临时目录。

最终全量执行 **3,012 项**，3,011 项通过，1 项复现既有失败。12 组的逐组计数记录在机器回执。

固定基线单独运行 `python -m pytest -q --tb=short tests/integration/test_import_and_analysis.py`，2 项通过，1 项失败。`test_stream_import_persists_supported_data_and_is_idempotent` 第 27 行断言的历史睡眠夜列表为空。该基线复现与 Phase 1 记录一致。

## 静态核查

`ruff check --no-cache src app.py tests` 与 `git diff --check` 均通过。注册规格镜像按字节比较，CSV 结构和测试链接按实际文件核对。
