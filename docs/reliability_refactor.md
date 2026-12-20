# 唯一电脑主库与离线恢复

## 入口与写入责任

对照 0c84cd5c，schema 5 修订 15。基线 SQL 函数清单见该提交
`tests/integration/test_storage_ownership.py` 的 OWNERS，覆盖批写和动态目标。
保持 CLI、工作台、接收器及下载页，SQLite 事务是共同边界。R 编号对应执行包原始复现。

|入口与保留能力|唯一责任|应退役的决定|回归|
|---|---|---|---|
|设置、CLI、HTTP、备份|Repository、工作区选择、PublicationConnection|按会话回退默认库、缓存过期发布能力|R06、15|
|快捷、模板、自由训练、撤销|TrainingLedger、TrainingService|物理删除、删组释放条件、撤销父裁决|R01、03、05、10|
|当前、历史、练前|TrainingService 与 history|复用父行旧计数、未决组作确定值|R02、13|
|触控页、桌面、离线重发|offline_basis、offline、ledger|客户端猜裁决结果、无依据结案|R01、09、10、13|
|JSON、CSV、旧件与裁决|exchange、exchange_receipts|文件名作身份、按行提前生效|R02、03、07、08、14|
|健康文件、目录、进程调用|incremental、sync_order|用游标证明来源顺序|R04、07|
|Apple ZIP 与子测量|apple_workouts、source_writes|先用可更正时长分割身份|R11|
|周月报告、证据、历史下载|period_report、observation_followup|先选后判前期报告可见性|R12|

## 复现

测试仅用合成记录。在独立副本按执行包 baseline/README 运行，复现用例的断言方向不能作为新版通过条件。
三端脚本依赖的 load_report 需从 healthzip.workflows.period_report 导入。
永久用例运行 `python -m pytest -q tests/reliability`。参考账本只依赖标准库，
意图和期望由测试先构造，结果中的本机自增 ID 仅可用作查询索引。
