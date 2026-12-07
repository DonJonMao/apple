# HealthZIP v1.7.1 Phase 3 交付记录

## 起点与使用路径

在 `feat/healthzip-product-redesign` 的 Phase 2 提交 `4009332d165876d5b3ab30579c7802cdfdd1a2ce` 上增量开发。Phase 0 修订 `bd42148` 和 Phase 1 提交 `916ebde` 均在该分支历史中。

在「力量训练」选择「继续训练」打开草稿，或用已有计划创建训练。整场回顾按计划动作顺序显示本次原计划、合格的上次实际及历史日期。「查看历史组」打开实际记录所引用的日期、原组位和记录 ID。「有历史，条件不同」保留原值与差异。仅当没有可见历史且可判定历史覆盖时显示「首次记录」。保存训练组沿用原工作台流程，回顾生成期间也可以记录。

`ui/training_workbench.py` 在打开草稿时登记整场请求，再交给后台任务。浏览器用 `session_review` 显式刷新，用 `session_review_status` 收取后台状态。`ui/training_bridge.py` 向 `strength_component/workbench.js` 提供整场状态、结果和确认操作。训练中只读冻结结果，旧浏览器发来的单动作签发命令也受同一开练边界约束。原有单动作签发接口、历史和报告入口保持兼容。一个候选只有在用户确认时才经桥接写入原有 `update_set_target` 修订。服务核对有效回顾、计划、动作、组和持久化的候选，再提交目标修订。

## 截止、发布与开练

- 一次入口请求记录一个带时区的 `cutoff_time`。按该时点重放 `session`、`session_exercise` 和 `set` 修订，同时核对既往事实发生与可见时间。器械、目标、身体、映射及规则保留各自的证据和权限版本。生成时间以 `generated_at` 单独记录。迟到的历史记录不进入已捕获的时点。
- `training/session_review.py` 在既有 `training_event` 账本保存 `request_session_pretraining_review`、`issue_session_pretraining_review` 和 `close_session_pretraining_review`。冻结对象 `session-pretraining-review-1.0.0` 作为一份整场结果落库。每个动作的计算在事务外进行且不单独发布。签发在既有 SQLite 写事务内复核场次、计划、权限和事实版本。计划或权限竞争会拒绝旧请求。事实在计算中改变时，原截止的完整对象可以按旧身份回查，状态为过期，无法绑定或确认候选。
- Web 工作台通常一次保存即提交实际组。服务有明确的工作组开始记录时，在带 `started_at` 的 `in_progress` 工作组修订处关闭重新签发。直接完成时，以首个已完成工作组关闭；热身和空草稿没有关闭效果。绑定和触发它的实际事件在同一个事务内保存。训练结束也关闭空场次的签发。对缺少早期边界凭证的旧训练保留未知。后续实际记录、纠错、撤销及重开不改变绑定。
- 同请求只重放原回执；竞争请求复用同一有效对象。开练前显式刷新使用新请求和新截止。计划或证据改变后可重新生成，旧对象仍可按身份查看。开练时无有效回顾，显示「本场未生成有效的训练前建议」。

## 证据条件与 Phase 4 读取

- `training/ontology.py` 保留多目标肌群及各级作用域，按动作、场次、模板、明确个人档案默认解析目标。多域分配歧义、未指定和过期均保留原因，独立于可见的原计划与历史。
- `training/current.py`、`daily_history.py`、`daily_decisions.py` 复用可比动作条件、目标、档位及 STR-25/26 的许可和拒答条件。记录事实按原组位和单位保留，缺失 RIR/RPE 和数值继续为空。`knowledge/authority_time.py` 及规则存储适配器对无法恢复生效时间或权利状态的规则关闭候选。原生产规则和来源未发布新版本。
- `training/session_review_facts.py` 消费 Phase 2 已审核且条件匹配的暴露结果，按原始工作组去重，分列直接、间接、未知和覆盖。跨目标总量保留空值。映射全未审核的合成场景只在整场显示一次覆盖说明。实际生产用量仍依赖真实批准、许可、版本和采集条件。
- 身体事实保留实际读数、时间、来源、设备、协议、样本覆盖和可核验的同流个人基线。顺序线索按训练场次计数，展开可读支持、反例和缺失条件。历史睡眠只配对实际训练前已知的同源合格主睡眠。两条合格观测可分别读取，个人规律、因果和重量组数处方不由这些观测推导。真实个人重复关联、生产重测与适用科学证据仍需独立验证。训练意图和导航标签不能用于认定肌群直接组。
- Phase 4 可用 `healthzip.training.session_review.review_state(repo, session_id)` 找到绑定及其 `review_id`，再用 `load_review(repo, session_id, review_id)` 读取原始整场对象。旧单动作快照仍由其既有入口读取。Phase 3 未新增数据库或表，也无需旧库迁移。

## 验证

| 用例 | 合成验证与断言 |
| --- | --- |
| P3-01 | `phase3_session_review_browser.py` 通过真实工作台打开模板，拆分原计划与实际值，按原组回查，确认无候选仍可完成第一组并重开读取同一版本。 |
| P3-02 | `test_v171_phase3_review_facts.py` 在三个动作求值期间补录历史训练、心率和睡眠。三张卡、训练摘要和暴露沿用原截止，后续截止可读取已可见的新记录。 |
| P3-03 | 整场事实与逐动作测试覆盖多肌群、多域优先级、动作覆盖、档案默认、过期、未指定和歧义。候选门禁按动作独立工作。 |
| P3-04 | 整场事实测试和相邻 Phase 2 测试覆盖零审批、批准、撤销、条件和版本、部分覆盖和原始组去重。断言空值、零组和覆盖内组数。 |
| P3-05 | `test_v171_phase3_action_review.py` 覆盖较新的不合格记录、器械、负荷口径、协议、缺时间、删除、冲突及首次记录。检查日期、原组、实际 RIR/RPE 和单位。 |
| P3-06 | 逐动作测试对照旧规则的授权正例，检查条件不足、缺档位及拒答。`test_v171_phase3_workbench_review.py` 确认候选只在显式确认后修改计划，拒绝错动作及过期版本。 |
| P3-07 | `test_v171_session_review.py` 覆盖空草稿、热身、两种工作组边界、无回顾直接训练、跨连接回读、纠错与撤销。 |
| P3-08 | 冻结测试覆盖幂等、双客户端、改计划或开练抢先、缓存结果在提交前过期、授权变化、子任务失败、SQLite 写入失败及复试。 |
| P3-09 | 冻结和逐动作测试覆盖晚到事实、目标过期、权限改变、授权审核时间和旧快照回读。Phase 1–2 相邻测试验证映射、规则及睡眠事实的既有时点语义。 |
| P3-10 | 整场事实测试检查含反例的去重场次和两条睡眠配对。浏览器与相邻回归核对旧建议、报告历史入口和训练中的冻结读取。 |

### 浏览器与历史参考覆盖

Chromium 158.0.8127.18 在 390 × 844 视口跑通 `app.py` 的 P3-01 点击路径，并验证 320、375、390、430、1440 像素下的布局和训练入口可达性。卧推计划 `60 kg × 8 次 × 3 组`，历史日期下依次为 `8、8、7` 次。历史原组 UUID 全部匹配。返回训练页保存第一组，硬重载后读到同一版本，原计划仍是三组各 8 次。首次动作和覆盖缺失可见，工作台未产生单动作动态建议记录。另开一份仅有不可比历史的合成模板，展开可核对器械差异、日期和原组。脚本输出 `browser-results.json` 和 `bench-card-mobile.png`。

| 合成样本 | 有历史的动作实例中展示合格参考 | 已展示的参考中日期与原组均正确 | 仅有不同条件历史 | 有合格参考但未展示 | 无历史 |
| --- | ---: | ---: | ---: | ---: | ---: |
| P3-01 主场景 | 1/1 | 1/1 | 0 | 0 | 1 |
| 主场景与不可比场景合计 | 1/2 | 2/2 | 1 | 0 | 1 |

以计划动作实例为单位。第一项分母包括仅有不可比历史的实例。第二项含标明条件不同的可回查参考，合计核对 4 个原组。无历史的实例单列。该比例仅描述本次合成验收集。

准备 Playwright 和 Chromium 后运行下列脚本。当前环境使用了已配置的 `PLAYWRIGHT_BROWSERS_PATH` 和浏览器动态库路径。

```sh
NO_PROXY=127.0.0.1,localhost,::1 no_proxy=127.0.0.1,localhost,::1 PYTHONPATH=src \
  .venv/bin/python tests/training/phase3_session_review_browser.py --output "$(mktemp -d)"
```

### 回归

- 全量收集并运行 3,040 项，包含本阶段新增的 28 项。3,039 项通过，1 项基线失败。使用应用虚拟环境，按测试文件分成 12 组。每组在独立源码快照运行 `python -m pytest -q --tb=short --basetemp <独立临时目录> <本组测试文件>`。两个回环地址代理环境变量均设置为 `127.0.0.1,localhost,::1`。
- 最终专项和相邻回归共 131 项通过。使用同一 Python 环境和隔离快照执行下列测试文件。
- `tests/integration/test_import_and_analysis.py:27` 的历史睡眠导入断言已在 `4009332` 独立复现。基线执行 `python -m pytest -q --tb=short tests/integration/test_import_and_analysis.py`，2 项通过，1 项失败，返回的 `sleep.nights` 为空。
- 补跑旧 `strength_workbench_browser_check.py` 时，在当前与 `4009332` 的隔离源码快照采用相同的适配导航。两次均通过月历、响应宽度、删除撤销，随后停在已经改动的自动打开动作选择器预期，脚本之后的分支未完成。上面的 P3 专用浏览器脚本已覆盖当前真实入口。验证使用 Chromium 模拟视口，未使用实体手机或 Safari。
- `.venv/bin/ruff check --no-cache src app.py tests`、`git diff --check`、`node --check src/healthzip/ui/strength_component/workbench.js` 均通过。额外将 Ruff 扩展到整个目录时，已归档脚本等目录的 675 项发现与基线一致。

```sh
python -m pytest -q --tb=short \
  tests/training/test_v171_phase3_review_facts.py \
  tests/training/test_v171_session_review.py \
  tests/integration/test_v171_phase3_action_review.py \
  tests/integration/test_v171_phase3_workbench_review.py \
  tests/integration/test_training_bridge.py \
  tests/integration/test_current_training_flow.py \
  tests/integration/test_v171_phase2_performance.py \
  tests/training/test_v171_phase2_muscle_exposure.py \
  tests/integration/test_multi_period_boundaries.py \
  tests/integration/test_training_redesign.py
```

测试使用隔离的源码快照、临时健康和知识库以及合成浏览器工作区。核对了 29 个现有数据库或旁车文件、25 个资料 PDF 和 20 个原有未跟踪文件的大小与修改时间。提交范围为上文所列训练、知识读写适配和工作台代码，重用线索的 `workflows/multi_period.py`，以及专项测试和交付说明。真实健康库、知识库、历史报告、Gold、holdout 及发布状态均未用于写入测试。

## Phase 3 审计修订

修订起点为 `bfb94c5c01b98dea1c63a34aca1beaeafbcbb1ec`。四项发现分别涉及候选确认、目标组角色、训练前版本绑定和动作协议配对。

- 整场签发和计划确认复核同一套候选限制。当前场次中相关动作出现疼痛、质量限制、停组限制或未解决冲突时，原候选不能写回。可以继续保存实际训练组。确认写回额外在同一事务核对目标仍为未开始的工作组，并使用当前组修订号。
- 首个工作组按已记录的实际开始时间核对回顾的生成时间和截止时间。只有结束时间时使用完成边界，同时保留入账时间。实际时间缺失或回顾晚于已知边界时，按无有效训练前版本关闭签发。原始快照仍可按 ID 读取。原账本中已保存的旧绑定也会核对相同的时序。
- 前置睡眠证据按具体训练协议形成独立序列，按对应动作允许的原组 ID 验证每条配对。慢节奏与普通节奏可以在同一计划中各自回查原组和主睡眠。缺失配对继续留空。修订前的已签发睡眠明细保留原始历史，审核跨协议配对时以带 `training_protocol` 的序列及原组 ID 为准。

| 审计发现 | 隔离回归证据 |
| --- | --- |
| 热身限制后旧候选仍可应用 | `test_warmup_candidate_restrictions_invalidate_old_confirmation` 覆盖疼痛、质量、停组原因、未知状态和冲突。在后台计算期间通过第二个连接写入变化，签发被拒绝，原候选确认失败，计划保持原值，实际组仍可保存。另有明确良性热身后成功确认的正例。 |
| 改作热身组的目标仍可应用 | `test_retyped_target_rejects_old_work_option_even_with_latest_revision` 使用最新组修订提交原候选，确认失败。独立测试验证未解决的草稿冲突只过滤对应组，解决冲突后可刷新。 |
| 事后补录会绑定晚发回顾 | `test_p3_07_first_work_cannot_link_a_review_published_after_known_actual_time` 验证缺时间、事后补录和正常首组。相邻测试核对已捕获截止但发布过晚、旧绑定重读、纠错及原快照读取。 |
| 不同节奏串用睡眠配对 | `test_phase3_frozen_sleep_pairs_stay_with_each_actions_protocol` 经实际签发及新连接回读，核对两种动作顺序下的慢节奏 `7 次 / 400 分钟` 和普通节奏 `11 次 / 480 分钟`，并验证慢节奏缺少睡眠时该卡只保留训练历史。原组、睡眠片段和来源修订均有断言。 |

在审计起点的隔离检出中，含疼痛的热身和工作组转热身两种情况均通过旧确认命令改写了目标。补录首组会得到晚发的绑定，睡眠配对会随动作顺序错配。修复后的相关工作台、训练、睡眠和 Phase 2 邻接回归共 177 项通过，最终强化的工作台断言及相邻文件共 44 项通过。真实 Chromium 再次通过 P3-01、P3-05 和 320 到 1440 像素的布局检查。Ruff、JavaScript 语法和差异空白检查通过。

全量回归按上文的隔离方式运行 3,059 项，新增回归覆盖 19 个用例。3,058 项通过，唯一失败为 `tests/integration/test_import_and_analysis.py:27` 的历史睡眠导入断言。该文件在审计起点独立重跑仍为 2 项通过、1 项失败，`sleep.nights` 同样为空。核对了本轮 29 个现有数据库或旁车文件、25 个资料 PDF 和 20 个原有未跟踪文件的大小与修改时间。
