# 自由训练 · 07 与流程 E

**建议状态为已通过。** 空库起步，先后完成六场、动作进展、问题分析、周报和月报生成、原组更正和旧签发重新下载。全程从总览、工作台按钮和实际菜单操作，没有预建动作计划或器械档案。另有独立浏览器和服务对照。

[修前工作台](../before/root/free/21_begin.txt) · [修前月报](../before/root/free/month.md) · [先验检查](expected.md) · [本轮脚本](journey.py) · [26 份浏览器与独立连接记录](E/ledger.json) · [最终六组读回](E/actual.json) · [执行日志](journey.log)

## 普通使用者试读

之前第二次开练时，工作台把没确认过的器械和口径写成“有历史，条件不同”。我去月报找自己做过的次数，最醒目的是“1 项条件已变”，同一个动作编号成三个条件。我只记了 60 kg，并没有说换过三台机器。

现在从[总览](E/00_overview.png)点“开始训练”，搜索“杠铃卧推”，选择杠铃平板卧推。我选 kg 后填 60，在输入处看到“60 kg 指什么？”。[第一场展开](E/1_optional-panel.png)只有不确定、外部总重和单边配重。我关掉此项继续填 12 次，余力 2，点完成并结束。没有要求补齐其他信息。

第二次看到[上次实记](E/2_before-panel.png)的日期、组位、60 kg × 12 次、RIR 2 和“补充条件”。第三次能看到 11/21 实际 10 次。上次留下的数字都在说明里，本次输入框仍为空。结束后[首层记录](E/3_finished.txt)写明“60 kg × 8 次 · RIR 2”“器械或动作条件尚未确认，暂不比较”。要核对其余两场实绩可进动作进展或从复盘查看整月。

[第四场](E/4_confirmation.png)选择外部总重，填写杠铃 A、双侧、次数含义、幅度与动作设置。我已经填好的 60、10、2 没被清除。[第五场](E/5_before-panel.png)才出现“沿用上次条件”，点完[空白组](E/5_reuse_blank.txt)未带入 10 次。第六场点“有变化”，增加杠铃 B，显示[“器械从 杠铃 A 换成 杠铃 B。分开记录，不跨条件比较。”](E/6_recorded-panel.png)

还需注意，完整条件表单超过一个手机视口，需要下滑到“确认本次条件”。面板截图不一定包含底部按钮，另存了[确认位置](E/6_confirmation.png)。后续月报用“器械 1”和“器械 2”，要核准具体名称可回到工作台及实际记录。动作进展保留上次选过的比较范围，顶部最近尝试和下方选中场次可能不同，需核对日期。

## 点击后的结果

| 时间和操作 | 已核对的事实 |
|---|---|
| 11/18、21、25 自由卧推 | 第 1 工作组均为 60 kg，12、10、8 次，自报余力 2。三次条件键均为空，口径未知。无目标、无协议，不把 kg 推定为合计外重 |
| 第三场结束后 | [动作进展](E/3_progress.txt)列最近 8 次与待确认条件。[问题分析](E/3_questions.txt)同列 11/21 和 25 日的 10、8 次。无同条件方向判断 |
| 周月签发 | [周报阅读页](E/original-week.txt)显示上次 11/21、本次 11/25、本周 1 场无周内走势。[月报原件](E/original-month.md)列出三次实记及待确认器械、重量口径、侧别、重复方式、动作幅度和器械设置 |
| 更正第三场 | 从原训练组的更多菜单点“更正本组”，把 8 改为 7。组 ID、11/25 18:04 发生时刻未变，修订 2→3。[页面](E/3_corrected.txt)和[独立连接](E/ledger.json)均已读回 |
| 11/26、28、30 | 第四和第五场同一器械，60 kg × 10→11 次，末场杠铃 B 为 12 次。同条件键仅在第四与第五场相同。前三场条件保持原状。[第六场后进展](E/6_progress.txt)和[新月报](E/new-month.md)列最新实记，月报分开器械和未确认记录 |
| 冻结下载重开 | [旧周报](E/original-week.md)和[重开件](E/original-week-reopened.md)均 14,013 字节，[旧月报](E/original-month.md)和[重开件](E/original-month-reopened.md)均 15,731 字节。原签发仍为 8 次，新月报为 7 次。按各报告 ID 读取数据库原文再逐字节核对，见[摘要](E/reports.json) |

## 结束时刻和训练场数

末场工作组在 11/30 18:04 完成，整场在 18:08 结束，月报截止也是 18:08。按组结束时刻，窗口内有 6 场各完成 1 组。按整场结束时刻，最后一场刚好落在排除端点，窗口内结束 5 场。上轮把两个口径放在一起，[第三场月报](../checks/interim/E/original-month.txt)显示 2 场 3 组，[第六场月报](../checks/interim/E/new-month.txt)显示 5 场 6 组，标题里也重复列出三项未确认器械。

final3 在新库重走全部 26 步。[第三场月报](E/original-month.png)为 3 场 3 组，[第六场月报](E/new-month.png)为 6 场 6 组。标题写“另有 3 场条件待确认”一次。末次器械变化与前两场同器械 10→11 次分开。下载的[完整新月报](E/new-month.md)共 23,643 字节，列出“窗口内结束 5 场 / 6 组（按组结束时间，有完成工作组的训练 6 场）”。[周报对照](E/original-week.txt)仍为 1 场 1 组、无周内走势，[周报原文](E/original-week.md)另列窗口内结束 0 场。此轮同时重跑左右侧选择和 9 库留出，全部通过。

## 对照和首轮失败

- 此外在独立库中预置 2025 年末两次同名哑铃，12/31 10:04 左侧 10 次和 11:04 右侧 11 次，均为 12.5 kg。2026 元旦经总览入口重新选择单臂哑铃划船。[未选定来源](sides/01_no_preselection-panel.png)时不能直接沿用。按时间和侧别明确选[左侧来源](sides/02_left-panel.png)，先输入 9 次再沿用，重量与余力仍空，实际 9 次保留。[新旧记录](sides/ledger.json)按器械 ID 核实左、右、左。浏览器驱动见 [sides.py](sides.py)。
- [bare](../after/root/controls/bare.md)、[basis](../after/root/controls/basis.md)、[equipment](../after/root/controls/equipment.md)逐项缩减缺失字段。[known](../after/root/controls/known.md)和[protocol](../after/root/controls/protocol.md)均保留 12 次回落到 8 次。[changed](../after/root/controls/changed.md)和[weight](../after/root/controls/weight.md)分开器械及重量。
- [独立留出](holdout/README.md)通过正式服务写入并签发。覆盖辅助引体、自重、只记次数、动作改名、倒序输入、无关插入、只变主睡眠、60→65→60 kg、末次订正与撤销，9 库 11 份报告。
- 首轮把早期未知条件误当成另一个可选来源，[第五场](interim/5_before.txt)没有直接出现“沿用上次条件”。后续只把不同的已知器械、口径、侧别或同日多实例列为选项。中间版[订正后月报](interim/initial/new-month.md)还将六个首组称为“组位分化”，现[新月报](E/new-month.md)为“1 项条件已变，另有实记待确认”。[中间版第三场结束](interim/initial/3_finished.txt)的“条件有变”也已改为“历史实记，条件待核对”。
- 初步回归发现旧版已审核映射的自动匹配受影响。保留旧协议的映射处理，现行浏览器新建自由动作显式等待本次确认。[新增测试在基线上](interim/revision-before.log)5 项失败且 1 项已有拒绝对照通过。[初版候选 37 项](unit.log)包括新入口、已审核映射及既有历史、目录测试。

## 复核与边界

UI 和训练写入涉及 training/free_recording.py、ui/training_bridge.py 和 ui/strength_component/workbench.js、workbench.css。提交会重新读取活动场次、来源及目标版本，仅在尚未录得实绩的自由动作上更新条件。已有完成组须正式更正，不能借新场把历史追认为已确认。测试采用回环 Streamlit、Chromium 159、390×844 CSS 像素、上海时区、独立临时工作区和模拟时钟。E 的所有业务写入、签发和重开来自页面操作。历史轨迹留出另按服务测试统计。未测实体手机、真实软键盘、跨设备草稿并发、其他浏览器及真人理解率。

从仓库根目录执行，CHROME 指向本机 Chromium。第一条只读现有[已核验记录](verified.txt)，后两条输出到新目录。

```bash
D=artifacts/decision_424/free
python "$D/check_e.py"
PYTHONPATH=src:.:tests/training python "$D/journey.py" /tmp/hz424-free/E
PYTHONPATH=src:.:tests/training python "$D/sides.py" /tmp/hz424-free/sides
python "$D/check_e.py" /tmp/hz424-free
```
