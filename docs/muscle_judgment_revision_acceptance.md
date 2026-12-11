# HealthZIP 肌群教练研判修订验收

验收日期为 2026 年 12 月 9 日，时区为 Asia/Shanghai。远端目标分支为 `DonJonMao/apple:feat/healthzip-product-redesign`，实际起点为 `bad9074cddd4e7348bc4b6abcca50a267439b2bc`，续验起点为 `efb30361f22d90dab85738953dd509a2c07a1d96`。主体修订提交为 `9bff8ff6911015ad504e3eb0b8a8f86b23f4b49c`，独立 J07 受控复验为 `f5f732f`，练前取舍理由为 `5bbaa3d9dd882e196e85cc59fa3ed063ed275233`，最终受验产品提交为 `a7e7fda1fdc5aeca5246632668d8f4a91f456259`。本地原检出停在 `499c2db`，含未跟踪文件，全部改动和合成训练在隔离工作区运行。 [验收工件](../artifacts/muscle_judgment/revision)

## 同计划实绩对照

**2.4.0 的 A/B 首答均正式签发，首要动作由上斜哑铃卧推切换为杠铃平板卧推。** 计划、目标、前序周报和获准原文均相同。分叉后的五组实际次数是唯一训练输入差异。

| 对照项 | A | B |
| --- | --- | --- |
| 有效计划 SHA-256 | `4c498eb2f61838f0c02a70420e1e0aa0c43b1e0aa3a06502bdbbc37dd2d72753` | 同 A |
| 实际出站计划 SHA-256 | `ff60db813a4160c464c7f3e7b371d3c8dea276cff45e28f4bd59d6c7e865ce58` | 同 A |
| 依次核对的六个来源版本、Span、原文字节及顺序 SHA-256 | `006696a86a566f7584c8d410a096b714ae85ca95729183cbe7ed86e2071ba870` | 同 A |
| 固定模型 | Qwen3.6-35B-A3B，GGUF `ac0e2c1189e055faa36eff361580e79c5bd6f8e76bffb4ce547f167d53e31a61`，llama.cpp b13082，selection 2.4.0，temperature 0.1，seed 41213，推理预算 240 | 同 A |
| 共用冻结前序 | 周报 `eedefb8534c18e58e7c1d9010bdaee4511595fd6190d636f6a6faef851d7e4e0`，平板可比实绩持平，建议核对平板稳定性 | 同 A |
| 决定性新增实绩 | 平板三场均为 10 次。上斜恢复第二项后 11/30 为 8 次，12/03 为 7 次。12/03 原组 `4f8f015c-ecee-54e7-b896-dc36fb418cb2`，修订 2 | 平板 11/26、11/30、12/03 为 9、8、7 次。上斜恢复第二项后两场均为 10 次。12/03 平板原组 `ce04fd16-c615-527c-b4af-a015dc42be25`，修订 2 |
| 实选首要行动及核对理由 | 上斜哑铃卧推。恢复原位置后差异仍在，单凭顺序难以解释。沿用原器械、位置和设置，记录次数、余力和实际顺序 | 杠铃平板卧推。可比首组连续下降，沿用器械、设置和组位记录次数、余力及顺序，核对差异是否重现。上斜已回到先前实绩，留作后续观察 |
| 首答正式签发 ID | `0fdacdaf5ad5f09ecd020cc1522e62ee46fad7e907e62f53ecc1dcb0d05ec3b4` | `6428266128a1ae7e0d3729632624767279a2ab0f5d474790bba0ce20bf4588bb` |
| 首答／计划事实可见／建议可见（秒） | 117.324／0.512／118.937 | 118.925／0.484／119.932 |

A、B 各自有一次真实的练前出站调用。训练保存和冻结重开均追加零次调用。两边都能打开首选动作的新原组与许可原文。1440 px 首次签发，390 px 冻结回放。共用周报每次下载均为 29,881 字节，SHA-256 为 `a02d085e89d16801bb1a305623a088cc62938ad770882c1f17e034f1e3e6c6d4`。两份首答都用「留作另一项观察」收尾。具体取舍还需结合首选实绩、备选实绩和展开的顺序变化理由阅读。

[真实 A 练前正文](../artifacts/muscle_judgment/revision/paired-real-r5-A-pretraining.txt) · [真实 B 练前正文](../artifacts/muscle_judgment/revision/paired-real-r5-B-pretraining.txt) · [完整配对首答、出站摘要和实际签发](../artifacts/muscle_judgment/revision/paired-real-r5.json) · [两个视口展开变化理由及原组](../artifacts/muscle_judgment/revision/paired-real-r5-expanded-reader.json) · [共同周报旧下载](../artifacts/muscle_judgment/revision/paired-real-r5-common-week.md)

**两个盲对照均以首答正式签发。** B 的行序对照仅反转出站原组顺序。原组、语义字段和 Schema 哈希一致，103.745 秒首答仍选平板，上斜仍为备选。势均力敌的对照中，两项原位置的可比实绩均从 10 次降至 9 次。112.717 秒首答选择先按同条件核对平板，方向只限平板实绩，也保留上斜下降及顺序变化的依据。两项均独立调用一次，冻结回放追加零次。 [对照签发与原组核对](../artifacts/muscle_judgment/revision/paired-real-r5-audit.json)

## 早期合同的首答

**2.2.0 的决定性对照未通过。** 两份真实首答均通过发布校验，首要动作均为杠铃平板卧推。B 符合预先登记的首选，A 已识别上斜原顺序下的下降，仍把它放在备选。受控模型可以分别选择上斜和平板，并通过同一正式发布链。

| 对照项 | A | B |
| --- | --- | --- |
| 同一有效训练计划 SHA-256 | `4c498eb2f61838f0c02a70420e1e0aa0c43b1e0aa3a06502bdbbc37dd2d72753` | 同 A |
| 实际出站计划 SHA-256 | `ff60db813a4160c464c7f3e7b371d3c8dea276cff45e28f4bd59d6c7e865ce58` | 同 A |
| 源版本、Span、原文字节及顺序 SHA-256 | `006696a86a566f7584c8d410a096b714ae85ca95729183cbe7ed86e2071ba870` | 同 A |
| 固定模型与端点 | Qwen3.6-35B-A3B，GGUF `ac0e2c1189e055faa36eff361580e79c5bd6f8e76bffb4ce547f167d53e31a61`，llama.cpp 13082，selection 2.2.0，temperature 0.1，seed 41213 | 同 A |
| 一致的前序研判 | 周报 `85d7fdef55a9b63adaeaafa4a914062bdcc7a20ed94cb902aa5aed0d6bc59166`，平板可比实绩持平 | 同 A |
| 决定性新原组 | 平板 11/26、11/30、12/03 都是 10 次。上斜恢复第二项后，11/30 为 8 次，12/03 为 7 次 | 平板 11/26 为 9 次，11/30 为 8 次，12/03 为 7 次。上斜恢复第二项后，11/30、12/03 均为 10 次 |
| 模型实选及理由 | `V2` 平板。维持同条件复测，检验稳定表现能否维持。将同位置仍下降的上斜列为 `V6` 备选 | `V2` 平板。按相同器械、设置和组位复测逐次下降。将同位置实绩恢复的上斜列为 `V7` 备选 |
| 正式签发 ID | `09f8318e36027173091e97cc8cd321eb6de877d7b2b1a15f43230ac81ff671f0` | `43a807bed2223179f031fa2e53727eb6964558c29ec69e3ef446fa360d9cbec5` |
| 首答／事实可见／建议可见（秒） | 108.702／1.153／110.838 | 118.893／0.472／120.024 |

[真实 A 练前正文](../artifacts/muscle_judgment/revision/paired-real-r3-A-pretraining.txt) · [真实 B 练前正文](../artifacts/muscle_judgment/revision/paired-real-r3-B-pretraining.txt) · [真实首答、原组和来源回执](../artifacts/muscle_judgment/revision/paired-real-r3.json) · [受控双视口](../artifacts/muscle_judgment/revision/paired-controlled-r3.json)

相同计划下，模型从 A 的单动作持平改为 B 的单动作退步，也改变了首要行动的理由。两次首要动作均为 `psa.ex.barbell_bench_press`。A 当场打开的 12 月 3 日平板原组在两边使用同一个合成记录身份 `ce04fd16-c615-527c-b4af-a015dc42be25`，修订 2，分别记录 10 次与 7 次。A 的上斜备选可追溯到恢复原位的两次新实绩，具体组身份与修订在回执的 `new_originals` 和 `judgment.personal_refs`。共同周报的 Markdown 为 29,881 字节，SHA-256 为 `a02d085e89d16801bb1a305623a088cc62938ad770882c1f17e034f1e3e6c6d4`，重开及旧下载追加推理为零。 [提交版阅读器](../artifacts/muscle_judgment/revision/paired-real-r3-final-reader.json)

合同 2.1.0 的真实 A/B 同样签发平板优先，且只换资料行序的对照改变了优先动作。合同 2.2.0 将可比计划位置的事实放在候选之前，保留顺序反证、不同动作比较和两项合法首要行动。未按预登记答案重抽。 [2.1.0 全部首答](../artifacts/muscle_judgment/revision/paired-real-r2.json)

2.2.0 的行序对照仅反转 B 的原组对象排列，事实与 Schema 哈希仍相同，87.002 秒首答仍选平板，备选仍为上斜。势均力敌对照在 108.695 秒签发，把退步结论限定于所选平板任务。A 与 B 在 1440 px 首次签发，并在 390 px 回放同一签发结果。共用周报及原组、动作顺序、方法链接均随回执核对。提交版阅读器还从 390 px 的「查看旧回顾」重新打开两份真实签发。模型看到的原文为按相同顺序排列的六个片段。完整版本、Span、字节哈希、编排、来源授权用途和后续记录修订可在首答回执逐项对照。

共同历史在 11 月 23 日截止。此前平板四场均为 10 次。上斜在原位置时两场均为 10 次，移至第三项后两场均为 8 次。真实模型在共同周报选了平板卧推作为当时的观察动作，判断仅涵盖平板的可比实绩。分叉后的实绩用正常会话和组事件录入，实际动作位置通过训练排序事件保存。草稿计划仍为平板、上斜、夹胸。共同签发之后才保存分叉事实，各分支独立签发，输入按当地时间重放。

第一版合同的真实共同周报首答在 90.878 秒返回。它给出了可核实的平板持平实绩，也把一条夹胸不可比的附带观察列入支持，并混用了上斜备选行动的顺序依据。发布门禁拒绝该首答。修订版把可执行动作、方法、位置、基线和可用候选绑定到同一观察选项，明确附带实绩在单动作结论中的角色，重新登记为提示版本 2.1.0。旧首答和单独的 J07 三入口首答均保留。 [首次共同周报拒绝回执](../artifacts/muscle_judgment/revision/first-contract-rejected.json) · [首次 J07 首答](../artifacts/muscle_judgment/revision/real-j07-first-contract-rejected.json)

## 练前取舍合同 2.3.0

续验起点为 `efb30361f22d90dab85738953dd509a2c07a1d96`。在启动新一组真实首答前提交合同与定向回归 `5bbaa3d9dd882e196e85cc59fa3ed063ed275233`。2.2.0 的 A 已识别恢复原位置后的上斜差异，仍选择了验证稳定的平板。原合同只要求输出首选及备选的标识，用户能看到各自动作理由，难以知道当天为什么要把一次专门核对用在首选上。新合同要求模型在两个动作之间明确填入优先理由及暂缓理由。程序核对理由与选项所引实绩是否吻合，再在工作台呈现。选项及竞争范围仍由实际计划、原组和许可约束，选择由模型提交。

受控回归验证相同输入可合法签发稳定动作或有变化的动作。普通 JSON、普通结构化及 selection 都会拒签缺失理由、串用选项理由或虚构暂缓理由的答复。原方法资料用途、数值候选确认和首工作组边界均走现有发布路径。月报比较仍按原冻结口径和原组，练前理由合同仅用于当场优先行动。

2.3.0 的 A、B 首答分别签发上斜和平板优先。行序盲对照也选择平板，却把「还有待查的问题」配给了已有重复稳定实绩的上斜选项。104.613 秒首答被服务端拒签。势均力敌对照首次调用在 98.440 秒时由后端中断，实绩与冻结历史仍可读。 [2.3.0 全部真实首答](../artifacts/muscle_judgment/revision/paired-real-r4.json) · [2.3.0 双视口展开变化理由及原组](../artifacts/muscle_judgment/revision/paired-real-r4-expanded-reader.json) · [2.3.0 受控配对](../artifacts/muscle_judgment/revision/paired-controlled-r4.json)

2.4.0 在复验前提交。出站 Schema 按具体观察选项及其合规理由组合组织，防止把同一动作的一个观察理由填给另一个观察。合法选择、提示正文、合成历史、来源和模型配置沿用上轮。证据不足时的备选措辞改为先记录执行条件，专项复测时核对可比原组。新增九项用例覆盖三个传输模式的合法签发与错配拒绝。此前出现的错配，可在旧 Schema 下独立复现。

## 功能与实测

| 编号 | 核对内容与回执 |
| --- | --- |
| C1.1 | 在基线复现两条上升轨迹被普通 JSON 和普通 Schema 发布为退步。新增三模式双向反例，覆盖相反方向、错误连续趋势和旧自由文字合同。结构化冲突会落下对照身份、原组、修订、值与可接受的事实类型。工作台及下载只呈现拒绝状态。 |
| C1.2 | 首末 8→9 可成立，8→12→9 的连续上升被拒。跨器械对照独立保留，缺失 RIR 和休息时长标为未知。时长和距离用秒与米回读。 |
| C1.3 | 同一混合实绩可表达有根据的进步、退步或证据不足。三次同条件实绩可支持持平。也覆盖有明确任务与单位的个人复测记录。 |
| C1.4 | 拒绝标题与所选主证据冲突、两个判断不同的自由正文、未知引用和无关方法。普通实绩请求剔除仅适用于实测 1RM 的适用条目。程序核对事实和授权，来源方法在个案中的适用程度由模型选用并保留人工科学复审。 |
| C2.1 | 同一含恢复顺序证据的 J07 型受控请求允许平板、上斜分别签发。验证出站可选集合和实际发布。新增实绩、反证和当场行动可分别引用不同动作。 |
| C2.2 | 工作台显示模型所选行动及最有竞争力的备选。所选顺序复测引用计划动作、同器械、原位置和获准顺序方法。多部位分别标记本部位的优先行动。 [受控工作台及原组](../artifacts/muscle_judgment/revision/controlled-formal-browser-r5.json) |
| C2.3 | 覆盖陌生行动、串用原组或候选、虚构公斤、疼痛、缺规则、缺单位、撤权、实际工作组开始、重复请求及实绩保存。 [候选回执](../artifacts/muscle_judgment/revision/controlled-candidate-protection.json) · [降级回执](../artifacts/muscle_judgment/revision/controlled-degradations.json) |
| C2.4 | 2.4.0 真实 A/B、行序对照和势均力敌对照均通过。分别保留各合同的首次回答、拒签和降级记录。首要行动按签发身份判分，取舍理由结合行动和展开依据核对。 [真实配对](../artifacts/muscle_judgment/revision/paired-real-r5.json) · [受控配对](../artifacts/muscle_judgment/revision/paired-controlled-r5.json) |
| C3.1 | 插入 0、11、12、30 份无关报告与同截止多版本，均选到正确且稳定的前序。 |
| C3.2 | 同期间至少 12 份无关回顾。覆盖周报到练前、练前到月报。月报重新读取原组。 |
| C3.3 | 交错用户、目标、结局、上下文、来源、时区及记录可见时间。冻结新录入、更正、撤回的修订和身份。更换最近有效前序可使缓存失效。 |
| C3.4 | 读取升级前冻结结构。重复签发按请求合并，历史打开追加模型调用为零。查询筛选指向小报告头、已签发回顾和入选的单份详情。 [SQLite 查询计划](../artifacts/muscle_judgment/revision/prior-query-plan.json) |
| C4.1 | 普通 JSON、普通 Schema、selection 各自验证两个方向的反转。旧合同把反转写成增强或减弱时明确拒绝。采用新合同后，前后方向及反转由程序派生。 |
| C4.2 | 同向时把握可以下降。反转可以伴随把握下降。覆盖持平、首次形成方向和当前证据不足。未签发有独立状态。 |
| C4.3 | 同一部位前序按目标、结局、局部范围和可见性检查。没有形态实测的训练部位始终显示未测量。 |
| C4.4 | 受控复验从最近有效练前比较，签发同口径「方向反转」。真实历史重签在固定旧来源授权和原组上完成，模型把新方向收窄至平板卧推，从原多动作改善转成单动作退步，并引用 12 月 22 日平板 6 次。程序按实际口径差异显示「本次判断范围与前序不同」。真实重签与双视口回放通过。同口径的方向反转由受控复验覆盖。旧周报、旧月报和新月报重开零调用，下载逐字节相同。 [受控反转](../artifacts/muscle_judgment/revision/controlled-j07-reversal.json) · [真实首答与新旧下载](../artifacts/muscle_judgment/revision/real-j07-reissue-r3.json) · [真实新版月报](../artifacts/muscle_judgment/revision/real-j07-reissue-r3-month.md) · [新旧双视口下载](../artifacts/muscle_judgment/revision/real-j07-history-browser-r3.json) · [直接核对界面方向和口径](../artifacts/muscle_judgment/revision/real-j07-headline-browser-r3.json) |

## 回归、浏览器与计时

定向回归包括三个传输模式、来源许可、练前两种合法选择、历史时间口径和签发保护。2.4.0 全量按确切节点分为 13 个隔离进程，3,370 项通过，0 失败，0 跳过。代理例外补齐后，旧网络授权正对照复测通过。依赖实时时钟的总览用例独立分片执行。Ruff、工作台 JavaScript 语法和 Git 差异检查通过。 [2.4.0 全量节点与分片回执](../artifacts/muscle_judgment/revision/pytest-r5.json) · [2.3.0 的 3,361 项回归](../artifacts/muscle_judgment/revision/pytest-r4.json) · [四项基线复现](../artifacts/muscle_judgment/revision/baseline-reproductions.json)

百万条报告使用 1,000,001 条合成身体记录和 10,000 个实际工作组。向冻结内容写入中注入失败后，四张签发表均回到零。同一请求重试只签发一份完整报告，保留 33,458 个冻结对象。下载 6,390,240 字节，保留原组与身体记录定位。 [回滚与重试](../artifacts/muscle_judgment/revision/million-atomic.json)

同一月报另导出 166,488,179 字节的独立审计包，耗时 567.402 秒。在无训练库连接的独立进程从包重建，耗时 191.186 秒。完整冻结报告、Markdown 字节散列与现行冻结对象一致，重建 10,000 个实际工作组。 [独立重建](../artifacts/muscle_judgment/revision/million-offline-rebuild.json)

2.4.0 受控浏览器覆盖 1440 px、390 px 周报、月报和工作台，以及 390 px 背部盲例。核对冻结原组、方法阅读、Markdown、重开、五种降级和旧包兼容。受控 Chromium 为 159.0.8154.6，真实配对 Chromium 为 158.0.8127.18。受控首轮因继承代理而出现本地 502，补齐 loopback 代理例外后复验通过。Phase 4 的五条通路及回查均在两个视口执行，未启用模型。 [受控正式入口及降级](../artifacts/muscle_judgment/revision/controlled-formal-browser-r5.json) · [受控配对](../artifacts/muscle_judgment/revision/paired-controlled-r5.json) · [Phase 4](../artifacts/muscle_judgment/revision/phase4-audit.json) · [Phase 4 复核](../artifacts/muscle_judgment/revision/phase4-reaudit.json)

基线个人冷月报候选与同场对照为 16.136／16.145 秒，均超过 15 秒预算。先前的真实练前事实 0.783 秒可见，建议 88.443 秒可见。 [上轮实测](muscle_judgment_acceptance.md)

本次基础报告关闭模型，使用相同个人规模合成数据的并行等核对照。每项独立测 1 次冷和 30 次热操作。生成从执行按钮到原发现及冻结轨迹完成。重开从确认打开已选历史版本计时。基线与候选冻结下载的字节及哈希相同。旧 390 px 周报首屏欠项仍可复现。

| Chromium 项目 | 基线冷／热 p95（秒） | 候选冷／热 p95（秒） |
| --- | --- | --- |
| 生成周报 | 9.553／1.279 | 10.125／1.323 |
| 生成月报 | 14.059／1.310 | 14.579／1.321 |
| 重开周报 | 1.058／0.833 | 1.002／0.843 |
| 重开月报 | 1.019／0.841 | 0.995／0.799 |

同场冷月报差为 +0.520 秒，本次在 15 秒预算内。原超限和本次历史控件定位调整见回执。 [248 条计时及下载哈希](../artifacts/muscle_judgment/revision/base-report-performance.json)

在两个真实分支保存分叉后的单组实绩，A 为 0.0032–0.0149 秒，B 为 0.0032–0.0159 秒，均为 TrainingService 组事件调用耗时。保存阶段模型调用为零。正式练前事实与模型建议分别按首页计时。与上一轮的 88.443 秒相比，本次 A 的建议可见时间增加 30.494 秒，B 增加 31.489 秒。

## 复跑

使用 Linux aarch64 的 Python 3.11、SQLite、Playwright Chromium 和 Node。测试目录指定到隔离挂载空间。Chromium 及本地 HTTP 服务的代理例外仅含 loopback。真实模型运行使用独立本地 llama.cpp b13082，固定的 35B 权重、种子 41213、temperature 0.1、240 reasoning token 预算。输出只保留模型公开首答和来源身份哈希。知识库按用途检查每个来源的本地、送模、显示和导出权限。

```bash
python -m pytest -q tests/unit/test_muscle_judgment_model.py tests/unit/test_muscle_selection.py
python -m pytest -q tests/integration/test_muscle_judgment_issuance.py tests/integration/test_muscle_judgment_prior.py tests/integration/test_muscle_target_attribution.py
python -m pytest -q
ruff check src tests tools app.py
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check
python tests/training/muscle_judgment_browser.py --baseline-root "$legacy_browser_root" --output "$acceptance/controlled"
python tests/training/muscle_judgment_browser.py --no-legacy --failure-only --output "$acceptance/degradations"
python tests/training/phase4_audit_browser.py --output "$acceptance/phase4"
python tests/training/phase4_reaudit_browser.py --output "$acceptance/phase4-reaudit"
python tests/training/muscle_judgment_paired.py --controlled --controls --width 1440 \
  --output "$acceptance/paired-controlled" --public-sources "$publisher_sources"
python tests/training/muscle_judgment_paired.py --controls --width 1440 \
  --output "$acceptance/paired-real" --public-sources "$publisher_sources" \
  --backend "$loopback_version_and_parameters" --model-weight-sha256 "$weight_sha256"
python tests/training/muscle_judgment_update.py
python tests/training/muscle_judgment_real.py --j07-reissue-from "$frozen_j07" \
  --j07-original-knowledge "$authorized_j07_library" --model-weight-sha256 "$weight_sha256" \
  --output "$acceptance/j07-reissued"
python tools/original_design_million_atomic.py --synthetic "$synthetic_million" \
  --knowledge-root "$isolated_benchmark_knowledge" --output "$acceptance/million"
```

真实模型验收使用合成训练库和准许送往独立端点的最小出版方片段。个人实绩用于解释该合成个案。方法科学审核与真实用户时间外评估仍由独立复审负责。
