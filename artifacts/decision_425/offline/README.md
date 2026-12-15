# 01　同一份离线训练在多页之间接续

**结论为已通过，限测试列出的浏览器和本机存储范围。** 同一个人在两页之间切换时，先打开的页面持有写入权。另一页显示[“另一页正在记录”](after/note/01-other.png)。按“在此页继续记录”后，不用手工复制草稿。旧页停止接收输入，进行中的上传、回执或恢复先完成。新页取得写入权后重新读取原组、设备标识、备注、待发事件和冲突。

## 三份独立重放

每例新建浏览器配置、本机合成 SQLite 和接收器。业务时钟固定在上海时间 2026-11-22 16:05。先建两组，B 页在 A 确认之前就打开。断网后 A 确认第 1 组 45 kg × 11 次，RIR 2。B 分别只填备注或再做第 2 组 7 次。恢复网络，用正式端点同步，再开一个数据库连接核对原组 ID、数值和冲突。每份回执中的 `saved` 是独立解析的本机存储，`backup` 取自点击导出的真实下载，`readback` 是数据库读回。已剔除凭据、连接地址和私有目录。空次数字段仍为空。

| 验证 | [4.24 cda61244](before/summary.json) | [待审 f5fbbbb8](candidate/summary.json) | [修复候选](after/summary.json) |
|---|---|---|---|
| 只补备注 | [空、空](before/note/receipt.json)，旧页只送 5 个事件 | [11、空](candidate/note/receipt.json) | [11、空](after/note/receipt.json)，6 个事件 |
| 接续后确认第 2 组 | [空、7](before/second/receipt.json) | [11、7](candidate/second/receipt.json) | [11、7](after/second/receipt.json)，7 个事件 |
| 普通 HTTP 双页 | [空、7](before/lan/receipt.json) | [11、7](candidate/lan/receipt.json) | [11、7](after/lan/receipt.json)，实测非安全上下文，没有 Web Locks |
| 单页正常对照 | [11、7](before/single/receipt.json) | [11、7](candidate/single/receipt.json) | [11、7](after/single/receipt.json) |
| 补充回归结果 | 1 / 11，选取可在旧版直接操作的场景 | 17 / 28 | 28 / 28 |

候选已经解决常规双页覆盖。追加验证的 11 个失败场景如下。每个目录有逐步 `.png`、可见正文 `.txt` 和 `receipt.json`。截图是视口，核对完整状态请看同一步读数。个别禁储探针只存门禁图与拒绝结果。

| 场景 | 待审实测、原因和修复 | 对读 |
|---|---|---|
| atomic、quota、read_error | 确认先写队列再改原组，若限制第 2 次写入，事件里是 11，原组却仍为草稿。单击现在把实绩、修订和队列放入同一个本机值。首次写失败或读权限消失时停止编辑，保留上次保存的记录。写入失败时另验“导出未保存的副本”，副本里是 11，不含 token | [原子写入前](candidate/atomic/receipt.json) · [修后](after/atomic/receipt.json) · [拒写](after/quota/02-limit.png) · [应急副本摘要](after/quota/receipt.json) · [读取失败](after/read_error/receipt.json) |
| restore_damage、storage_damage、restore_race | 旧恢复入口接受缺设备标识等字段的文件，替换历史。现先校验结构和身份，再做展示检查和保存。读取文件期间新写的备注优先保留。缺设备标识的存储不准编辑，损坏 JSON 不覆盖 | [原历史丢失](candidate/restore_damage/receipt.json) · [保留原件](after/restore_damage/receipt.json) · [损坏](after/storage_damage/receipt.json) · [在途备注](after/restore_race/receipt.json) |
| mixed、denied_lock、sync_denial | 一页使用 Web Locks、另一页只有 IndexedDB 时，两页都能改。现共享 IndexedDB 独占升级门禁。Web Lock 请求同步抛错或异步拒绝时，仍可使用 IndexedDB。只有 Web Locks 时单独验证，两种均不可用时禁写 | [原双写](candidate/mixed/receipt.json) · [接续](after/mixed/receipt.json) · [禁写](after/no_gates/01-gated.png) |
| inflight | 对首个实际请求已落库、回执仍在途的 A 页，B、C 先后点接续。原版先请求的 B 持有锁，最后请求的 C 一直等待。本轮采用最后一次明确申请优先，等待期间三页均禁写。A 处理完全部 7 个原事件才移交，数据库每个身份各入账一次 | [原等待](candidate/inflight/receipt.json) · [待回执](after/inflight/01-outstanding.png) · [移交与事件身份](after/inflight/receipt.json) |
| bootstrap | 先发出目录请求，随后把 11 改为 8 并同步成功。迟到的目录响应将本机显示恢复成 11，电脑仍是 8。现处理响应前重核读取起点，保留新状态并提示重新连接 | [原错位](candidate/bootstrap/receipt.json) · [现在两处为 8](after/bootstrap/receipt.json) |

## 接续和恢复边界

- [三页 HTTP 交接](after/lan_three/receipt.json)实测第三页→第二页→关闭第二页→第一页。HTTP 使用保留测试域，Playwright 把请求、Host 与 Origin 交给回环接收器。页面来自正式 `/training/offline`，保留 CSP。该上下文真实缺少 Web Locks，使用 Chromium IndexedDB。未在实际局域网或实体手机断网。
- [意外关页](after/interrupted/receipt.json)在服务端接受第 1 个事件后关闭 A。B 看到结果未知，原 ID 重发，8 次请求对应 7 个原事件，数据库无重复组。故障注入故意不交付旧页响应，Playwright 在关闭时报告了尚未完成的路由任务。对照[正常在途移交](after/inflight/receipt.json)仅送 7 次。
- [冲突](after/conflict/receipt.json)中本机从 11 改为 9，另一连接改为 13。接续后选“保留电脑端”，模拟已落库但回执丢失，刷新并换页后原请求重试，事件账本不增长。再只改 RIR 为 0，原组保留 13 次。
- [真实旧版文件](after/older_file/receipt.json)在同一存储范围另写备注，当前页发现变化后停止写入，关闭旧版、重新接续读到备注，保留原组。旧文件不遵守新版锁，不能承诺拦截它的任意覆盖。**升级前先同步或导出旧草稿，关闭所有旧页，再下载新版使用。** 不同浏览器配置、来源、文件存储划分或设备之间不提供互斥。
- [常规后退](after/history/receipt.json)在 headless shell 未原生命中前进后退缓存，另以明确的生命周期事件覆盖恢复分支。[完整 Chromium 的原生返回](bfcache/receipt.json)独立再验一次。先访问本机健康检查并返回作为预检，再让 A 离开、B 接续补 7 次和备注。A 后退时实测 `pagehide.persisted=true`、`pageshow.persisted=true`，触发重新加载，[A 仍暂停](bfcache/03-back.png)，主动接续后两组与备注都在。此项未加入 28 的分母。
- 原 [9 项交接脚本](handoff/handoff.json) 9/9，另有离线 Python 专项 17 项通过。先前 4.24 的 H 和五个支线在开发中重跑时发现渲染产生空草稿对象，导致备份前后差异，已改为真实输入时才创建草稿。中间版本重跑 H 与五个支线通过。各轮、各套件覆盖有重叠，不相加。
- 限制包括浏览器杀进程后物理落盘保证、真实磁盘损坏、第三方扩展及跨站缓存策略。未验证 Safari、WebKit、实际手机、跨设备同步和真人理解。锁不可用、写入失败及旧文件共存时请按页面提示保留独立私有备份。清除浏览器数据可能丢失未同步实绩。

## 复核与重跑

在本说明所在目录执行 `python scripts/check.py`，只读现有证据，使用 Python 3.11+ 标准库。重跑需 Bash、项目 Python 环境、Playwright、中文字体、可启动 Chromium，传入三份独立源码和新的空路径。脚本要求输出路径尚不存在。仅使用隔离环境和合成数据。`FULL_CHROME` 为额外原生缓存探针提供完整 Chromium，可选，未设置时明确记录没有运行该项。实测版本为 Chromium 159.0.8154.6。

```bash
export CHROME=/absolute/path/to/chrome-headless-shell
export FULL_CHROME=/absolute/path/to/full/chrome
bash scripts/replay.sh /path/to/cda61244 /path/to/f5fbbbb8 /path/to/final "$(mktemp -d)/checks"
```

[核心驱动](scripts/offline_integrity_browser_check.py)和产品树 `tests/training/offline_integrity_browser_check.py` 一致。[入口](scripts/replay.sh)另加[单页对照](scripts/run.py)，先用 4.24 源码现生成旧离线文件，再用各自源码测试。修前和待审预期退出 1，各项结果保留在对应的 `summary.json` 中，最终应退出 0。原生缓存探针见 [history.py](scripts/history.py)。检查失败、情况未触发或浏览器能力不同，均应记录本次实际结果。
