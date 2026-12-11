# 私有冻结睡眠快照实现 03

synthetic_only。已在同一计算核心上接入显式私有freeze入口，公共builders和直接_assemble默认保留原隔离；无ContextVar/全局共享。exact原型认证后先完整isolated_copy一次并detach，再仅在内部共享该快照。扩展/深/大图保留原逐行复制。owner覆盖_assemble到publish/save，成功或失败都清理引用，API最终仍返回load_report冻对象。未改算法/版本或原发布、权限、同意guard；本batch未做JSON片段缓存。

目标22条通过（5.82s），其中新增7条覆盖私有只复制一次/不同scope隔离/公开重入/控制stub修改case与episodes/完整payload与MD对照/发布期间生命周期/错误清理/冻结读后隔离。完整payload比较不忽略computed_at，使用相同execution clock。必要邻接77条通过（29.60s）；Ruff和owned diff-check通过。无worker/profile/browser/live模型/性能/微基准。

旧profile04的4.397469670 prof秒只为包含必要扫描工作的宽松包络，忽略新成本，绝非实际可省或15秒承诺。全量及实际测量待根代理统一。

冻结SHA256：

- `src/healthzip/analytics/sleep_strength.py`: `7b428c8f61ee1231d0764b406fc21617d3ae95d614425c1bebc3c6e495ae56a4`
- `src/healthzip/workflows/multi_period.py`: `74f68034888636a1e66d3bf051e442e761d32b1527cd5e2ff0151abc4245e683`
- `src/healthzip/workflows/period_report.py`: `c279bc7f5fe79d35c857167651f3bacd8908e1262d1f74366fc12eb5473c261c`
- `tests/integration/test_report_sleep_freeze_scope.py`: `d000ed958e5ecbfa1d348ea81b12c7d1bb65e8e9b1eda7c3d6693cf1756f7052`
