# 4.17 已签发历史在 4.18 的兼容性

使用 4.17 工作树副本在临时 SQLite 建立 M01 合成记录，没有选中计划。先签发 11 月整月月报，再签发上海时间 11 月 29 日 23:59:59 截止的周报。旧月报采用 report-reading-view-5 及 observation-reading-3，旧周报采用 report-reading-view-4，不含 observation_summary。

两版各运行真实 app.py，使用各自的历史入口按原报告 ID 直达。Chromium 分别模拟 390×844 和 1440×900 视口，禁止访问外部网站，刷新页面核对原 ID。没有接入模型。页面文本逐字节一致，8 次浏览器下载均与各自签发时 Markdown 逐字节一致。两份报告的冻结内容和 295 项内容对象的哈希均未变化，analysis_run 仍为两项。

[总回执](results/receipt.json) · [旧版回执](results/before/receipt.json) · [新版回执](results/after/receipt.json) · [周报原件](results/before/week.md) · [月报原件](results/before/month.md)

| 4.18 读取 4.17 原件 | 服务首次读取 | 服务后续 30 次 p95 | 手机直达一次 | 桌面直达一次 | 手机下载一次 | 桌面下载一次 |
|---|---:|---:|---:|---:|---:|---:|
| 月报 | 3.58 ms | 3.09 ms | 1.088 s | 0.895 s | 0.050 s | 0.031 s |
| 周报 | 2.59 ms | 2.35 ms | 2.751 s | 2.754 s | 0.054 s | 0.035 s |

服务测量调用 load_report，浏览器测量从直达历史页到内容和控件稳定。该单例兼容性验证与多规模历史重开基准分开。没有真实设备或真人测试。生成时刻、ID 和哈希在另一次独立建库时可能不同，程序只在同库、相同报告之间比较。

## 重放

从 4.18 项目根目录执行。需要可用的 Chromium、Playwright 和应用依赖。按实际位置设置脚本和 4.17 副本路径。输出目录须尚不存在。

```bash
script=.local/repair418/compat/final/compat.py
baseline=.local/repair418/base417
.venv/bin/python "$script" --before "$baseline" --output "$(mktemp -d)/results"
```

本机运行前设置了 `LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu` 以加载设备上的 Chromium 共享库。测试仅在临时目录创建数据库，结果目录仅包含合成报告、页面、截图、回执和脚本。
