# 离线记录与同步 · 03、04、06 和 H

**建议状态为已通过。** 合成环境中，手机与独立数据库均保留了所选次数、整场反馈、原时刻和两场实绩。三项互相交叉，以下数字没有叠加到全量回归。本轮无生产数据、外部模型、真人或实体手机。

[先验检查](expected.md) · [修前手机原始读回](../before/offline/conflict/results.json) · [修后手机原始读回](../after/offline/conflict/results.json) · [修前桌面判定](../before/offline-desktop/verified.json) · [修后桌面判定](../after/offline-desktop/verified.json)

## 普通使用者试读

在健身房我只想把余力从 2 改成 1。旧页面的“保留当前”没有标出是哪一端，点完还显示 8 次。现在卡片写“保留电脑端 9 次”和“采用本机 8 次”，数字同时带重量与余力。我选前者，若手机端没有收到回执，会看见“写入结果未知”。这时按“同步待发送记录”，不重新添加组。刷新后次数为 9，再改余力。若想核验精确的原时刻、修订及事件 ID，需要展开回执文件；日常表单只展示实记，没有将内部编号放到主按钮上。

结束之后，我看到的是原来的 7 和 45 分钟，以及“保存补记反馈”。需要再练时点“复制到新训练”，此前的 9 次和余力 1 没有顶替本场输入。一次被拒绝的旧添加组仍留在“同步状态”中。手机页面较长，顶部“查看需要处理的同步记录”可跳转到问题项。明确撤销只处理失败的本机添加组，仍应先看清场次和时间。

| 核对项 | 修前 | 修后和对照 |
|---|---|---|
| 03 只改余力 | [保留后](../before/offline/conflict/05_keep_current.png)手机 8 次，电脑 9 次。双方均为修订 3。只改余力后修订 4 变成 8 次 | [明确选择](H/04_conflict.png)、[仅改余力](H/07_rir_only.png)。同组 9 次、余力 1、修订 4，原组结束于 11/25 18:04，选择本机时另库保留 8 次 |
| 04 只改一句话 | [修前读回](../before/offline/notes/results.json)中 7 和 2700 变空，结束时刻改变 | [修后读回](../after/offline/notes/results.json)仍为 7 和 2700 秒，整场原结束时刻不变。重复保存没有第二笔提交 |
| 06 后场同步 | [旧版坏项](../before/offline/copy/results.json)挡住其余 5 个事件，两场仅入库一场 | [修后拒绝项仍在](../after/offline/copy/11_next_session.png)时已有两场，撤销后 0 待发。[无坏项对照](../after/offline/normal/results.json)同样正常 |

修前四分支来自正式评审驱动。[修后驱动](../after/offline/isolate.py)更新了冲突文案和补记按钮。无效的旧按钮已移除，先断言旧入口不存在，再注入[真实 4.23 遗留事件](legacy.json)，只映射本批动作实例 ID。该输入由[记录器](capture_legacy.py)在冻结基线实际点击后采集。[桌面驱动生成器](desktop.py)只调整视口和记录方式，保留发送内容、回执及视口图。两版同一套[正向断言](check_results.py)分别为[修前 2/7](interim/assert-before.json)和[修后 7/7](assert-after.json)。桌面 1440×900 与手机 390×844 结论相同。修前驱动内的固定 source 是原评审标记，实际工作副本及导入路径见执行日志。

## H · 同一用户、同一库、连续操作

[正式驱动](journey.py)在本机接收器打开离线入口，点击下载独立 HTML 后使用本地文件。每个关键点记录了界面文本、输入值、本机存储、独立 SQLite 连接读回和累计 HTTP 次数。[23 份快照](H/steps.json)中 http_through 对应[22 条请求和回执](H/http.json)的累计条数，不含请求头。通过浏览器设置网络状态，电脑端并发动作使用独立训练服务连接。测试时钟为上海时区。

1. 11/25 18:00 开场，单边 30 kg，10 次，余力 2。断网刷新，通过[不含凭据的备份](H/backup-no-credentials.json)换到新浏览器上下文，恢复 4 条待发事件并重新输入合成凭据。首轮同步仅入库一组。
2. 手机改成 8 次，电脑改成 9 次。选电脑，真实写入后故意丢弃 HTTP 回执。[此时手机](H/05_lost_reply.png)仍保留原冲突与解决请求，数据库冲突已消除。刷新后以原 ID、原内容重试，审计事件数保持 9。下一笔组变更只含余力 1。
3. 18:45 结束，整场 CR-10 为 7，采集时间 18:45，时长 2700 秒，包含休息。断网输入“按计划完成，备注已更新”，重载并确认。[只补文字](H/10_note_only.png)沿用原字段，重复保存后事件数仍为 12。
4. 注入旧版坏事件。[明确拒绝](H/12_legacy_rejected.png)后，点击“复制到新训练”，11/26 填单边 30 kg × 12、余力 1 并结束。重载，停止并重启接收器，再连接和同步。[第二场已保存](H/14_receiver_restart.png)时只余第一场 1 个拒绝项。点“撤销被拒绝的添加组”后，[两场各一份](H/15_cancel_only_failed.png)，0 待发。撤销前后独立连接所读训练内容相同。
5. 在此后的额外验证中，电脑补充其他反馈且将 RPE 改为 8，手机只改文字。解决冲突后两项都在。继续检查[改为 0](H/19_zero_duration_clear.png)、[时长改为 32.5 分钟](H/20_zero_duration_clear.png)、[主动清空 RPE](H/21_zero_duration_clear.png)。结束时刻保持 18:45。
6. 检查[320 浅色](H/16_320_light_100.png)、[390 深色 150% 字号](H/16_390_dark_150.png)、[1440 浅色](H/16_1440_light_100.png)。记录的页面宽度均未超过视口。字号由页面根字号模拟，不能代表浏览器原生缩放或实机键盘。

[补记前签发](H/issued-before-note.md) · [旧版冻结修订及当时读回](H/issued-before-note-source.json) · [新周报](H/new-week.md) · [新月报](H/new-month.md) · [新修订与反馈读回](H/new-week-source.json) · [原件校验](H/frozen.json)。H 的报告通过正式服务入口签发。新旧冻结训练日引用的场次修订分别为 2 和 3，报告原文不逐条展示个人反馈，用同一截止的历史重放核对嵌套字段。原周报重读保持原字节。新周月原组为 9 次和 12 次。[中途试读](interim/initial/new-week.md)发现按条件分开后两行都写“周内只有一场”，已改成标明条件待核对、仅列实记。

## 额外五组独立浏览器实测

- [采用本机并双击](phone/steps.json)只发送一次决定，最终 8 次、余力 1。[电脑又改成 11](server_changes/steps.json)时，旧决定被拒，页面显示 11 与本机 8 供重新选择。
- [后续修改](successor/steps.json)需确认再送出。[另建 32 场](old/steps.json)将原组挤出最近列表后，权威实体仍能恢复 9 次，未提交的余力 1 留在表单。
- [混合测量](mixed/steps.json)保留支撑 17.5 秒、单只 12.5 kg 行走 23.75 米、助力 12.5 kg 做 6 次且余力 0。重量口径误选刻度和 6.25 次在本机拒绝，纠正后共三组，0 待发。

## 实现、回归和可重跑范围

改动集中在 ui/offline_recorder.html、training/offline.py、training/service.py。决定请求与实际变更共用事务，按决定 ID 冻结选择和已接受实体，重放时另给最新权威值。旧页面重复结束会被拒绝。补记按改动项递归合并，组编辑仅交差异。按场次依赖暂停，写入结果未知只能原请求确认。已有版本会继续读旧存储和备份，更新独立 HTML 需要重新下载。

[补充用例基线 5 项失败](interim/revision-before.log) · [候选相关 83 通过](unit.log) · [既有离线浏览器](older-browser.log) · [H 和 5 个分支执行](journey.log) · [独立复核](verified.txt)。新增 tests/training/test_offline_recovery_424.py 校验双连接重放、内容不同但 ID 相同的拒绝、旧版重复结束与同批独立场次。首次旧浏览器驱动缺默认构建号 1254，改用临时目录指向已装 1255。首次自建计数断言误用了只接受部分表名的接口，改用审计事件清单。原日志保留在 interim。最终驱动均用 Chromium 159.0.8154.6、本机临时端口和合成数据。

从项目根目录使用有 Playwright 的环境并指定 CHROME。以下前两条只读已有回执。后两条重建新的测试目录。

```bash
D=artifacts/decision_424
python "$D/offline/check_results.py" "$D/after/offline"
python "$D/offline/check_h.py"
PYTHONPATH=src:.:tests/training python "$D/offline/journey.py" /tmp/hz424-phone
python "$D/offline/check_h.py" /tmp/hz424-phone
```

路径未覆盖真实 Wi-Fi 抖动、实体设备、多窗口同时操作同一份本机存储、Safari、浏览器清理缓存后的自动恢复或真实健康资料。故障后请保留本机备份，确认服务器结果，再决定是否撤销明确被拒的本机添加组。
