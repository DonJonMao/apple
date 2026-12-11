# process-feasibility-01 v2 独立只读复核

结论：声明的静态范围内未发现阻断，建议 root 放行此固定 bundle 的唯一合成实验（一 cold、两 warm）；运行验收 guards 必须全部通过，所有失败必须保留。本回执不自行授权或启动实验，也不构成性能或运行等价性结论。

复核者：`/root/probe01_review`；并行生命周期复核：`/root/probe01_review/process_lifecycle_check`。二者均未运行或 import driver、产品、child、harness、tests、模型或 benchmark。仅阅读文件、计算 SHA、解析已有 JSON；未打开或查询数据库。

## 初版问题的处理

| 项目 | v2 静态结论 |
| --- | --- |
| P01 计时 | `run.py:291` 在 `experiment.install` 退出后取截止时间，包含后置验收、stdin 关闭、wait/reap、sources 清理、amendment 检查和 hooks 恢复。保留 Repository 构造前起点。该扩展边界包含原 UI 返回之后的实验成本。 |
| P02 fresh authority | 每次新建独立 `mode=ro/query_only/write-denied` connection，拒绝 computing connection 活跃事务，前后核验新连接事务及写尝试并关闭；KB 既有 helper 另开只读连接。原最终 `BEGIN IMMEDIATE` publication guard 保留。实际 authority 查询仍未运行验证，意外 DDL 必须失败，不可放宽 DENY。 |
| P03 父死亡/清理 | 父独持 stdin PIPE writer；child 在产品 imports 前启动 raw `os.read` daemon，EOF 未 disarm 时退出 72。正常和 Python 异常清理 close→wait5→terminate/wait5→kill/wait5，并关 sources、恢复 hooks。外部父死亡仅 best effort，无 OS 绝对无 survivor 保证。 |

## 已有 harness 证据与边界

- 只读核对 harness03 原回执与脚本：三例 exit code 为 **72 / 0 / 72**，stderr 全零，全部 owned processes 已 reap。第三例是受监督的 pipe writer 在 watchdog 启动前退出，验证 pending EOF；不是 OS ppid reparenting 或真实产品父 SIGKILL。`seconds_after_owner_exit` 在 wait 前计算，只是 metadata，不能当退出耗时。
- harness02 的失败完整保留：normal exit **-6**，stderr **303 bytes**，含 BufferedReader `_enter_buffered_busy` interpreter-shutdown 错误；失败 helper、stdout/stderr、receipt 均保留。v2 使用 raw fd，不能抹去旧失败。
- 本次未重跑 harness；`driver-review-02.json` 中 AST/Ruff 和 metadata 正负检查是既有作者证据，本复核只读核对，不将其称为产品运行。实际产品父 SIGKILL、跨平台产品行为和实际 fresh authority 查询尚未验证。

## 保留的静态链路

固定 cutoff/月/上海时区/空 selection/无 plan/无 judgment_request，实际 assemble scope 与全部 multi kwargs 仍精确断言。真实 questions 被实验性提前计算，原调用核验同 repo/current/kwargs 并只复用同一 list；同一个 live `_QuestionSources` 保留到原 later append 的 context 退出。

child 的 socket/DNS/model deny 先于产品 import；SQLite 限三个既有副本、只读及 write/attach DENY。IPC 保留私有权限、own child、nonce、256 MiB cap、length/SHA/returncode/authority、禁 global/persistent 的 unpickler 和 builtin 无环图检查。至多一 cold child；warm 意外 miss 会在 spawn 前拒绝，无静默 serial fallback/retry。

source/tests/tools、HEAD、ledger 和四文件 runtime bundle 均保留 guard。amendment 绑定原 preparation 与 v1 原字节；child 传递并前后检查，parent timed stage 和最终也检查。完整 multi 递归 diff 无忽略字段，Markdown 原字节、三 distinct IDs/new count 都是运行验收要求，目前未获得运行结果。

准备 I/O 可能与 full09 重叠；已有起止披露表明未与 serial04 计时重叠，不能声称宿主空闲或 OS page cache 已清。所有旧 serial/model/performance 失败继续保留。此实验不等于原产品、正式浏览器 p95 或 15 秒达标。

## 指纹绑定

- src Python SHA（独立 stdlib 重算，212 文件）：`53201e05f3e8edb6b9014b327c375e37f4e1bb0e81bb5594d0e809af4da205de`
- src/tests/tools 等 snapshot SHA（879 文件）：`81b4c6736b3b6c6c1a30f094e1adb1280a893906f27df802bcd46c3c045ad2e7`
- model ledger SHA：`37d0e09c79c2f534759376601ff89d21cb2960236d774618eb73e33ae63daaca`

| runtime 文件 | SHA-256 |
| --- | --- |
| `run.py` | `40a6d55fc7674f81feae3d5ebf86a4b8b15c82a31816ad4e68b670f68e1fb35a` |
| `process_hooks.py` | `7ea9b0f1c39d91bb7f96b36b6d7365e8fe8d349ab06bc9558e2b0c0b00819b23` |
| `PLAN.md` | `c0e4812b5aadd3b946b5e0913dcf5ba4498cc9d7ebb18e55efc628ad17093dba` |
| `parent_liveness.py` | `39c3bfa6b9668e389834ed11b8517383c2107f8fff32c3e1d8ba75bc541ccdcc` |

| 关键证据 | SHA-256 |
| --- | --- |
| `preparation-driver-amendment-02.json` | `f6e1b0def51b8b59f6c92be96a4b851c357e69f5ecaa7d7611a7bdf6ec553636` |
| `driver-review-02.json` | `2e6762914672d515fae5ec388d3df2f6276d7ce7703226204ebc20b8a19c407d` |
| `diff-from-pre-release-v1-02.patch` | `02e53d3e3f8ed357098fa3df328785db7c64ca00543156a3d23c43ce2e15df1f` |
| `preparation.json` | `9e6b4680962daa6a842c89778df1c4720e4e0ea55a63883d84e1a2da26a834dd` |
| `pre-release-v1/preserved-sha256.json` | `f64fb147ef9b3f9431405301c559de78a3f2c60145197bd6cd600686e1d16beb` |
| `preparation-io-disclosure.json` | `dd0dd5db8c31682d23799bae3100807b5cba73bd81303ae6721f9d89df809064` |
| `preparation-io-complete.json` | `9848d3dc07dce37b09e2aa23cbc5ddf9e26d08b5654455a2f503e6231519dd03` |
| `liveness-harness-03.py` | `0719c7f6f211dd60568f5fac5b81928162032909d1996844ab2b9aaa6942c976` |
| `liveness-harness-03/receipt.json` | `58a2cb26a9f9a09de9259f5fe0cedb2e0a5f5d68192a7b5d01cc0f0e1fb9e6ca` |
| `liveness-harness-02.py` | `91047a0739f3392959097813626c353fc6afe3f1435c03f42d630cd3127ae92b` |
| `liveness-harness-02/receipt.json` | `aa440c545d7f556f4131c71a2f8610b12ad942f3d8651a32bb544da92662e13f` |
| `liveness-harness-02/parent_liveness-buffered-failed.py` | `43350a142a830db78cb80264bd5bd6bf8473dce526f67111bab387b76863b245` |
| `liveness-harness-02/normal-cleanup-stderr.txt` | `92f94b7d7fe2072489bfe3a74ef483bcf14a54ede28393aea09d4bfaf31dd5a1` |

初版 blocked JSON/Markdown 及 v1 原件未覆盖；本次绑定的旧回执 SHA：

- `process-feasibility-01-independent-review.json`：`7ea95d82a3bf6178b2acd2088e73d55f2d9562dac91be58c5c4947d0c51fb28d`
- `process-feasibility-01-independent-review.md`：`62523200b9132824396fd1baa379c4ca5b3eb1e8d503250782f98d3f1f2e444f`

只新增同名 `independent-review-02.json` 和本 Markdown。详细逐项结论、v1 原件指纹及边界见 JSON。任何 runtime bundle 或源码指纹变化都需要重新复核。
