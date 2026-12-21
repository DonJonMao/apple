# HealthZIP v1.4

2026-12-21 · [训练冲突、主库恢复与正式月报](docs/healthzip_review_20261221.md)　修订 17 升级前请备份数据库并另存手机待发记录。已归档月份按原件重开，计划、对照期和事后回顾可单独保存。[44 项验收记录](docs/healthzip_acceptance_20261221.csv)

2026-12-15 · [4.25 离线接续、训练限制与报告原组](docs/training_decision_425.md)　升级前先同步或备份旧离线记录并关闭旧页。新版支持跨页接续、运动能量冲突核对和月报逐点查证。

2026-12-13 · [4.22 从上次的问题到今天第一组](docs/training_decision_422.md)　周报可切换上次与同期，月报可按场查证，练前并排看计划与实绩。[离线对照与工作台实录](artifacts/decision_422/index.html)

2026-12-13 · [4.21 从上次的问题到今天第一组](docs/training_decision_421.md) 周报回答上次的关注项有没有新结果，月报保留月中转折与身体反例。练前逐组核对计划、实绩和余力，能查看已有许可的进阶选项。[离线样例](artifacts/decision_421/index.html) · [实际验证](artifacts/decision_421/acceptance.md)

2026-12-12 · [4.20 读完周报，今天第一组怎么记](docs/training_decision_420.md) 将今天的次数范围与可比原组对照。换重时仍能查看另一动作的复核任务。周报与训前保留持平前的变化和自报余力，单晚时长与记录完整性分开说明。可打开[离线前后对照](artifacts/decision_420/index.html)或[逐项验收](artifacts/decision_420/acceptance.md)。

2026-12-12 · [4.19 从周报到当天第一组](docs/training_decision_419.md) 记录本地工作树的变更。周报分清最近一次、周内及上周同期，月报保留组位走势，训前分别提示先记录和重点核对的组。可浏览[合成用户修前修后对照](artifacts/decision_419/index.html)与[逐项验收](artifacts/decision_419/acceptance.md)。

2026-12-12 月报更新：在「复盘」选择月份和可选计划，查看部位相关动作表现、身体背景及后续观察。新增多部位共同变化的复核建议：只有不同肌肉的不同动作、最近记录及同一身体配对支持时才扩大整体安排的关注范围，保留分歧与反例；未知协议、重复归属及后续回升不会沿用旧结论。当前完整回归 **3898 项通过**，原组、下载和旧报告保持冻结。月报生成不再设耗时门槛；按用户决定，完整真实模型矩阵保留未验证状态，未追加调用。行为、样例及验证边界见 [月报 v3](docs/monthly_report_v3.md)。

2026-12-01 修复：睡眠完整性、证据方向、训练间隔与签发时序、完整冻结轨迹目录，以及按动作阅读的周/月报告。逐项旧行为、新行为、真实入口与复测命令见 [R1–R6 验收](docs/repair_20261201_acceptance.md)。固定 21 题知识回放与独立专业审核、人体效度分别报告。

2026-11-30 续项：选择动作后可核对最近两场历史及本次建议签发时的身体记录。周/月报告新增训练前睡眠与同条件原组位次数的描述，点选观察可追到原组、睡眠修订与科学适用性；下载保留同一冻结正文。实现、合成验收与独立审核边界见[续项交付](docs/product_refresh_delivery.md)。

2026-11-30 更新：训练日历中打开任意过去场次，点击「复制到今天」直接创建独立草稿，再修改本次实际组数、重量或次数。已有进行中的训练时，可继续或另开副本。复盘提供固定五栏周报/月报，默认比较近 8 周/6 个月，区分单次波动、逐步变化与持续回落；不需要先选行动或填写执行反馈。旧行动历史和旧报告保留。演示、实际正文、轨迹反例及本轮验证见[训练复制与多期复盘交付](docs/product_refresh_delivery.md)。

HealthZIP 是本地 Apple Health 整理和训练记录工作台：安全读取健康 App 导出的 ZIP，保存至 SQLite，直接记录训练，查看可比表现、身体状态、能量背景和周月复盘。界面使用 Streamlit，另有 CLI、局域网增量接收器和可下载的离线训练记录器。

核心不需要账号或 AI。公开文献与私人健康数据库分开；只有明确开启模型联网解释时，才发送当前结构化证据卡。模型不负责计算重量或补全缺失记录。

当前产品界面采用顶部导航：总览、力量、心率、睡眠、体重、有氧、运动、复盘、设置。手机从顶部菜单切换。总览先看本周/本月事实与同期变化；健康页先显示数值与趋势，原始明细及依据默认折叠。导入、时区与模型授权集中到设置。

力量记录流程为「开始训练 → 添加动作 → 独立选择页点一个动作 → 返回填写重量/次数/RIR → 完成本组」。新动作提供空白组；历史只作参考。输入先保存在本机，服务端回执后才标为已保存；支持草稿恢复、失败同ID重试、更正/删除/撤销。整页动作列表随内容增长，没有训练小滚动窗。

本轮使用独立实现的石墨灰与青绿色界面，实际参考 Lift 的数字/趋势层级与 Liftosaur 的逐组反馈。普通浏览只读，健康事实按相关修订和统一窗口缓存，模型解释独立执行。完整操作、逐项验收、前后截图、性能及环境限制见 [产品体验改版交付](docs/product_redesign/delivery.md)。旧PR #1是历史部分修复，不代表本轮完整验收。

本版修复单位/日期、当前症状候选、历史动作定义、分负荷描述、知识许可/冲突和全历史查询等F01–F13问题。完整wger目录支持中文检索、本地媒体和离线缓存；下一次任务使用用户目标、器械档位、当前事实和核对后的规则，训练结束后仍可反馈。范围与逐项证据见 [v1.4验收](docs/v14_delivery.md)、[目录](docs/v14_catalog.md)、[知识](docs/v14_knowledge.md)。四本未取得教材已退出当前验收；自由问答语义覆盖与专业/真人验证仍按原范围分别记录。AI内容核对不等于独立专家审阅或真人效果验证。

本轮已接入[共用分析核心与长期复核](docs/analysis_core_delivery.md)：更新分析、练前建议、长期趋势和周/月报告复用记录与证据链。所选周期内联合负荷、次数和已记录 RIR 识别未改善，逐次检查训练前背景；合格候选显示策略、个人记录及各数值来源，支持采纳、执行和结束后反馈。描述性复核不冒充统计停滞或个人原因确证。

[逐项验收与操作](docs/analysis_core_acceptance.md) 提供补录续算、独立描述基线、五流程合成案例、T01–T28 与原 77 项用途映射。当前界面与回归结果见[力量工作台验收](docs/strength_workbench_delivery.md)；来源解释与行动权限仍按实际资料和当前条件分别核对。

## 安装与启动

本轮需要 Python 3.11+、Streamlit 1.67+（验收为 Python 3.11 / Streamlit 1.67.0）。macOS / Linux 在仓库根目录运行：

```bash
./healthzip setup
./healthzip start
```

需要手机通过同一可信局域网打开网页时用 `./healthzip start --lan`。停止时按 Ctrl-C。Windows 可用 `py healthzip setup` 和 `py healthzip start`。查看连接配置用 `./healthzip doctor`，本机 token 用 `./healthzip token`。

手动安装开发环境：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[ui,dev,research]'
.venv/bin/streamlit run app.py --server.address 127.0.0.1
```

也可 `uv sync --extra ui --extra dev --extra research`。核心依赖 lxml；UI、统计研究、获准PDF解析分别为 `ui`、`research`、`knowledge-pdf` 可选依赖。没有研究依赖时，观测和记录继续可用，研究模型返回缺项。

## 开始使用

- 健康数据：`./healthzip import /path/to/export.zip` 进行首次回填；后续使用 ZIP、手机导出 JSON/JSONL 或 Health Auto Export 局域网同步。重复文件不会重复计数。
- 训练：打开「力量」页，直接开始训练，添加动作后逐个点选并返回按组记录；已有计划仍保留在次级工具。器械、侧别、幅度和负荷口径可保留未知；可比分析与数值建议继续核对实际确认条件。计划目标与实际记录分开。
- 每组记录实际重量/次数/时长/距离、RIR/RPE、停止原因与质量。上次值带入后仍是草稿，需要点击完成。失败尝试、跳过、修订、撤销和中断续记保留独立状态。
- 断网记录：在力量页下载离线HTML；先联网缓存动作和模板，再打开本地文件。草稿及待同步事件保存在该浏览器，刷新可恢复；联网重试使用稳定事件ID。同重量的两个真实组保留为两组。
- 分析：六个功能页共用77项 MetricResult；数值、单位、截止时间、来源、版本、分母、缺项和区间均可展开。单边30→32.5kg对应两侧配重增加5kg，未知杆重不会补成含杆总重。
- 候选：用户计划、可比记录、实际器械步长及匹配审核依据共同决定是否能给候选。缺少依据时保存缺项；采纳、执行和后续结果另记，不自动改写模板。

日常建议自动读取当前身体、近期同部位训练及最近一次同动作的全部已记录组，不需要指定参考、采纳反馈或先建模板；可自由记录并自动更新下一次历史。具体数字仍须真实计划、可比数据和适用规则许可；需要器械档位的方法另须明确档位单位。专项参考比较继续要求自身结构化协议及执行前指定条件，旧手动反馈可从「历史 / 冲突」读取。详见[日常全组历史设计与验收](docs/daily_training_history.md)。

完整操作、故障恢复和迁移说明见 [中文使用手册](docs/HealthZIP_使用手册.md) / [PDF](output/pdf/HealthZIP_使用手册.pdf)。针对 `0a943b4` 的 R01–R15 与 RAG 修复历史证据见 [审查修复验收表](docs/review_fixes_2026-11-11.md)；本轮证据在 `artifacts/v14/`。

## 常用 CLI

所有私人文件默认放 `.local/`，报告默认放 `reports/`；这些目录不提交。

```bash
python -m healthzip.cli inspect /path/to/export.zip
python -m healthzip.cli --db-path .local/healthzip.sqlite3 import-apple /path/to/export.zip
python -m healthzip.cli --db-path .local/healthzip.sqlite3 import-strength templates/strength_sets_template.csv
python -m healthzip.cli training-import /path/to/training.json --preview
python -m healthzip.cli --db-path .local/healthzip.sqlite3 training-import /path/to/training.json
python -m healthzip.cli --db-path .local/healthzip.sqlite3 training-export-all reports/training.json
python -m healthzip.cli --db-path .local/healthzip.sqlite3 sync-folder .local/phone-sync
python -m healthzip.cli --db-path .local/healthzip.sqlite3 analyze-v13 --output reports/metrics.json
python -m healthzip.cli --db-path .local/healthzip.sqlite3 analyze-v13 --period week --output reports/week.json
python -m healthzip.cli --db-path .local/healthzip.sqlite3 report --output reports/latest.md
python -m healthzip.cli --db-path .local/healthzip.sqlite3 backup .local/backups/healthzip-v3.sqlite3
python -m healthzip.cli restore .local/backups/healthzip-v3.sqlite3 .local/restored.sqlite3
```

周期数据仍默认关闭，需要时给 `import-apple` 加 `--include-cycle`。`analyze-v13 --cutoff-time` 要求带时区的时间，`--context-json` 可提供本地研究协议与用户计划；未知可见时间不能进入历史决策。

## 公开知识与研究评测

```bash
python -m healthzip.knowledge seed
python -m healthzip.knowledge acquire --fulltext
python -m healthzip.knowledge status
python -m healthzip.knowledge query '单边片重与总重有什么区别' --route strength
python -m healthzip.science calibrate --output .local/science-evaluation --seed 1300 --repetitions 300
```

来源受限时逐项记录原因并继续其他来源；索引只接纳实际取得且权限允许的资料。原始字节及私有知识库保存在 `.local/knowledge`，公共获取/审核清单在 `artifacts/knowledge`。种子卡不等于已审核；AI辅助阅读性审核不授予数值候选权限。详见 [知识文档](docs/knowledge_v1.3.md) 和 [科学实现说明](docs/science_v1.3.md)。

当前RAG仍存在明显召回不足；30个可见开发案例与8个固定留出案例分别报告，不据此宣称专业问答已充分验证。统计模拟标记 `simulation_only`，尚无真人时间外效果验证；绝对摄入、个人预测或停滞标签在条件不足时保留不可识别/证据不足。

v1.5增量知识层已经提供指标检索API、分析页入口、结构化PDF接入及可选混合检索/聊天精排。默认仍可使用本地词项检索；资料模型联网和个人结果解释分别授权。当前实现、验证、语料及尚未通过的质量项目见 [v1.5交付状态](docs/v15_delivery.md)，配置与迁移见 [说明](docs/v15_migration.md)。新检索不会授予个人数值候选权限。

## 可选 AI 解释

自行配置 `HEALTHZIP_AI_BASE_URL`、`HEALTHZIP_AI_MODEL` 和 `HEALTHZIP_AI_API_KEY`；没有默认外部端点。CLI 必须加 `ai-explain --allow-network`，UI 在设置中明确授权后，本浏览会话持续复用该授权；可以随时取消。数值、单位、窗口、行动、摘要或限制校验失败，回退本地结构化模板。不要把密钥写入仓库。

## 验证与交付证据

```bash
python -m pytest -q
ruff check src app.py tests
```

真实命令与结果见 [实现状态](IMPLEMENTATION_STATUS.md)、[本次修复验收表](docs/review_fixes_2026-11-11.md) 和 `artifacts/verification`。软件、语料取得、理论审核与科学验证分别列出。仓库内演示与测试使用合成数据；真实健康导出、数据库、个人CSV、日志与报告不提交。
