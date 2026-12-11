# 肌群训练研判实施与验收

**真实模型已在三个产品入口签发研判。固定夹具的语义、资料用途及独立评审状态见下文。**

目标分支为 `DonJonMao/apple` 的 `feat/healthzip-product-redesign`。实施基线为 `39df8ec5457702ee7d3c0a0176da5ac7682637c5`，初次产品验收代码为 `f11253cf55e5c927745de4d2ebccf4cbcc498e2a`。后续从 `7878a4ea6849aff834138b601b842ec36788dd6f` 开始，本轮产品代码至 `30f11b472a9f146204015955e31e9b6092c918d1`。测试使用隔离 SQLite、合成训练和许可范围已核对的出版正文。对工作区现有资料和知识库做了只读盘点。实际用户的健康记录未被传给评估模型。

## 使用与签发

- **周报**沿用复盘页的生成、历史和下载。研判把本地日历周和六周背景分开，选择本周实际涉及的目标，既有记录可识别的优先目标本周缺席时显示覆盖缺口。
- **月报**从月内原组、适用基线与时间轨迹组成自己的证据。相同原组按身份归并。中途峰值和反证随入选轨迹保留，原组可继续从已有详情回查。
- **练前建议**沿用工作台的整场回顾和唯一截止。按当前计划选择部位，突出一条可验证的行动。数值只能引用现有单组候选，通过原有确认才会写入。记录实绩走原服务路径。
- 配置沿用现有模型设置、网络同意和知识页。出版方原文需要单独核对并登记。每个 Span 的模型输入、界面展示和下载许可分别设定，并绑定到指定端点。签发时校验允许发送的版本及散列，打开实际段落时复核当前阅读权限。详见 [来源及许可盘点](muscle_judgment_sources.md)。
- 新周、月报版本为 `joint-period-report-4.13.0`，练前版本为 `session-pretraining-review-1.3.0`。日报的版本和既有练前事件标识沿用原约定。报告正文、Markdown 和原组引用一起冻结。端点异常或必要原文不足时，页面给出事实及具体降级原因。训练保存、打开已签发报告和下载均为零次模型调用。

## 证据与科学边界

- Coratella 的方法段说明应记录负荷和次数以外的训练变量。本案用该原则核对实际器械、组位及执行条件。Ribeiro 的讨论限定为研究所用急性胸部三联组条件，用于选择值得复核的顺序变量。合成用户上斜推后移同时少做，恢复原顺序的观察可更新解释力度。个人原因仍属未知。
- 努力自评与复测按结果、人群和协议分开审查。Steele 的力竭前预测有自评误差，Mitter 的重测针对协议规定的任务。现有 S7 实测 1RM 原文不能授予常规卧推工作组的个人误差阈值。R4 对睡眠与表现的群体证据不能定位本人的训练原因。
- 短期训练表现与肌肉形态分开。没有对应部位的纵向测量时，形态显示为未测。相近推举在同场中有共同影响，独立性按场次和当地日期核对。
- 两名独立抗阻训练评审尚未获得。本轮有 0 位独立评审。来源许可、软件测试、自动模型审计和人工科学盲评各有独立证据要求。

## 同一合成用户的受控模型裁决回查

平板卧推 10 月 19、26 日各为 60 kg × 8 次，11 月 2、9 日为 9 次，11 月 16 日为 10 次，11 月 23 日为 11 次。组位、器械和 RIR 2 一致。同期夹胸稳定，上斜推在 11 月 16 和 23 日移至末项后下降。11 月 29 日周报和 11 月 30 日月报签发后，12 月 1 日才加入恢复顺序的实绩。12 月 2 日练前回顾加入该次实绩，并引用已签发的月报作比较。原报告保留各自签发日可见的内容。

可控模型的浏览器样例把平板卧推的跨日同条件组作为趋势依据，把上斜推的后置回落列为反证。Coratella 的具体段落支持先核对执行条件，Ribeiro 的段落给顺序对解释的急性边界。下一次观察在原器械和动作位置记录重复次数、组位及余力。恢复顺序后同条件表现依然下降会削弱顺序解释。样例建议本身不要求调整公斤数。后续改练背时只显示当天可执行的部位。

## 性能口径

个人规模复用同一合成输入、Chromium、原有计时器和每项 1 次冷操作、30 次热操作。p95 使用最近秩第 29 项。并行隔离道分配相同核数，保留 OS 缓存并记录主机负载。单位为秒。基础报告性能测试保持端点关闭，真实端点耗时在模型证据中单列。

| 首次实测产品 | 粒度 | 冷生成 | 热生成 p95 | 冷重开 | 热重开 p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| 基线 4.12.0 | 周 | 9.619 | 1.318 | 1.016 | 0.690 |
| 基线 4.12.0 | 月 | 14.086 | 1.270 | 0.985 | 0.713 |
| 候选 4.13.0 | 周 | 10.076 | 1.476 | 0.885 | 0.671 |
| 候选 4.13.0 | 月 | 15.139 | 1.388 | 0.913 | 0.682 |

首轮候选月报冷生成超预算 0.139 秒。其余表中候选项达到原 15／3／3／1 秒预算。最终代码在相同口径复测全部达到时间预算。周报冷生成 10.068 秒，热生成 p95 1.271 秒，冷重开 0.906 秒，热重开 p95 0.661 秒。月报分别为 14.572、1.339、0.907、0.678 秒。保留首轮 0.139 秒超限回执。两版个人周报在 390 px 的首屏定位仍复现旧欠项。原 10 万／百万条月报的浏览器压力超限保留在上轮记录。百万条事务与离线重建使用隔离压力库单列。100 万零 1 条身体采样和 10,000 个实际工作组的故障注入后，四张签发表行数均为零。用同一请求重试签发一份报告，保留 33,518 个冻结内容对象。两个宽度均回查实际训练组和身体记录，并实际下载 6,399,442 字节的冻结 Markdown。另一次百万条后台测量冷生成 414.002 秒，离线重建 135.070 秒，重建后各冻结对象和字节通过完整性核对。详见 [本轮性能与回滚回执](../artifacts/muscle_judgment/performance.json)。[上轮压力记录](../artifacts/v171_f1f4_review/performance.json)

## J01–J16

| 编号 | 当前证据与开放项 |
| --- | --- |
| J01 | 真实模型签发胸部改善，引用两项独立动作的多日同条件实绩。 |
| J02 | 真实周报签发胸部改善。以同条件平板卧推跨周为主要依据，列出上斜推后移后 9 到 8 次的近期反例。 |
| J03 | 真实模型签发上胸目标退步。只改目标的首答签持平，只改器械条件的首答保留同器械内改善。 |
| J04 | 真实模型分别签发同条件多日持平和方向冲突时的暂无法判定。两例均有原组引用。 |
| J05 | 真实服务分别签发单组的有限判断和缺局部形态测量的增肌例。月内转折另有逐案回执。 |
| J06 | 重复计划与同场多组不会放大场次和日期。秒、米和负荷的原始口径在持久化输入中分别核对。 |
| J07 | 新增后保存为零次模型调用。真实模型先签发 11 月改善，12 月追加三场同条件反向实绩后签发退步。另一份同用户练前签发已纳入恢复顺序的新记录。初次月末比较标签仍写减弱，且个别练前版本选错复测动作。见下文的实际结果。 |
| J08 | 晚录和历史归属更正均通过复验。已完成组从胸部更正到肩部后，旧截止与冻结下载仍可重放，新的相关研判采用更正。已失去最后一组的原部位有撤回记录。并发期间发现更正会中止旧签发，同请求只发布一份，未受影响的背部复用已有研判。两种视口均从训练工作台完成更正。[浏览器回执](../artifacts/muscle_judgment/followup/attribution-browser.json) |
| J09 | 固定同一组训练实绩撤回 Ribeiro 两段后，真实模型保留整体改善，改用 Coratella 的条件对齐方法解释反例。撤回必要的特异性原文后为零次出站。S7、R4 的任务与授权边界在工作区来源盘点中另核。 |
| J10 | 受控模型通过正式练前签发，引用既有服务实际生成的 60 kg × 8 次、RIR 2 候选。组目标仅在用户确认命令后更新，实绩保持空白，重复确认保持同一修订。无规则、缺档位单位、冲突和疼痛均实跑签发服务，出站没有数值候选，受控研判仍可签发原条件复测。详见 [确认回执](../artifacts/muscle_judgment/numeric-candidate.json)。 |
| J11 | 1440／390 px 的三入口、旧版本和下载实测。撤回、非法 JSON、陌生原组、超时与断网通过浏览器降级测试。 |
| J12 | 真实模型在不同动作的背部夹具签发改善。调换资料顺序、无关指令数据及陌生证据的拒绝另有对照。 |
| J13 | 同一合成用户通过三个正式浏览器入口取得真实签发。各版本中月内取证、恢复顺序后的行动、旧报告冻结和下载分别见下文。 |
| J14 | 同一旧分化标签可接收相反的合法裁决。真实提示调序、改变条件和留出病例均保存首答。独立人工盲评仍开放。 |
| J15 | 相同目标和六段许可原文下，真实模型分别签发退步与持平。退步案指出换器械后的夹胸表面上升，持平案保留已知换序。见下文的原组与方法回查。 |
| J16 | 基线旧周／月 Markdown 逐字节重放，旧练前身份一致；并发、事务失败后重试和拒绝外发的会话隔离均有实测。 |

三段实际签发文本和原始回执见 [Chromium 验收](../artifacts/muscle_judgment/browser/README.md)。旧设备与 F1–F4 回归含原 A／B 夹具、同器械异节奏、实际睡眠配对和原组返回路径。受控模型调用耗时、两种视口的首事实及建议出现时间、下载散列和零调用项均有独立回执。

## 复验命令

```bash
ruff check --no-cache src app.py tests tools
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check 39df8ec5457702ee7d3c0a0176da5ac7682637c5
python -m pytest -q
python -m pytest -q tests/unit/test_muscle_judgment_model.py tests/knowledge/test_muscle_judgment_sources.py tests/integration/test_muscle_judgment_facts.py tests/integration/test_muscle_judgment_issuance.py
PYTHONPATH=src:. python tests/training/muscle_judgment_candidate.py
PYTHONPATH=src:. python tests/training/muscle_judgment_update.py
```

环境为 Linux aarch64、Python 3.11、SQLite 与本机 Playwright Chromium，时区为 Asia/Shanghai。最终全量测试在 `9a1ab80c5b7ce0cc09e02da11309f71bdebdfb62` 通过 3,258 项，0 失败、0 跳过。产品代码的第一次全量复验为 3,257 项，随后增加了一项调换资料顺序的安全测试。在十二个隔离目录运行，逐项校对全量收集和分片实际执行的节点身份。新增资料设置曾使 13 个旧 AppTest 失败，将新设置移至既有检索控件之后修复，定向复测及最终全量均通过。Ruff 按既有项目范围检查通过。额外的根目录检查在基线与候选均报告 675 个历史归档和规格脚本问题。JavaScript 语法和 Git 差异检查通过。[全量测试与分片回执](../artifacts/muscle_judgment/pytest.json)

## 早期真实端点试验

本工作区没有配置可供此任务使用的外部生成端点。另建只监听本机的 llama.cpp b13082 端点，使用合成用户与经核对的 CC BY 4.0 出版商段落。端点不会读取真实个人数据库。首轮开发中的 1440 px 浏览器在三个正式入口各发出一次真实 Qwen3 4B 请求，均达到 90 秒超时。之后复用现有 120 秒配置上限，从正式签发服务实跑紧凑输入与不同 CPU 配置。Qwen3 原样和模型后端 JSON 约束的试验分别留痕。在正式输入不变的诊断中可用后端输出约束或更长的诊断传输时间，分别记录配置与结果。这类诊断耗时不能计为正式入口预算。模型版本、端点指纹、温度、出站片段散列、首次响应散列和各次降级见 [真实模型证据](../artifacts/muscle_judgment/real-model.json)。[llama.cpp b13082](https://github.com/ggml-org/llama.cpp/releases/tag/b13082) · [Qwen3 4B 权重](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) · [Qwen3 1.7B 量化权重](https://huggingface.co/bartowski/Qwen_Qwen3-1.7B-GGUF/blob/dcb19155b962dbb6389f4691a982043a8e651022/Qwen_Qwen3-1.7B-Q4_K_M.gguf)

已取得的真实周报首答把平板卧推的跨周组写成当周表现，把相同原组同时作支持和反证，还在没有旧裁决时写“加强”。真实月报首答的方向与其正文矛盾，遗漏上斜推，混入原句片段，并为次数任务推荐了计时与计距字段。真实练前首答重用旧轨迹，遗漏 12 月 1 日刚加入的有效上斜推，并混入不适用的记录字段。三份输出均被校验拒绝，练前事实和两份基础报告均可用。最终产品的 Qwen3.5 2B Chromium 验证在三入口分别取得响应，模型耗时 84.853、83.075、70.216 秒，全部未通过输出校验。两份下载与各自冻结 Markdown 字节一致。[精确提交的三入口真实回执](../artifacts/muscle_judgment/browser/real-final.json) · [Qwen3.5 2B 权重](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/blob/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf)关键词、语法正确和输出散列都不能替代逐条科学和个人适用性核对。

真实语义通过的要求是同一真实模型能稳定从三个入口签发可复核判断，并在固定原文、不同训练史时完成适当反转。软件和受控 Chromium 回执覆盖产品渲染、冻结和降级，真实语义完成情况以单列的端点回执为准。

## 归属、历史原组与请求复验

训练工作台的“组的详细记录”可以更正已完成工作组的一项用户声明目标。更正作为独立事件记录原组、原实绩修订、前后目标和入账时刻。写入校验当前归属、用户、原组修订和更正修订。审核过的解剖参与仍按来源与审核版本独立解释。凌晨更正的日期按该次报告或训练的本地时区显示。

练前回顾按唯一截止时刻选择当时可见、已签发的上一份可比报告或回顾。原组撤回和有效更正会改变下一次相关签发的事实。移出的组可以在变更记录中核对。冻结报告继续持有原组的准确修订。两周显示的合成周报在 1440 px 和 390 px 均从引用打开了 10 月 19 日的原组修订 2。普通轨迹保持两周，下载与签发字节一致。服务测试还覆盖了常规轨迹中完全缺席的动作、串错序列／日期／场次的引用，以及后来编辑实绩后的重开。[跨周原组浏览器回执](../artifacts/muscle_judgment/followup/short-report-original-browser.json)

模型合同 `muscle-training-judgment-prompt-1.3.0` 将时间、阶段、实绩、动作顺序和余力在逐轨迹数组中表达一次。原组代号、场次、可比条件、真实模型作出的方向和服务端证据校验仍分别保留。使用对应 Qwen 分词器对同一 J15 输入核对，首请求约从 4,809 个词元降为 4,089 个。此处统计词元，实际模型耗时见端点回执。

已有端点支持 JSON Schema 时，可在原模型环境配置中设置 `HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA=1`。身心指标解释等已有调用继续使用原配置。肌群研判的新模式在模型端限制合法字段和证据代号，方向仍由模型决定，并使用同一套本地发布校验。模式纳入调用和缓存身份。普通 JSON 是既有端点的默认格式。每次研判只用所配置的格式请求一次。

合同 1.4.0 明确要求先逐轨迹核对跨日的早、中、晚记录。提供结构化输出的端点先给支持、反证和引用，再给方向，简短陈述上限为 72 字符。同场不同动作不会被当成跨日复测。模型仍须决定证据权衡、方向、范围和计划内的下一步。

### 有界文本阶段的浏览器复验

Chromium 158 的两种视口都完成正式入口和历史回放。`30f11b4` 的七份受控请求均核对了出站 Schema、响应、冻结审计和同批许可原文散列。训练保存、追加实绩、重开旧报告均为零次调用。旧报告下载与基线逐字节一致。撤销同意为零次调用，非法 JSON、陌生引用、请求超时和断开连接均有一次出站尝试并签发事实版。另行运行的月内拐点样例引用同轨迹四条实际组。[三入口回执](../artifacts/muscle_judgment/followup/controlled/browser.json) · [出站与冻结审计核对](../artifacts/muscle_judgment/followup/controlled/structured-v14-audit.json) · [旧版本回执](../artifacts/muscle_judgment/followup/controlled/legacy.json) · [故障回执](../artifacts/muscle_judgment/followup/controlled/failures.json) · [拐点回执](../artifacts/muscle_judgment/followup/controlled/turning-month.json)

| 视口 | 生成周报 | 生成月报 | 练前事实 | 练前研判 | 保存实绩 | 重开旧周报 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1440 px | 2.547 秒 | 2.873 秒 | 0.739 秒 | 1.507 秒 | 0.482 秒 | 1.190 秒 |
| 390 px | 2.359 秒 | 3.136 秒 | 0.813 秒 | 1.489 秒 | 0.520 秒 | 1.111 秒 |

同一合成用户的已签发正文见 [周报](../artifacts/muscle_judgment/followup/controlled/week-1440.md) · [月报](../artifacts/muscle_judgment/followup/controlled/month-1440.md) · [练前回顾](../artifacts/muscle_judgment/followup/controlled/pretraining-1440.txt)

基础报告在 `718398f` 按原个人规模复测生成和历史重开，每项包含 1 次冷、30 次热样本。原有 15／3／3／1 秒预算均通过。个人周报在 390 px 的完整首屏旧欠项仍可复现。新功能的 390 px 正式入口、原组和原文可操作。合成百万条 SQLite 故障注入再次验证四张表全部回滚，同请求重试生成单份报告并定位原组和身体记录。此次百万条事务回执对应 `75fadaa`。原浏览器 10 万和百万条月报超限记录见前文。[个人规模计时和版面](../artifacts/muscle_judgment/followup/personal-browser-performance.json) · [百万条回滚和重试](../artifacts/muscle_judgment/followup/million-rollback.json)

| 粒度 | 冷生成 | 热生成 p95 | 冷重开 | 热重开 p95 |
| --- | ---: | ---: | ---: | ---: |
| 周 | 10.031 秒 | 1.330 秒 | 0.924 秒 | 0.693 秒 |
| 月 | 14.014 秒 | 1.279 秒 | 0.883 秒 | 0.647 秒 |

在 `30f11b472a9f146204015955e31e9b6092c918d1` 运行全量 pytest。十二个隔离分片逐项匹配全量测试节点，3,290 项通过，0 失败、0 跳过。AI 配置和模型合同的定向组合另有 63 项通过。Ruff、工作台 JavaScript 语法和 Git 差异检查均通过。[全量分片和节点散列](../artifacts/muscle_judgment/followup/pytest.json)

同一代码还在 1440 px 和 390 px 重跑了 Phase 4 五项审计修复及复审。两套均通过，复审的读取链路未创建新分析。[Phase 4 浏览器回执](../artifacts/muscle_judgment/followup/phase4-audit-browser.json) · [复审回执](../artifacts/muscle_judgment/followup/phase4-reaudit-browser.json)

### 后续真实端点与具体失败

本机 llama.cpp 使用逐文件 SHA-256 核对过的 Qwen3.5 9B 和 Qwen3.6 35B-A3B 权重。端点只监听回环接口，只接受合成训练与为该目的单独登记的可发送原文。每个已配置的请求保存第一次结果或超时，并记录模型参数、合同版本、出站原文标识和散列。[运行参数与权重](../artifacts/muscle_judgment/followup/model-weight-manifest.json) · [Qwen3.5 9B 权重](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) · [Qwen3.6 35B-A3B 权重](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c)

- 9B 的七次正式服务首请求在 120 秒超时。使用 360 秒诊断运输时限后，J02 和 J15 的首答分别耗时 245.493 秒和 299.954 秒，均被发布校验拒绝。J02 把不同动作的反向变化当作持平，遗漏顺序差异，并加入了未获授权的数值阈值。诊断耗时单列。[9B 正式服务](../artifacts/muscle_judgment/followup/9b-v12-native.json) · [9B 诊断](../artifacts/muscle_judgment/followup/9b-v13-diagnostic.json) · [2B 对照](../artifacts/muscle_judgment/followup/2b-v12-diagnostic.json)
- 35B 普通 JSON 的正式服务共有 21 次出站尝试，覆盖 J01–J05、J07、J09、J12、J14 和 J15 的对应案例。J01 超时，其余首答未通过发布校验。J09 撤回必要的特异性段后，在出站前停止。撤回顺序段时保持同一组训练观测，出站原文组合确实改变。J14 两份相同语义、不同顺序的输入均未得到合格签发。[35B 普通 JSON 逐案审核](../artifacts/muscle_judgment/followup/35b-v13-native-cases.json)
- 普通 JSON 的 J15 下降首答把两条同条件从 13 次逐步降至 8 次的推举轨迹写成持平，还忽略了夹胸换器械，造出新的数值界线。J12 背部例把同一天的两项动作写成两次同条件复测。J07 的周报首答未签发，后续练前请求包含恢复原顺序的新实绩，当时没有可比较的真实模型旧裁决。[逐案审阅和引用散列](../artifacts/muscle_judgment/followup/35b-v13-native-cases.json)

以下均为 1440 px 正式 Chromium 入口的模型耗时。各阶段只发出一次请求。两份报告按事实版完成，实际下载散列与各自冻结 Markdown 一致。1.4 练前事实在 1.529 秒可用，122.058 秒显示研判超时说明，用户能继续开练。[1.3 普通 JSON 回执](../artifacts/muscle_judgment/followup/native-browser/real-browser.json) · [1.3 结构化回执](../artifacts/muscle_judgment/followup/structured-v13-browser/real-browser.json) · [1.4 结构化回执和事实正文](../artifacts/muscle_judgment/followup/structured-v14-browser/real-browser.json)

| 35B 调用格式 | 周报 | 月报 | 练前 |
| --- | --- | --- | --- |
| 1.3 普通 JSON | 67.895 秒，首答被拒 | 120.092 秒，超时 | 116.630 秒，首答被拒 |
| 1.3 结构化 | 120.086 秒，超时 | 120.091 秒，超时 | 120.076 秒，超时 |
| 1.4 结构化 | 107.130 秒，首答被拒 | 120.049 秒，超时 | 120.076 秒，超时 |

1.4 结构化周报首答完整。它区分平板改善、上斜下降和夹胸持平，但以本周单日引用支撑跨周判断，误称夹胸余力发生变化，并在行动里写了未经授权的数值阈值。配对原文只能约束急性三联组顺序结论。它填写的引用缺少另一段必需的方法解释。独立限时服务中，J05 只有一条实绩的例子给出合理的“暂无法判定”，数字正文和方法绑定仍未通过校验。[1.4 周报首次响应散列与状态](../artifacts/muscle_judgment/followup/structured-v14-browser/real-browser.json) · [1.3 结构化服务逐案审核](../artifacts/muscle_judgment/followup/35b-v13-structured-cases.json)

1.4 的独立诊断保留四份首答，单列 240 秒诊断运输上限。J01 原判改善，引用了各项任务的六个训练日，同时误把夹胸追平写成新高，用报告框架推断神经适应，并在建议中加入新的数字。J12 原判改善，附的原组仅在同一天，且把两项末次均为 11 次写成区间，并扩大原文适用范围。J15 的下降和稳定两份夹具使用相同原文和不同实绩，首答均填持平。四份均未签发。[1.4 逐案诊断、引用与散列](../artifacts/muscle_judgment/followup/35b-v14-structured-diagnostic.json)

上述普通 JSON 与有界文本试验未取得符合其发布规则的完整三入口结果。随后选择可核对比较的合同取得的真实签发见下节。用户实库仅做工作区资料与用途盘点。独立抗阻训练评审为 0 位。[工作区与许可范围](../artifacts/muscle_judgment/followup/workspace.json)

## 选择可核对比较依据的续验

续验从已推送的 `499c2db9347be0dff86393548679004b0784f6dd` 开始。支持 JSON Schema 的已有模型端点可用 `HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA=selection`。同一端点、模型、授权和 120 秒等待预算继续使用，网络调用次数仍为每次合法签发一次。选择模式仍发送同一份去标识原组、执行条件和获得许可的确切原文。模型选择主要比较、补充支持、反证、适用方法、整体方向和下一次观察。每个比较项为可回查的真实原组集合。服务核对日期、条件和范围，用冻结记录展示实际数值，保留旧输出格式与原有阅读路径。

比较项中的可用事实关系逐轨迹核对。受到器械、动作顺序或努力变更影响的记录可作为解释边界。部位整体方向和所取证据权重由模型决定。对同一个混合表现输入，合同测试用两组不同的模型证据选择签发了相反结论。审核过的方法组由选定段落和必需伴随段落组成，回复中的动作、原组参照和可选数值候选分别绑定至真实计划和校验规则。

`ebc52d2` 首次验证了选择格式。J01、J12 和 J15 两组首答的方向与夹具一致，耗时为 55.442 至 85.799 秒。首答仍出现误判可比性和重复引用，对应签发保留事实版。`a8bda2d` 给出每项比较的事实可用性后，J01、J12、J15 持平和 J14 提示调序两组均通过服务发布校验。J07 的首周也真实签发。J02 的相同请求正文在不同独立首发场景中有发布分歧，拒绝和签发均保留。

`56174d3` 用主要依据、补充依据和例外替代逐项填写。J15 的同原文下降／持平对照均真实签发，分别为退步和持平，依赖跨日匹配的个人实绩。两份首答遗漏了应指出的条件例外。J15 另有一次从真实模型签发的服务周报在 Chromium 两种视口重开，核对了冻结原组修订、获许可原文和逐字节一致的下载。重开过程为零次模型调用。[逐案回执](../artifacts/muscle_judgment/selection/v12-cli.json) · [真实服务签发后的双视口重开](../artifacts/muscle_judgment/selection/v11-browser-replay.json)

同一组合成用户从 1440 px 正式浏览器入口实际触发了 `56174d3` 的三个请求。周报首答在 85.920 秒返回并签发“暂无法判定”。它引用平板跨周改善和上斜近期下降，未按预先指定代表动作与顺序改变充分加权。月报首答在 81.764 秒返回，补充项重复用了主要动作，部位覆盖校验拒绝签发。练前首答在 82.973 秒返回并签发，随后签发的回顾呈现了 12 月 1 日恢复顺序的上斜推，但变更引用和优先行动仍选平板复测。任务要求的上斜复测仍待通过。相同周、月报告在 390 px 重开并逐字节下载，真实周报可下钻原组修订和获准原文。重开、切换窗宽和阅读均为零次模型调用。[三个真模型入口及 390 px 重开回执](../artifacts/muscle_judgment/selection/v12-browser/real-browser.json)

`9c4bf2e` 和 `ac24241` 各在 1440 px 的三个正式入口实跑一次，六次均真实签发胸部改善。报告区分周内与跨周事实，原组和原文可回查。390 px 以相同签发身份重开报告、显示同一份练前结果、点击原组与原文并下载，模型调用为零。1.3 的月报仍以跨月平板轨迹为主，且误称已被之前输入使用的原组为“新实绩”。1.4 的周、月报已明确指出上斜推从第 2 项移至第 3 项，引用 Ribeiro 两段原文限定比较。1.4 周报选择上斜推复测，月报和练前把优先行动给了夹胸。1.5 再收紧了月内主证据、已验证的转折和新实绩与计划行动的对应关系。[1.3 三入口和双视口回放](../artifacts/muscle_judgment/selection/v13-browser/real-browser.json) · [1.4 三入口和双视口回放](../artifacts/muscle_judgment/selection/v14-browser/real-browser.json)

| 真实浏览器版本 | 周报模型 | 月报模型 | 练前模型 | 首次请求 |
| --- | ---: | ---: | ---: | --- |
| 选择 1.3 | 85.291 秒 | 94.184 秒 | 102.097 秒 | 每入口 1 次，均签发 |
| 选择 1.4 | 77.126 秒 | 77.131 秒 | 82.235 秒 | 每入口 1 次，均签发 |

### 同原文配对与撤权

1.4 的两份 J15 首答保持全胸目标和六段原文的标识、正文散列与出站散列一致。两份均覆盖 3 个动作、6 个实际训练日、18 个工作组。退步案由同条件平板卧推 60 kg、RIR 2 的 13、12、11、10、9、8 次和原顺序上斜推的 13、12、11、10 次支持。夹胸在旧器械四场均为 8 次，换器械后为 12、13 次。模型把夹胸的差异选为跨器械反例，使用 Coratella 的方法段限制比较。持平案的平板卧推六场均为 9 次，原顺序夹胸四场均为 12 次，模型仍保留夹胸换序时的可比性限制。两案均为中等把握，首次签发分别为 97.522 和 87.099 秒。[退步周报](../artifacts/muscle_judgment/selection/j15-decline.md) · [持平周报](../artifacts/muscle_judgment/selection/j15-stable.md) · [原组和出站原文散列](../artifacts/muscle_judgment/selection/v14-cli.json)

Coratella 的要求用于检查器械、记录条件和任务是否对齐。Ribeiro 研究的是受训男性进行短间隔胸部三联组，原文用于解释比较受协议约束。个人上斜推 11 月 16 日与 23 日后置时的 9 次和 8 次，来源于个人已完成训练。两项文献均未提供该人的因果结论。正反例的每句方法依据可从报告按段落回查，模型读到的 Steele 与 Mitter 段落未在这组结果中被当作支持。[原文与实际用途](muscle_judgment_sources.md)

J09 的 1.3 真模型对照将 18 条原组保持不变。对照和撤去顺序段请求的个人证据包散列均为 `293bc460bece3b96279d4a3521b34a9effbca6c56ca5fe90fe6ad4ed4a8e72ed`。只移除 Ribeiro 两段后，出站由 6 段减至 4 段，其余原文标识和散列一致。两次均签发改善、中等把握，方法引用由顺序协议切换到 Coratella 的条件对齐，仍保留相同的近期原组反例。撤掉必要的特异性原文则没有模型调用。此对照使用独立库已获准的替代原文，S7 的 1RM 错任务以及 R4 端点未授权在真实资料盘点中分别保留。[控制、撤权和时间回执](../artifacts/muscle_judgment/selection/v13-secondary.json)

J07 的 1.3 真模型周报、练前和下一月服务依次真实签发改善、改善、退步。保存只更新证据，模型调用为零。月末支持包括 12 月 8、15、22 日六个新增推举原组，变更引用 12 月 22 日的平板卧推 6 次。该次签发方向从改善转到退步，但模型原始变更标签仍填“减弱”。另一次练前已选择按原顺序复测上斜推，原始变更引用仍给了同时新录的平板实绩。1.5 的变更文字显示实际方向、实际引用和是否有新增原组。[新增实绩首答和冻结回执](../artifacts/muscle_judgment/selection/v13-secondary.json) · [受控旧报告逐字节校验](../artifacts/muscle_judgment/followup-reversal.json)

### 基础报告续测

`ac24241` 在关闭端点的个人规模 Chromium 复跑中，使用 11,680 条合成身体采样、1,672 原组、每项 1 次冷操作及 30 次热操作。冷周报生成 10.707 秒，热 p95 1.398 秒，冷重开 1.156 秒，热重开 p95 0.794 秒。冷月报生成 15.168 秒，超过 15 秒预算约 0.168 秒。月报热生成 p95 1.487 秒，冷重开 1.100 秒，热重开 p95 0.781 秒。已发布基线的手机周报首屏欠项在这一轮仍可复现。真实模型耗时独立计量。[个人规模原样本与预算回执](../artifacts/muscle_judgment/selection/v14-personal-performance.json)

### 月内原组与行动对应的复验

`9a2c33a` 的真实周报以 10 月 19 日至 11 月 23 日的平板卧推记录解释跨周改善。真实月报把 11 月内的同条件平板轨迹选为主要依据，从 11 月 2 日的 9 次到 23 日的 11 次，保留前置基线和上斜推后置的反例。两份报告均选择上斜推按原顺序复测。月报清楚说明，比较所用组已出现在此前输入。练前首答选择表现维持的夹胸作为顺序反例，又把行动与变更引用给了平板，被签发校验拒绝。真实周、月出站分别耗时 81.196、92.293 秒，练前首答在 79.929 秒返回。[周报原文](../artifacts/muscle_judgment/selection/v15-browser/real-week.md) · [月报原文](../artifacts/muscle_judgment/selection/v15-browser/real-month.md) · [首答与双视口回执](../artifacts/muscle_judgment/selection/v15-browser/real-browser.json)

同一版本的独立 J05 夹具由真实模型选出 11 月 1 日、16 日、25 日的三组平板卧推，依次为 8、12、8 次。月内先升后降。模型同时把整个部位签为“暂无法判定”，把握有限。一次出站，正式服务签发耗时 90.727 秒。[月内转折真实正文](../artifacts/muscle_judgment/selection/v15-month-turn.md) · [模型选择和原组回执](../artifacts/muscle_judgment/selection/v15-cli.json)

J07 的 1.5 周报签改善，后续月报签退步。月报正文显示先前和当前方向，并列出 12 月 22 日的 6 次平板卧推。练前首答未通过行动和新原组的关联校验。两版反转中的原始变更标签均为“减弱”。[1.5 三次服务首答](../artifacts/muscle_judgment/selection/v15-secondary.json)

`9a2c33a` 的全量 pytest 实跑 3,305 项，0 失败、0 跳过。受控 Chromium 双视口复跑共有 7 次模型请求，三入口签发、背部盲例、原组、原文、旧版回放及下载均通过。另跑撤回同意、坏 JSON、陌生引用、请求超时和断线五种降级，并验证每份历史下载和初次签发字节一致。受控训练保存和历史重开为零次模型调用。[全量测试](../artifacts/muscle_judgment/selection/v15-pytest.json) · [三个入口](../artifacts/muscle_judgment/selection/v15-controlled/browser.json) · [旧版回放](../artifacts/muscle_judgment/selection/v15-controlled/legacy.json) · [转折](../artifacts/muscle_judgment/selection/v15-controlled/turning-month.json) · [故障降级](../artifacts/muscle_judgment/selection/v15-controlled/failures.json)

| 受控浏览器视口 | 周报生成 | 月报生成 | 练前事实 | 练前研判 | 保存实绩 | 重开既有周报 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1440 px | 2.726 秒 | 2.522 秒 | 0.813 秒 | 1.516 秒 | 0.466 秒 | 1.126 秒 |
| 390 px | 2.791 秒 | 3.018 秒 | 0.866 秒 | 1.477 秒 | 0.407 秒 | 1.205 秒 |

### 交付代码与三个正式入口

产品代码 `126ae73777d0fa35cd7617ada43f6aafa45ee717` 在隔离合成数据上使用相同 Qwen3.6 35B 文件、种子和授权原文。选择模式中，模型作出整个部位的方向和把握，选择主要依据、独立补充、反例与方法。服务根据支持项的实际动作覆盖注明研判范围。在已有获准方法、同器械及设置、实绩确有差异、最新组确实恢复计划顺序时，练前的顺序复测须在这些实绩及计划动作中选择。月报主依据涵盖足够的同条件月内原组时，历史作为参照，月内峰谷可以回查实际中点。[运行参数、权重散列和各版 SHA](../artifacts/muscle_judgment/selection/run-manifest.json)

| 正式入口 | 1440 px 首答及签发 | 实际依据 |
| --- | --- | --- |
| 11 月 29 日周报 | 一次真实请求，81.064 秒，签发胸部改善 | 平板卧推 10 月 19 日至 11 月 23 日的 8 到 11 次为跨周依据。最近上斜推后置后 9 到 8 次列为例外。 |
| 11 月 30 日月报 | 一次真实请求，84.930 秒，签发胸部改善 | 主证据从 11 月 2、9、16、23 日的平板卧推 9、9、10、11 次重读，保留上斜推的顺序反例。变更说明明确各组已在先前输入出现。 |
| 12 月 2 日练前 | 一次真实请求，86.712 秒，签发胸部改善 | 变更引用 12 月 1 日恢复第 2 项的上斜推 20 kg × 10 次、RIR 2。首项行动为按原顺序用相同器械和设置做上斜推，记录次数、余力及实际顺序。同条件仍回落会削弱顺序解释。本项无需新增数值。 |

练前事实在 0.783 秒可见，签发建议在 88.443 秒可见。阶段用各自唯一截止，12 月 1 日原组只进入练前。390 px 重开两份真实签发的报告，保留同一份练前结果，回查获准段落和 11 月 23 日修订 2 原组，真实下载分别为 33,209 和 37,630 字节，与桌面下载及各自冻结正文一致。打开历史、切换视口、阅读和下载的追加模型调用为零。实际浏览器正文中的周、月行动均选择平板同条件复测。[真实周报](../artifacts/muscle_judgment/selection/v16-browser/real-week.md) · [真实月报](../artifacts/muscle_judgment/selection/v16-browser/real-month.md) · [真实练前建议](../artifacts/muscle_judgment/selection/v16-browser/real-pretraining.txt) · [实际浏览器、出站与下载回执](../artifacts/muscle_judgment/selection/v16-browser/real-browser.json)

1.6 的独立 J05 首答再次签发同月 8→12→8 次的峰值，模型仍把整个部位判为“暂无法判定”。J15 的两份首答再次分别签退步和持平，夹胸的两套实际器械或换序条件均随原组发布。J03 的 1.5 上胸完整例签退步，引用同条件上斜推 12 到 8 次和夹胸 12 到 7 次，列平板换器械为例外。只改目标时，模型对原序上斜及夹胸签持平，保留后移下滑。只改平板器械条件时，模型只用第二套器械内的平板实绩作为改善依据。J14 的控制及调序首答均签改善，另有条件反例、留出背部例和软件恶意备注对照。[1.6 J05／J15 审计](../artifacts/muscle_judgment/selection/v16-cli.json) · [J05 已签发月报](../artifacts/muscle_judgment/selection/v16-signed/month-turn.md) · [J15 已签发退步](../artifacts/muscle_judgment/selection/v16-signed/j15-decline.md) · [J15 已签发持平](../artifacts/muscle_judgment/selection/v16-signed/j15-stable.md) · [J03 条件与目标消融](../artifacts/muscle_judgment/selection/v15-secondary.json) · [J14 调序和留出首答](../artifacts/muscle_judgment/selection/v11-secondary.json)

最终代码全量 pytest 通过 3,307 项，0 失败、0 跳过。Ruff、工作台 JavaScript 语法和 Git 差异检查通过。受控 Chromium 的 1440 和 390 px 均重跑正式入口、冻结阅读、下载、退化、合法候选及原组定位。Phase 4 审计五项和复审亦在两个宽度复验通过，分别保留浏览器回执。[全量 pytest](../artifacts/muscle_judgment/selection/v16-pytest.json) · [受控三入口](../artifacts/muscle_judgment/selection/v16-controlled/browser.json) · [旧版](../artifacts/muscle_judgment/selection/v16-controlled/legacy.json) · [降级](../artifacts/muscle_judgment/selection/v16-controlled/failures.json) · [转折](../artifacts/muscle_judgment/selection/v16-controlled/turning-month.json) · [Phase 4 五项](../artifacts/muscle_judgment/selection/v16-phase4-audit-browser.json) · [Phase 4 复审](../artifacts/muscle_judgment/selection/v16-phase4-reaudit-browser.json)

最终基础报告使用关闭模型的等核并行对照。基线 `499c2db` 和候选 `126ae73` 的月报冷生成分别为 16.145 与 16.136 秒，两份均出现相近的 15 秒预算超限。周报冷生成分别为 11.190 与 11.707 秒，仍在预算内。候选周／月热生成 p95 为 1.375／1.355 秒，冷重开为 0.959／0.916 秒，热重开 p95 为 0.667／0.667 秒。此前两次候选复跑的月报冷生成是 15.168 和 15.176 秒。各次证据保留实际主机负载、独立的模型耗时及冷、热样本。390 px 基础周报的完整首屏欠项在并行对照中两版均复现。[同载基线与候选的 1 冷＋30 热样本](../artifacts/muscle_judgment/selection/v16-personal-browser-comparison.json)

独立抗阻训练评审仍为 0 位。真实模型验收只使用隔离训练与获准的出版社原文，真实用户库仅核对资料、版本和用途状态。[工作区来源与授权](muscle_judgment_sources.md)

### 12 月末复判的正式复验

J07 的 1.6 周报及练前真实首答均签发改善。12 月 1 日新原组进入练前变更与上斜推行动。12 月末首答引用 12 月 8、15、22 日的同条件下降，但为单调轨迹填写不存在的谷值，因而未签发。

交付产品代码 `d918cdbcf8726f2831b434a9878fd6e626df4e94` 只在月内实际原组确有可核对峰谷时提供转折选项。复验复制同一隔离库，沿用已签发的真实周报和练前结果。模型、参数、提示、个人记录、授权原文完全一致，出站 Schema 只有转折字段变化。新月报的一次真实请求首答仍选退步，转折字段为空，报告通过校验，明确显示原判断改善、本次退步，以及 12 月 22 日的 6 次平板卧推。原模型的变更标签仍为“减弱”。此次请求签发耗时 36.421 秒。重开旧周报模型调用为零，下载字节一致。[1.6 三次首答](../artifacts/muscle_judgment/selection/v16-secondary.json) · [1.7 首答与唯一请求字段变化](../artifacts/muscle_judgment/selection/v17-j07-change-proof.json) · [已签发 12 月末月报](../artifacts/muscle_judgment/selection/v17-signed/j07-followup-month.md) · [新月报逐案审计](../artifacts/muscle_judgment/selection/v17-month-reissue.json)

同一交付代码对 11 月的独立夹具仍能签发 8→12→8 次的真实月内峰值。模型从可核对的三份原组中给出 11 月 16 日的转折并保留部位方向的不确定性。[已签发拐点正文](../artifacts/muscle_judgment/selection/v17-signed/j05-month-turn.md) · [1.7 拐点首答](../artifacts/muscle_judgment/selection/v17-cli.json)

受控 Chromium 使用历史基准工作树和隔离的出版方原文准备目录。同一浏览器脚本在更换参数后走已授权的真实回环端点。测试与模型签发均在 Asia/Shanghai 时区，模型密钥沿用现有环境设置。

```bash
export PYTHONPATH=src:.:tools:tests/training
export HEALTHZIP_AI_MUSCLE_JUDGMENT_SCHEMA=selection
python -m pytest -q tests/unit/test_muscle_selection.py tests/unit/test_muscle_judgment_model.py tests/training/test_muscle_judgment_evaluate.py
python tests/training/muscle_judgment_browser.py --baseline-root "$baseline_root" \
  --public-sources "$publisher_sources" --output "$controlled_evidence"
python tests/training/muscle_judgment_browser.py --public-sources "$publisher_sources" \
  --real-endpoint "$isolated_model_endpoint" --real-model "$isolated_model_name" \
  --real-timeout 120 --width 1440 --output "$live_evidence"
python tests/training/muscle_judgment_real.py --public-sources "$publisher_sources" \
  --case J05-turn --case J15-reverse --case J15-stable --output "$live_case_evidence"
ruff check --no-cache src app.py tests tools
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check 499c2db9347be0dff86393548679004b0784f6dd
```

交付代码全量 pytest 在十二个隔离分片运行 3,308 项，0 失败、0 跳过，收集及实际执行节点一致。Ruff、JavaScript 语法及 Git 差异检查通过。交付代码在 Chromium 两种视口再次验证受控三入口、旧版回放、峰值和降级。实际模型三入口与双视口真实回放见上一节。[交付代码全量 pytest](../artifacts/muscle_judgment/selection/v17-pytest.json) · [受控浏览器](../artifacts/muscle_judgment/selection/v17-controlled/browser.json) · [旧版回放](../artifacts/muscle_judgment/selection/v17-controlled/legacy.json) · [拐点](../artifacts/muscle_judgment/selection/v17-controlled/turning-month.json) · [降级](../artifacts/muscle_judgment/selection/v17-controlled/failures.json)
