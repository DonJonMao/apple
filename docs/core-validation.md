# HealthZIP 核心重写验收与回退记录

本地分支 `codex/healthzip-core-rewrite`。对照程序为 DonJonMao/apple 的 `codex/healthzip-refactor-20261220`，完整起点 `f2066797b9f4a8eb356117b35841c806b1ad67c2`。本次只操作独立工作树、临时 HOME 和合成库。既有分析及 UI 的功能范围不变。分阶段提交、R01–R30 旧错和 C01–C07 对照见[阶段记录](core-rewrite.md)，读写入口和测试文件名见[业务清单](core-capabilities.md)。

## 从输入到历史

1. 用户操作附带最初看到的工作区、启用代次、对象、版本和操作号。Streamlit 的早期回调核对原绑定，工作台按操作号保存不可变请求，按编辑来源保存草稿，手机另存原包、前驱和启用期。换库后先按原请求核对，用户确认的重新提议保留与旧号的关系。
2. 电脑 Python 服务持有写入权。Repository 和 TrainingService 沿用 connection_transaction。嵌套用保存点，只有外层提交。工作台批量加组、手机、旧表单及训练交换共用训练服务与账本的物理行、父子、条件、原请求和回执规则。事务内写当前行、修改前后的原值、作用对象、条件版本及失效标记。旧整数行仍能编辑，历史缺失的 UUID 不猜补。
3. 业务提交封存发布序号，单独的短事务确认可见时间。确认中断时保留原号，不能按“未保存”再录。读取日历、明细、历史版本及签发依据时固定已确认快照。体重编辑允许在原写连接内预览，事务外读者和签发看不到新值。
4. ZIP 在一次受检私有副本上计算摘要、检查并流式解析。JSON 用原字节和批次记录接收结果，JSONL 可以先保存后续有效行，但游标只推进到连续、已确认的字节末尾。来源修订和人工处理决定保留在原表。对同一来源的旧上游写法、结构化键及版本按回执核对，文件顺序不决定覆盖。
5. 来源读取先区分严格历史或当前回顾，再按物理修订、镜像关系、删除标记、待核与人工决定选事实，最后裁剪精确窗口。日历、详情和报告共用选出的身份。指标继续负责区间、分夜、单位和统计。原始接收清单另查，重复批次不会给同一测量加权。工作区与截止时刻参与缓存身份，清单直接查同一快照。
6. 自定义回顾可以重算。正式签发按既有请求、月份及报告 ID 读取原件。原文与新增选择依据分开保存，原签名按签发时的输入核验。公开资料库和私人记录保留各自的持久化边界，授权与引用规则不变。
7. 单文件在同目录暂存核验再发布。CSV 与旁件保留两代证据，主件最后替换。重开先恢复或拒绝不明组合。其他输出不能占用恢复日志和配套路径。默认整库备份验证实际文件和发布前缀，只能恢复到新路径。SQLite、浏览器存储、文件替换和网络回执分别有自己的完成时刻。

## 按原能力核对

依次对应 S0 清单。第三列按业务清单对应行的原 pytest 文件计算通过项数，同一文件可在多行出现，共 1,015 个不同用例。第二列另列专项测试与实测。原命令行提供旧力量 CSV 录入和完整训练交换，逐组交互经过桌面或手机。没有新增一套命令行训练协议。

|能力|已复核的结果和旧路径清理|原测试通过数|
|---|---|---:|
|01 开场、动作、实际组|test_recording。开场重试取原回执，批量定位与组默认值从工作台移到服务。两个同值组有独立身份|72|
|02 草稿、计时、完成、编辑、删除、恢复|test_edit_contract、test_mutations。三入口的成功、过期、重试及撤销效果一致。保留协议翻译和休息事件|35|
|03 冲突、撤销、重送|test_mutations。按作用字段及中间修订复核，后补备注和疼痛不被撤销。值改走再改回也须核对，不能直接撤销|49|
|04 暂停、结束、替换、顺序、目标、器械及条件|test_sessions。冻结子项及模板依据，保留替换前条件。取消只用父修订或当前模板的裁决|59|
|05 目录、媒体、模板和偏好|test_transactions。定义、别名、收藏及器械由目录维护，媒体复用不再提交调用方事务|35|
|06 旧力量、快捷、HTTP、CSV|test_legacy。保留指纹与出现次序，消除零值丢失与 Repository 直接插组，旧 NULL 保持未知|57|
|07 JSON／CSV 交换|test_cli_roundtrip、compare_programs。预览与来源分叉判断保留。写入归账本，损坏包及待核冲突退出 1，正确重试退出 0|76|
|08 桌面本地确认|desktop_confirmations_browser、desktop_recovery_browser。按原依据确认，关闭旧标签不能重写另一标签的队列|30|
|09 Streamlit 提前回调和旧历史|test_forms。原绑定和差量决定内容，拒绝旧代写入，用户输入可取回|59|
|10 日历、活动、详情及历史翻页|test_snapshot。整页读同一视图，去掉异步拼接的月历及事后标记版本。概览证据跳转跟随同一数据入口|34|
|11 手机、丢回执、旧协议|test_phone_protocol 和三套手机浏览器。保留 v1/v2 翻译与依赖，清除仅凭 HTTP 成功或跨代修订号认领的判断|73|
|12 工作区切换与迁移|test_migration_trial。常规回退或分叉仍拒绝。恢复显式验证副本，现库损坏现场保留。切换中断可继续或退回|30|
|13 私人事务和发布|test_transactions。当前使用检查和参数登记等子操作不再提前提交。确认中断保留实际结果，恢复后只生效一次|26|
|14 整库备份|test_backup、rollback_trial。核对路径、物理身份、启用信息及发布前缀，另存恢复库。显式历史备份仍可读|23|
|15 周、月、自定义及交换输出|test_output、test_pair。去掉直接改写目标，验证普通异常、中止及完整重读。保留正常报告、CLI 与交换文件格式|51|
|16 Apple ZIP|test_zip_snapshot。去除按文件名重复打开，验证范围补扫、部分错误、受限解析及整体回滚|22|
|17 JSON、JSONL、目录及 HTTP|test_json_receipts、test_jsonl_cursor、test_import_feedback。拒绝歧义，坏行不能推进前缀，接收反馈按批次统计|70|
|18 身体、主观、营养和状态|test_quality_selection。保留原导入列和状态规则，CSV 存储失败回滚，显式截止日排除未来数据|8|
|19 总览、详情、回顾和诊断|test_metric_selection、test_sample_identity。原观测身份、质量、依据及公式核对，移除页面二次按 UUID 合并和过时的批次缓存|25|
|20 运动、分夜、人工选择|test_fact_windows、test_metric_selection。保留父子运动和主睡眠规则，镜像不撤销声明，10 分钟训练只取区间内两个心率点|87|
|21 练前、建议、身体关联和跟进|monthly_followup_handoff、test_repair_association_training 等。共用历史与原条件，不借用后来才到的记录。保留独立建议与反馈核验|50|
|22 签发、证据和解释|rollback_trial、monthly_reader_routes、product_repair_backend_benchmark。原号重开、原件重建、跳转及重复请求逐项核对|69|
|23 公开知识与授权|另核对 unit/test_knowledge、test_ai_consent、test_ai_client。私人记录不入公共索引，权利撤回和拒绝外发保持生效|31|

## 同起点新旧程序对账

`tests/core_rewrite/compare_programs.py` 先用旧代码生成一次包含原件、未决争议、旧整数行和手机包的库，关闭后复制到两个不同 HOME。两个解释器核对加载路径，固定相同的业务输入、模拟时钟和传输随机标记。25 个检查点包含初始态、手机原操作号重送、旧记录编辑、跨日训练、冲突及裁决、删除撤销、来源修订和交换。每步重开，只读 SQL 按键读取 81 张表（含 sqlite_sequence）的完整列值和原 JSON，逐表比较摘要及调用结果。还查完整性、外键、关联和独立预期。起点发布 ID 原值不变，新随机发布 ID 按序号一一对应，新生成的旧格式实例身份按原指纹对应。业务时间、顺序、精度、来源、缺失值和关联字段原样比较。

* C1 负荷 62.375 kg，RIR 0，跨午夜时间保留 123456 和 654321 微秒。六个可见时点依次为 8 次修订 1、9 次修订 2、9 次且待核、11 次修订 3、删除后不可见、撤销后 11 次修订 5。裁决父子事件同次发布。独立体重来源由 70.125 改为 71.375 kg，删除后无有效样本。
* 场次 A、C 可导出，争议 B 明确列为阻塞。JSON、CSV、配套 JSON 新旧字节相同。分别用空库导回 5 组，重新导入为 5 条重复，接收库重试前后逐表相同。交换不能代替整库备份。
* 预期差异有两类。候选增量反馈新增待核子计数 `review=0`。旧格式交换接收端补记旧组身份、1 条 import_legacy 事件及原回执、2 条作用项、1 次发布、1 条失效和对应版本推进。原版只记旧场身份。先独立验证差异的完整内容及相互引用，再比其余数据。反例 R01–R30 单独按纠错预期验收。未解释差异为 0。

本次 25 步对账摘要为 `fd17de0ade153e3d733f7f43e6ed070d7182d5a3b2528025a1cb97c0c11d018e`。重新生成的工作区身份会变化，每次都用同一份起点核对两个程序。摘要用于辨认这次运行，不能拿来代替两份完整记录的逐项比较。

### 指标与原件的交叉核验

* HRV 两个观测 30 和 60 ms，元数据重排或 JSON 重入后仍为 45 ms、两条。首条可追两个接收依据。步数点 100 步一条，区间 1500 步两条。100 → 110 → 删除只对有证据的谱系生效。VO₂max 更正跨日后再删除，旧时点仍能见 41 和 42。质量检查保留新增、重复、无效三批，删除场次后有效组数为 0。旧签发和人工分夜以原记录核验，镜像不会使旧声明失效。
* 初轮全量复跑原 6509 项有 3 个报告依赖核对失败。选择注释进入原来源行，破坏了原文逐字段相等的约束。改为原文和修订证据分开取，保留原依赖校验工具。随后 6770 项有 1 项失败。六分钟步行估计在详情有修订号，单独读取 W7 时没带，和体重问题一起读才带。现在统计入口明确选择修订，单独或组合查看都能核对本期 445 m、前期 420 m 的原记录。跟进中测量姿势的迟到更正只影响后来的截止点。
* 额外逐窗对账发现，先把同日观测合并再取时段会混入另一时段，周报同期也会丢掉部分日。详情、W2、W6、W7 现按原始观测分期，估计保留原有的支持窗口。以 09 时为界，HRV 和步数前后各取 30、60 一条。另从真实 ZIP 流签发周报，3 月 5 日全天仍是 45 ms 两条，截止当日 09 时的同期为 30 ms 一条，3 月 12 日 09 时为 70 ms 一条。部分日仍不算完整日。只读重开后问题、同期、原记录、修订和冻结对象一致。见 test_metric_selection、test_followup_action_observation_units 和 test_product_repair_backend_benchmark。
* 导出时以报告去覆盖 CSV 主件或旁件、用备份占用 SQLite 日志或选择器路径，原先会破坏恢复条件。现有配套及中断证据保持原样。常规输出限制曾误拦锁内自动升级备份，已让受管升级在持有工作区锁时执行内部复制。真实历史库中断、重试和重开均复核通过。

## 版本迁移与重配

保持 schema 5、迁移修订 18。程序更新本身不轮换启用代次。用各历史提交的完整 src 创建受管库，再由候选版只读、升级和连续三次重开。在 16、17 写版本标记后且事务提交前强制子进程退出，退出码 76。逐表复核原库、选择器、两次自动备份和重试结果。每份含 6 次发布、4 个训练事件，核对 RIR 未知和 0、原上游号 `mobile:alpha:abc:123`、62.00 kg、偏移 330 分钟、原报告 ID 及正文。此组三库工作区身份、代次和发布水位均保持。

|来源提交|修订|起点表数／行数|内部备份数|验证到的变化|
|---|---:|---:|---:|---|
|aaf97c2a|16|79／306|2|新增空 month_archive、month_request，更新版本标记|
|89fd7742|17|81／308|2|只更新版本标记|
|f2066797|18|81／308|0|全表不变，写连接打开改动数 0|

独立别名案例用修订 17 的 Apple ZIP 交替提供和省略同步标识。沿用既有 18 升级语义，保留 5 条原样本、2 次人工裁决，独立的 77 和 78 kg 仍在，80 与 82 kg 重新待核。来源修订和成员数 11 → 13，新增修订 12、13 指向原行 2、3，同属发布 8，已发布前缀 1–7 保留。第二次重开无新增，升级备份等同原库。这项结果限定了上表的适用范围。

另测未来 schema 6 或修订 19 拒绝打开和恢复，数据保持不变。历史脚本用修订 14、15 的合成源检查四处中断、并行升级，另测旧负荷协议、跨月运动、发布中断、时钟异常、空间耗尽和选择器恢复。每个脚本独立临时 HOME。曾将恢复脚本的已启用选择器带入下一脚本，跨库写按预期被拒绝，分开环境后各自通过。

实际 HTTP 丢回执后，从整库副本恢复到新路径，重新启用增加一代。原包收到 HTTP 400，处理 0 项。先核对已有冲突、已成功和缺失项，再配对。前两项取回原回执，未发项只新增一次交付。原库、原包、草稿和正式报告均未改动。

## 写入后回退演练

用旧程序创建起点，再分六个阶段、六个新进程查验，全程禁止解释任务访问网络。关闭合成写端，保存整库、未收回执的手机请求和独立草稿。将切换前备份恢复到新路径，用候选版操作，再从最新整库复制出可丢弃的试写库。

|步骤|逐项核对结果|
|---|---|
|候选写入|新增四场四个有效工作组，60 kg × 8、9、10、12。另加一组并删除，物理行和删除证据仍在。新增 26 个事件、21 个作用项。第二份手机请求 add29 丢失响应，原回执为 11 次修订 1，更正、删除、撤销后是 12 次修订 4|
|重新启动|核对两份原号、摘要、原结果、当前版本、未决冲突和作用对象。重试不增加行。候选库、最新备份、独立试写库初始逐表相同|
|旧程序回退|f2066797 先只读打开试写库，核对原件及回执，再仅在该副本写 old-note。新程序重开得到 27 个事件、22 个作用项，set29 保留 12 次，修订 5，备注为“旧版核对”。重试仍为修订 5|
|旧写入差异|事件、候选组、作用、失效、训练发布、事实发布六表各添一条。组行、版本、序号和 analysis_run 各更新一条，12 月运行的失效时间等于旧程序编辑时刻。其余全表不变，签发和原回执不变|
|另路恢复|由最新备份恢复到另一新路径，核对初始完整副本，启用后仅选择器及启用元数据变化。原代次拒绝，重配后原号重验。仍有 26 个新增事件、21 个作用项，12 次修订 4。旧程序的试写未污染保全副本|

11 月旧件、12 月新件分别含 207、211 个冻结对象，签发所见发布序号为 7、44。按月份、原 ID、原请求重开并由审计包重建，正文原字节、签名、引用和事实依据保持。两份原件、两份月归档、三条月请求，解释任务仅有一次本地合成响应，含四组和一个知识来源，重复核对未再次调用。两份正文的 SHA-256 分别为 `11c303a77adde53ddfd99a72063f7bff52eb17174408d0be43db4677d66d1acc` 和 `c99b3035fc46fb579ba7dc860ea861d19af5c74c6b409702e4925d05e56fa8ea`。

**回退边界**　上述结果证明旧程序可在本例副本读取原件、核对回执和编辑指定备注。其他旧版写入路径的兼容性仍需逐项验证。旧程序可能重扫新版 JSONL 游标覆盖的输入，回退核验期间停止导入。若出现未知差异，停止桌面、导入和接收器，保全最新完整库、客户端存储和草稿，优先前向修复，或只在新路径核验无损迁移。禁止用切换前备份覆盖含新记录的库，发布表不足以重放全部事实。`workspace-resume back` 仅用于尚未完成的工作区切换。恢复后按原操作号逐一核对待发项，不清空旧队列。

## 验收范围与复现

产品和测试候选 `e1ae314dac90806573764ac39b526cf92f2b2626`。最终交付提交仅补验收文档。所有检查在 Linux arm64 上运行，环境版本和每阶段命令见[阶段记录](core-rewrite.md)。以下测试组有交集，按各自口径列出。

|检查|结果|
|---|---|
|原执行包未修改|S0 到 S7 累计通过 7、14、15、23、24、27、37、37。S7 全部 37 条命中。精选 S7 通过 138 项，新增测试与 11 个受影响的原文件合跑 397 项通过，另将新增的 267 项放在同一进程复跑也全部通过|
|干净候选全量 pytest|469 个文件，收集和执行均为 6776 项，原版 446 文件的 6509 项全部保留，新增 267 项。通过 6776，失败、跳过、重复、漏跑及额外执行均为 0|
|Node 和静态检查|原 51 项，现 100 项全过，无跳过或待办。workbench.js 语法、Ruff、git diff --check 均过|
|真实 Chromium 桌面|两个标签、真实服务连接、过期删除、双 Enter、取消、重连、原 UUID 撤销、旧代回调和进程重启均过。重启后原号重试保留 45 kg × 9、RIR 0，只有一次效果。另一组电脑 12、本机 9 可分别核对|
|真实 Chromium 月报跟进|改计划与疼痛、协议缺失、疲劳、正常、漏填、重复、无计划、第三组 8 个场景各一次签发，重开逐字段相等。320、390、1440 三种视口均无横向溢出。定位 14 个原组引用|
|真实 Chromium 手机页面|协议矩阵 8 组、恢复配对 14 组、持久浏览器 5 组。共 13 次冷重启，覆盖离线、发送前退出、丢响应、已提交未清队列、同组争议。正常场景 16 个原号各生效一次。争议组电脑 12、本机 9，独立组 11 可交付，结束仍受阻|
|独立演练|新旧程序分进程对账、受管升级、别名升级、旧程序回退试写和重配全部通过。浏览器使用本机回环地址，断网、响应丢失、退出时机和业务时钟受控。Node 模拟另计|

保留原 pytest 用例名和业务断言。test_analysis_persistence_locking 改在保存点释放时触发交错，并禁止内层提交。test_storage_ownership 核对直接写表的职责已从 Repository 移至账本。旧客户端演练增加争议阻塞及显式裁决。补跑 monthly_handoff_browser 时，原版和候选都无法在 record-controls 找到最近组。按钮已移至 session-review，独立脚本又没继承 pytest 的合成发布时钟，12 月 5 日看不到实际更晚发布的原件。测试改为核对合成发布时间、实际签发及折叠入口，保留原业务判断。浏览器脚本不计入 pytest 收集数。

### 从独立工作树重跑

在已安装项目依赖、Node 20、Playwright 与 Chromium 的候选工作树根目录执行。先把 `PACK` 设为仓库外的解压目录，`CHROME` 指向 Chromium 可执行文件，`PLAYWRIGHT_BROWSERS_PATH` 指向安装浏览器的目录。运行所需的动态库跟随安装环境。以下 Bash 示例只在新临时目录放合成物和历史源码。每个命令分配独立的临时用户目录。

```bash
set -euo pipefail
export PACK="$(cd ../HealthZIP_Codex && pwd)"
trial="$(mktemp -d)"
old=f2066797b9f4a8eb356117b35841c806b1ad67c2
git worktree add --detach "$trial/old" "$old"
mkdir "$trial/r16" "$trial/r17" "$trial/phone"
git archive aaf97c2a src | tar -x -C "$trial/r16"
git archive 89fd7742 src | tar -x -C "$trial/r17"
git archive 0c84cd5c src/healthzip | tar -x -C "$trial/phone"
run_healthzip_trial() (
    local h
    h="$(mktemp -d "$trial/home.XXXXXXXX")"
    env -i HOME="$h" TMPDIR="$h" USERPROFILE="$h" USER=synthetic LANG=C.UTF-8 TZ=Asia/Shanghai \
        PATH="$PATH" PYTHONPATH="$PWD/src:$PWD" XDG_CACHE_HOME="$h/cache" \
        XDG_DATA_HOME="$h/data" XDG_CONFIG_HOME="$h/config" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
        CHROME="$CHROME" PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_BROWSERS_PATH" \
        LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PACK="$PACK" "$@"
)
run_healthzip_trial python "$PACK/gate.py" S7
run_healthzip_trial python -m pytest -q @"$PACK/suites/S7.txt"
run_healthzip_trial python -m pytest -q tests/core_rewrite
run_healthzip_trial python -m pytest -q --collect-only >"$trial/collected"
run_healthzip_trial python -m pytest -q
run_healthzip_trial node --check src/healthzip/ui/strength_component/workbench.js
run_healthzip_trial node --test tests/training/*check.cjs
run_healthzip_trial ruff check src tests tools app.py healthzip
git diff --check "$old"..HEAD
run_healthzip_trial python -B tests/core_rewrite/compare_programs.py --old-root "$trial/old"
run_healthzip_trial python -B -m tests.core_rewrite.rollback_trial "$trial/old"
run_healthzip_trial python -B -m tests.core_rewrite.test_migration_trial "$trial/r16" "$trial/r17" "$trial/old"
run_healthzip_trial python -B -m tests.core_rewrite.alias_trial "$trial/r17"
run_healthzip_trial python tests/training/desktop_recovery_browser.py
run_healthzip_trial python tests/training/desktop_confirmations_browser.py
run_healthzip_trial python tests/training/master_training_browser.py --output "$trial/master"
run_healthzip_trial python tests/training/monthly_handoff_browser.py --output "$trial/month" --chromium "$CHROME"
run_healthzip_trial python tests/training/mobile_matrix.py --output "$trial/matrix" --legacy-root "$trial/phone"
run_healthzip_trial python tests/training/mobile_recovery_browser.py --output "$trial/pair" --legacy-html "$trial/matrix/legacy.html"
run_healthzip_trial python tests/training/phone_restart_browser.py --output "$trial/restart"
git worktree remove "$trial/old"
```

本次全量采用指南允许的逐文件分进程方式，先在根目录收集，再将每个不同文件各运行一次，最多 26 个进程。pytest 的 runtest 日志钩子记录调用阶段和任何阶段的非通过结果。逐项核对收集与执行的 nodeid 多重集合，检查原用例集合仍包含在内，并核对进程退出状态。上例给出同一套件的串行入口。外部包仅用于阶段验收，新增仓库测试独立运行。

## 增删与归属

从起点到交付按 git diff --numstat 统计，包含空行与注释，增删分别列出。没有更改数据库 schema 文件，也没有复制旧程序进仓库。

|范围|文件|增加|删除|净变化|
|---|---:|---:|---:|---:|
|产品合计|61|3560|1920|+1640|
|其中桌面和手机 UI|9|1147|398|+749|
|训练|13|752|374|+378|
|数据库|5|585|345|+240|
|导入|5|415|299|+116|
|分析和质量|11|337|318|+19|
|科学计算和工作流|11|183|92|+91|
|启动、旧入口、知识和报告输出|7|141|94|+47|
|测试与演练|39|6797|12|+6785|
|文档|4|539|0|+539|
|总计|104|10896|1932|+8964|

产品增量主要用于浏览器按项恢复与旧本地状态处理、训练原号和跨修订核对、CSV 双件中断恢复、来源身份与字节进度。新文件 db/sample_identity.py 集中处理来源关系。工作台的批量创建转入服务，Repository 的训练 SQL 移入账本，页面删去重复去重与缓存判断。训练工作台 Python 适配层净减 30 行，training/workbench.py 净减 62 行，db/repository.py 净减 146 行。新增测试中 tests/core_rewrite 占 5380 行，包含独立查询、跨版本进程和故障重现脚本。

保守核对产品搬移。对零上下文差异中每对连续增删块，按行用 SequenceMatcher 关闭自动忽略高频行，至少三行相同且非空白字符合计至少 60，长匹配优先，每行最多计一次。识别 37 行原样移动，其中 19 行从 training_workbench.py 到 training_page.py，另 18 行在 backup.py、training_bridge.py 和 offline_recorder.html 文件内重排。搬移已包括在增删中，改写后转移的职责不计作逐字搬移。

## 仍需留意的边界

没有使用真实健康库、实体手机和系统键盘、外部模型服务、物理断电、其他操作系统或大库性能实验。手机须保留原浏览器和同源持久存储。清除浏览器数据可能丢掉尚未交付的请求和草稿，纯 Streamlit 临时输入关闭前要先复制。见[实体手机演练清单](phone-recovery-checklist.md)。ZIP 私有副本需要临时磁盘空间。CSV 双件保证应用重开可核对和恢复，第三方程序任意瞬间分开读取仍可能看见发布中间态。没有对旧历史缺失值进行推断修复。

最终候选在已核对场景中，未发现无法解释的漏写、覆盖、重复生效、已删值复活或正式原件变化。本地候选供审阅，未推送、合并、发布、部署或切换日常工作区。
