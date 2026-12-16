# 4.28 报告界面核验

[先看修前](old/eight/week-390-menu/first.png)和[修后](new/eight/week-390-menu/first.png)。点 [上次关注与原组](new/eight/week-390-menu/action.png) 能看到 11/26 结束于 18:15，实际休息未填，200 秒是间隔推算。12/05 结束于 17:26，开始时刻未填，实际休息手记 180 秒。两端余力都是自报 2。第 4 组多 2 次，执行条件仍待核实。切换 [上周同期](new/eight/week-390-menu/aligned.png) 列示两期各自的中位数及不能比较的原因。

| 查证 | 修前 | 修后 |
|---|---|---|
| 同一动作末组 | [6→5](old/five/week-390-menu/first.png)没有差值，[只做首组](old/early/week-390-menu/first.png)已保留末组等待 | [6→5](new/five/week-390-menu/first.png)少 1 次，[6→6](new/six/week-390/first.png)记录值持平。[只做首组](new/early/week-390-menu/action.png)的行动只指向 11/26 的末组，点标题另有新首组 |
| 主线图表 | [周报](old/baseline/week-390/first.png)和[月报](old/baseline/month-390/first.png)已有合计和分布能力 | [周报](new/baseline/week-390/first.png)和[月报](new/baseline/month-390/first.png)分别说明时段和组位。点[首末场各组差值](new/baseline/month-390/distribution.png)只查该组两端，点合计查当场四组 |
| 多动作 | [新增一个动作](old/B/month-390/first.png)或[同时加入反向与缺组](old/complex/month-390/first.png)时，主线分布消失 | [新增一个动作](new/B/month-390/first.png)仍能看到 32 次。[六动作](new/complex/month-390/first.png)点击标题，80 组中优先展开 16 组，含窄握卧推首组从 11 到 7 的连续五点。[仅中间组变化](new/middle/month-390/first.png)保留独立轨迹 |
| 身体配对 | [月报入口](old/m01/month-390/body.png)先展示 11/01 的组 | [同一入口](new/m01/month-390/body.png)先看 11/21 与 11/25 的 10 和 8 次，两次各睡 450 分，再查前一次回落和 11/10 睡 405 分后增加的反例。18 组中优先展开两动作各 5 组，共用的夜晚只代表一夜。[自报疲劳](new/tired/month-390/body.png)原值与量表未确认同时呈现 |

## 实测与边界

使用隔离合成库、生产 Streamlit 页面和 Chromium 159.0.8154.6。评判问题见[执行前记录](expectations.md)。基线在独立归档的 afc1a0bf 产品上运行。为使本机健康检查直接使用本地 HTTP 连接，两版均使用同一测试启动器。无生产访问、真实模型调用、部署和安装。

| 阶段 | 浏览器组合 | 证据弹窗 | 键盘打开 | 冻结下载 |
|---|---:|---:|---:|---:|
| 4.27 修前 | 17 | 168 | 125 | 43 |
| 4.28 矩阵 | 64 | 588 | 429 | 157 |
| 4.28 界面重开 4.27 原件 | 3 | 16 | 14 | 6 |
| 4.28 同一批报告的 320×844 深色 150% 复查 | 7 | 20 | 20 | 此项查原组 |

64 个组合覆盖 4.27 的 53 个原组合、10 个额外月报和持平分支。390×844 浅色 45 个，320×620 深色 150% 10 个，1440×900 深色 9 个。11 个组合经菜单生成并从历史列表重开，其余从冻结签发链接打开。下载字节按同一签发身份比对，含刷新、重开和旧签发件。页面只读阶段核对业务表计数、签发内容摘要、工作组身份和修订。旧版 252 组大报告还验证了禁用浏览器解压能力时的文本索引。修前的成功运行只说明可重复观察。

主矩阵的页面横向溢出、初始可见图表按钮小于 44×44 CSS 像素、脚本错误、冻结字节差异、返回位移均为 0。额外 7 个视图共逐次展开 71 条原组与修订，含重复查证。同一按钮关闭后焦点返回并有实线轮廓。通过独立只读 SQL 核对原组 ID、修订、实例、结束时刻和实绩。睡眠反例还按 health_sample 和 source_revision 复算时长，核对来源、设备、协议、可见时刻与训练先后。缩窄和大字场景需上下滚动，例如[第 4 组原组](new/eight/week-320-844/action.png)、[长动作名与器械](new/long/month-320/distribution.png)。PNG 保持原像素尺寸，以 256 色调色板压缩，可能有轻微色阶差异。未测实体设备、Safari、辅助读屏或真人阅读时间。

[汇总和签发编号](matrix.json)与[定向 SQL 和焦点回执](probes.json)可直接查看。解压 [修前](old.json.gz)、[修后](new.json.gz) 或 [旧件重开](reopened.json.gz) 取得完整 JSON。records 下保留真实页面文字、切换结果、点击标签、弹窗原文、源引用、视口、位置、签发身份和下载摘要，sets 按场景和 UUID 索引原始合成输入。图表切换和原组查看不触发分析。耗时是观测值，不能当作端到端历史打开性能。

## 重放

沿用仓库既有 Python、Playwright、Chromium 和中文字体。先按上层重放文档生成隔离目录中的 before 与 final 及 month/old、month/after，分别包含 issued、quick 或已签发月报。D 指向这批合成目录的共同父目录。W 指向新临时子目录。基线重放从基线仓库运行，其余从当前仓库运行，均设置对应仓库的 PYTHONPATH、ROOT 和已有 CHROME 路径。P 始终指向本目录的绝对路径。复用 [4.27 页面驱动](../../decision_427/web/browser.py)，同一库每次从备份启动。

```bash
W="$D/web"
python "$P/replay.py" "$D/before" "$D/month/old" "$W/old" --before
python "$P/replay.py" "$D/final" "$D/month/after" "$W/retest"
python "$P/replay.py" "$D/before" "$D/month/old" "$W/reopened" --only baseline:390:week m01:390:month longtie:390:month:fallback
python "$P/six.py" "$W/controls" "$W/retest"
python "$P/probe.py" "$W/retest" "$D/final/issued" "$D/month/after" "$W/retest-probes"
```

最终用同一批产品源码重放全部 64 组、7 组窄屏复查与 3 组旧图重开。浏览器图表和独立月报文件在各自库内核对。重放可用 `--jobs` 并行独立实例。`collect.py` 在脚本所在目录写证据，建议在独立副本执行。

## 最初的问题和后来的实绩

在“上次关注 · 最初原组与签发来源”展开[最初两组](origin.png)，可查 11/20 的 7 次和 11/26 的 6 次。上方行动仍指向 11/26 与 12/05。仅记首组时只保留待核对末组的前一端。[另四份正式回执](origin.json)各验证 2 次弹窗，保留原签发及 SQL 身份和修订。前值被订正时，不把现行修订冒充最初依据。重放见 [origin.py](origin.py)。
