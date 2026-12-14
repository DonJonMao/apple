"""User-facing case index. All paths are relative to the unzipped evidence root."""
import csv,json,gzip,shutil
from pathlib import Path
D=Path(__file__).resolve().parents[1]
def J(f):return json.loads((D/f).read_text())
def dump(f,x):(D/f).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def text(f):return (D/f).read_text()
def evidence(root,items):
    return [{'label':label,'path':(root+'/'+path if not path.startswith('/') else path[1:])} for label,path in items]
def pair(n,template,files,plus=(),old=()):
    sides={}
    for v in ('before','after'):
        path=template.replace('~',v).replace('@','4.22' if v=='before' else '4.23')
        sides[v]=evidence(path,files+list(plus if v=='after' else old))
    links[n]=sides
links={}
pair('01','train/~/full_ui_@',[('刷新回顾','03-after-refresh.png'),('两次问卷中的后一次','01-user-input.png'),('计划详情','04-plan.png'),('签发原文','review.txt'),('原文与事实对象','review.json'),('输入与写入回执','receipt.json')],[('核对此前报告','06-clarify.png'),('明确影响','/train/after/affected/receipt.json'),('明确无关可采纳','/train/after/unrelated/receipt.json'),('并发核验','/train/race.json')],[('确认后误写','05-adopted.png')])
def live(n,folder,name,more,extra=()):
    pair(n,'~/'+folder+'/live',[('手机页面',name+'.png')]+more+[('完整周报','week.md'),('完整月报','month.md'),('浏览器原组','raw.json'),('冻结图表',name.split('-')[0]+'.json'),('合成输入','../case.json')],extra)
live('02','zero_latest','week',[('月报','month.png')],[('中止原组','week-attempt0.png'),('不适与质量受限','/after/unusable_end/live/week.png'),('正常 0 RIR','/layout/after/zero_rir/390.png'),('重开及下载','week-receipt.json')])
live('03','gap_most','month',[('选中末日','month-last.png')],[('三降三对','/after/holdout/full/report.md'),('移去一晚','/after/holdout/removed/report.md'),('重开及下载','month-receipt.json')])
live('04','chest_conflict','week',[('同期','week-aligned.png'),('组位月报','month.png')],[('划船与下拉反向','/after/holdout/split/report.md'),('下载回执','week-receipt.json')])
pair('05','train/~/reps_6',[('方案详情','04-plan.png'),('采纳后','05-adopted.png'),('上次 10 次对照','../reps_10/04-plan.png'),('上次 6 次回执','receipt.json'),('上次 10 次回执','../reps_10/receipt.json'),('签发原文','review.txt'),('完整签发对象','review.json')],[('核对后未写入','04b-checked.png'),('只改第二组','/train/options/ui/last_met_only/ui.json')])
pair('06','nav/~/stagger1',[('详情首屏','05-via-home.png'),('总览','02-home.png'),('体重对照','06-weight.png'),('页面原文','05-via-home.txt'),('合成身体包','body.zip'),('来源回执','results.json')],[('切到另一只表','../modes/other.png'),('来源变化','../modes/source-removed.png')])
pair('07','~/probes/rhr_M08',[('点 11/25 后','day.png'),('全月','first.png'),('完整月报','report.md'),('签发事实','summary.json'),('下载与账本','receipt.json'),('信号相反','../signals_opposed/report.md'),('仅末晚','../only_last/day.png')],[('选日原组','selected-popup.png'),('回全月','return.png'),('两项指标','../signals_aligned/selected-popup.txt')])
pair('08','nav/~/run1',[('运动总览','04-sports-overview.png'),('整包已处理','03-sports-duplicate.png'),('全跳过','15-unsupported.png'),('总览原文','04-sports-overview.txt'),('合成运动包','sports.zip'),('批次与行数','results.json')],[('第二次同步','16-sync-2.png'),('同库回执','../C/receipt.json')])
pair('09','nav/~/charts',[('浅色','chart-light.png'),('深色','chart-dark.png'),('总览原文','chart-light.txt'),('合成输入','body.zip'),('SVG 实测','chart.json'),('对比度与结论','../checks.json')],[('问卷对比度','/train/contrast.json')])
pair('10','layout/~/dense',[('117 组月报','390.png'),('放大至 150%','320-150.png'),('7 场','../seven/390.png'),('5 行','../five/390.png'),('完整月报','report.md'),('原始输入','raw.json'),('浏览器回执','receipt.json'),('逐例读数','../measurements.json')],[('22 例逐项对照','/layout/index.html')])
live('11','timing_inversion','week-aligned',[('最近一场','week.png')],[('上斜实休','/after/probes/rest/first.png'),('实休原件','/after/probes/rest/report.md'),('高位下拉','/after/rir_drop/live/month.png'),('下载回执','week-receipt.json')])
for n in ['A','B']:
    steps=[('练前回顾','review-390.png'),('签发周报','week/generated.png'),('同期','week/aligned.png'),('签发月报','month/generated.png')]
    if n=='A':steps+=[('11/10 反例','month/counter.png'),('记录首组','record.png')]
    else:steps+=[('录完首组','second.png'),('换重分支','../weight/review-390.png')]
    steps+=[('结束','finished.png'),('后续周报','next/generated.png'),('周报原文','week/download.md'),('月报原文','month/download.md'),('练前原文','reading.txt'),('后续周报原文','next/report.md'),('合成输入','inputs.json'),('原组与修订','records.json'),('全程回执','receipt.json')]
    more=([('上斜再完成','/after/rest/rest185.png'),('分支周报','/after/rest/next/report.md'),('分支回执','/after/rest/receipt.json'),('月报交互回放','/visual/A/month/replay.html'),('周报交互回放','/visual/A/week/replay.html')] if n=='A' else [('受影响','../affected/refreshed.png'),('无关对照','../unrelated/refreshed.png'),('受影响回执','../affected/receipt.json'),('无关回执','../unrelated/receipt.json'),('草稿与计划','../weight/receipt.json')])
    pair(n,'~/journey/'+n,steps,more)
pair('C','nav/~/C',[('导入后','02-sports.png'),('本周运动','03-workouts.png'),('点入心率','09-heart.png'),('返回','11-back.png'),('搜索别名','query.png'),('三组实绩','three.png'),('订正后','corrected.png'),('训练结束','finished.png'),('结束原文','finished.txt'),('合成输入','sports.zip'),('训练及导入回执','receipt.json'),('批次','results.json')])
files=[('订正前签发','month/390.png'),('订正后重签','corrected/corrected.png'),('旧签发原文','month/download.md'),('重签原文','corrected/download.md'),('合成输入','inputs.json'),('修订前后','revision.json'),('旧件重开','month/receipt.json')]
links['D']={'before':evidence('before/visual/A',files),'after':evidence('visual/A',files+[('受控失败','/generation/failure/390-failed.png'),('锁定后迟到','/controlled/locked/result-390.png'),('周报事实版','/explanation/week-390/pending.md'),('周报解释版','/explanation/week-390/completed.md'),('月报事实版','/explanation/month-390/pending.md'),('月报解释版','/explanation/month-390/completed.md'),('跳周跟进原文','/history/chain/fall_after_omit_no_intermediate_week/2026-12-19.md'),('历史核验','/checks/logs/chain06')])}
def prepare():
    for v in ('before','after'):
        for k in ('full_ui_'+('4.22' if v=='before' else '4.23'),'reps_6'):
            p=D/'train'/v/k
            (p/'review.json').write_bytes(gzip.decompress((p/'review.json.gz').read_bytes()))
    for row in links.values():
        for side,items in row.items():
            for item in items:
                raw=(D/item['path']).resolve()
                item['path']=str(raw.relative_to(D))
                if not raw.is_file():print('Missing',item['path'])
if __name__=='__main__':prepare()
# ID, compact title, baseline, observed change, root cause, controls, boundary, source modules, additional evidence
details=[
('01','右肩不适后，谁还能进阶','先否认再填右肩疼痛，旧回顾仍说无相关不适。持受控许可手动确认后，计划从 60 kg × 8–12 改成 65 kg × 8。','新版保留部位、原话和动作实例。未关联、暂不确定及明确受影响时均保留 60 kg × 8–12，成功采纳为 0，实绩三项均空。','旧部位匹配跳过后报，沿用了旧否认。问卷增加可选关联，回顾与候选共用适用性，事务内复算当前状态与许可。','明确本项无关、其他条件成立时，仍能明确采纳 65 kg × 8 一次。7 种过期按钮均拒写，双连接竞争、双击与重放未重复写入。','不根据文字判断病情。旧记录没有关联时需澄清。','ui/training_workbench state_log training/state_scope training/service training/review_option training/option_scope','train/summary.json train/race.json train/compat.json train/README.md'),
('02','11/24 完成，11/27 中止','周报显示最近 11/24、多 1 次，月报显示提高。中止只在签发正文中可查。','周月首层同时显示 11/24 完成 10 次、11/27 第 1 组 0 次中止、原因未记录。只计周 1 组、月 3 组。原组弹层逐条核对 UUID 和修订。末次 5 次的两种限制都显示。','中止脱离了图表投影。签发时冻结独立尝试与限制，按动作、设备、侧别、组位和负荷口径区分，跟进不跨中止串成提高。','0 RIR 正常完成，跳过和草稿不算中止。中止后 11 次另作起点，下一次 12 次可显示 +1。纯中止的后续周报说明没有新完成组。','缺失原因仍为未知。中止不补成有效 0 次。','workflows/report_attempts workflows/report_graph workflows/report_reading workflows/observation_handoff workflows/observation_followup training/daily_history ui/report_graph.js','checks/green.json after/zero_latest/live/week-attempt0.json after/holdout/break/report.md layout/after/zero_reps/report.md'),
('03','五次回落，只有一次能比睡眠','旧月报用有配对的子集概括全部，写成“回落前睡眠没有缩短”。','从合成原组独立数得 5 次下降，只有 11/5→8 两晚均 405 分钟，最近 4 次缺可比记录。保留 11/5 少睡而 8→10 次的反例。','旧判断先过滤身体记录。现在先计算同条件相邻回落，再按两端身份、来源、协议和可见时间配对，冻结分母、最近缺口和反例。','0/5、1/5、5/5、协议切换及单晚有值分开。独立上斜 3/3，移去第三晚后 1/3，下降方向未变。','身体记录仅支持描述共同变化，不提供因果或恢复评分。','analytics/report_observations analytics/weekly_observations workflows/observation_prose workflows/report_graph ai/muscle_body','checks/green.json after/holdout/full/raw.json after/holdout/removed/graph.json'),
('04','首组升、次组降','标题写“两项卧推各少 1 次，两项卧推各多 1 次”，没有组位。','平板与上斜首组各 +1，次组各 −1，夹胸持平。月报分别显示 8→11、12→9，夹胸四场均 12。首组实绩不替次组作答。','简称参与重复判断，异向任务被误合并。先按全行原始任务、组位、条件和方向分组，再生成标题和行动。','独立划船与下拉末差分别 −2、+3 和 +4、−3。另查换器械、缺位和多部位。','不能唯一对齐的组分开显示。跨年、左右侧和双器械另有 6 库服务签发，未对其逐一浏览器验收。','workflows/report_graph analytics/muscle_judgment training/daily_decisions training/session_review_reading','after/holdout/split/graph.json layout/after/equipment/report.md after/journey/B/next.json'),
('05','同重也要核对次数','计划 60 kg × 8–12 变成固定 12，旧版可直接确认，采纳后新值又称原计划。','明确采用现计划上限。上次 6 次和 10 次分别多 6、2 次。查看和核对未写计划，显式确认后只改目标组，显示当前计划及采纳前。','旧检查只按重量变化触发。比较次数范围、组位、单位和口径、休息、余力及许可，使用服务器持久化的核对事件。','6、12 只改第二组，12、6 只改第一组。已等价、无许可、未达标均不写。','数值候选由合成许可触发，不能代表真实建议。','training/option_scope training/review_option training/service ui/strength_component/workbench.js ui/training_bridge','train/summary.json train/options/ui/last_met_only/ui.json train/options/ui/first_met_only/ui.json'),
('06','从总览找到同一只表','点击主表 Z 的 64 bpm，详情自动选到另一来源或另一统计范围。','先复现 Z 本周截至当前 5 天中位数 64，另列完整 4 天 65、今天 60。手选旅行表 A 可见 91。体重期间 80.6 kg 和最近 80.4 kg 有各自名称。','旧跳转只传指标。保留统计窗口、设备、时区、截止与证据身份，区分本周入口和完整日明细。','直接进入本周、手动换表、刷新、返回、来源变化及时区切换均有回执。','日期固定在上海 12/13，其他设备厂商协议未穷尽。','ui/calendar_cards ui/overview ui/body_workspace ui/navigation analytics/workspace_summary','nav/after/checks.json nav/after/modes/modes.json nav/README.md'),
('07','点到 11/25，仍能看心率','全月引用心率 60→68→70，点 11/25 后误换成无法配对的睡眠。','选日展示 11/21 与 11/25 的 68、70 bpm，保留全月摘要。弹层有 6 个原组及其修订、观测时刻和来源。支持返回全月。','旧单日卡只展示睡眠。冻结观测、缺口、配对和反例，按选中场次从同一份签发投影，标明对应动作。','只记录 11/28 的 450 分钟可查，缺前端不补零。睡眠与心率同时出现时可分别核对。','保留原始 count/min 与 bpm 对照。SDNN 与 RMSSD 不互代，当前月报未展示独立 RMSSD 轨迹。','workflows/report_graph workflows/multi_period ui/report_graph.js analytics/report_observations','after/probes/rhr_M08/receipt.json after/probes/only_last/popup.txt after/probes/signals_opposed/selected-popup.txt'),
('08','只导入运动也有本周概览','只有运动时旧总览仍引导导入，整包重复和全跳过的区别不清楚。','本周 2 次 75 分，近 30 天 3 次 121 分。重复不写，全跳过显示读取 1、暂不支持 1。身体行数 85→86→86。','总览空态未计运动，导入反馈忽略批次原因。沿用原解析和去重，依据批次与实际范围展示。','空库、仅身体、仅历史、仅力量、混合，以及增量重复均分开核对。','仅用合成 Apple Health 包，未导入个人文件。','analytics/workspace_summary analytics/workouts importers/apple_xml ui/overview ui/settings_page ui/workout_page','nav/after/checks.json nav/after/C/receipt.json nav/README.md'),
('09','浅色下看清图表和问卷','浅色图深底配暗字，最终坐标对比度仅 1.146∶1。还发现问卷已选动作浅底白字。','坐标浅色 15.748、深色 14.223，关键点 4.405、3.542。问卷澄清提示 13.51，已选标签 13.58。保留玻璃导航与稳定的图表底色。','Plotly 继承主题与应用颜色冲突。明确数据区配色，修正提示和选中标签的最终前景色。','实测系统跟随、手动切换、减少透明度、无模糊与高对比。输入草稿、选中数据和账本保持。','无 iPhone、Safari、读屏器和实机软键盘验证。','ui/overview ui/theme ui/assets/glass.css ui/body_pages ui/health_comparison','nav/after/checks.json train/contrast.json after/flowA/receipt.json'),
('10','先看到行动和限制','390 下原 14 张图形卡中行动仅 9 张、限制 7 张完整入屏。7 场月报最后一根柱会拉宽。','390、1440、320 默认均 14/14 和 14/14。密集月报 13 场 117 组，390 行动与限制下沿分别 489.89 和 562.86 px。7 场、13 场同宽同轴。','长图挤压行动，不满一行的柱被伸展。前置判断与限制，固定列宽，选日自适应后保留当前证据。合并同一截止的无新增跟进。','4 文字分支单列。22 个样本下载一致，126 次弹层返回焦点，核对 713 行原组。','320 宽 150% 正文首屏行动 10/14，限制 4/14，其余需纵向滚动。','ui/report_graph.js ui/assets/report_graph.css ui/strength_component/workbench.js workflows/report_graph workflows/weekly_reading','layout/index.html layout/after/measurements.json layout/README.md'),
('11','比上次，还是比同期','切到同期时反向的最近变化不突出。上斜实际休息和余力差异、下拉次数增与余力降难以一起读出。','同期中位数 12.5→7.5，低 5。邻行仍显示最近 6→9，多 3。上斜手记 185→60 秒、RIR 2→0，下拉 8→11 次同时余力 3→0。','切换只改了部分字段，执行条件未进图。标题、相反参照与条件使用签发原组，不按显示串猜测。','W02 截止周三和周日分别低 4、低 3，最近均少 2。W06 全周两场，各部位一场。180 秒约定、185 秒实记、200 秒推算分列。','自报余力仅作参考。无可比条件时不作升降判断。','workflows/report_graph workflows/report_reading workflows/multi_period ui/report_graph.js','visual/A-wed/wed/receipt.json visual/A/week/receipt.json layout/after/W06/report.md after/rest/next/report.md'),
('A','月中见顶，只完成平板','旧版可切参照和记录首组。点击反例后缺少直达全月的返回按钮，缺口只能继续查原文。','同库生成周月，点 11/10 查看 405 分与 9→10，返回后夹胸稳定。12/5 只录平板 60 kg × 10，RIR 2。下一周只更新平板，上斜待查，原下载未改。','报告与本场输入过去分散。按签发原组核对反例，开场落到第一个可记录组，跟进保留未完成任务。','独立分支再做上斜 10 次，RIR 0、手记 185 秒，条件改变不更新原判断。','离线回放是签发图表的交互副本，训练录入用截图及回执复核。','workflows/report_graph workflows/observation_handoff ui/report_graph.js ui/strength_component/workbench.js','after/journey/A/receipt.json after/rest/receipt.json visual/A/month/replay.html'),
('B','先录第一组，再查第二组','旧版标题丢掉组位。原有记录顺序与换重后草稿能保留。','双卧推首组 10→11、次组 10→9。先手记平板首组 12，下一份周报只更新该组。65 kg 另记，草稿仍在。右肩影响平板和明确无关分别验证到实例。','回顾的观察重点与实际输入顺序需要分开。增加实例关联、旧签发过期和后续组位检查。','平板明确无关时不消除上斜的待核对状态。试验含问卷回答与版本时刻断言。','开场无受控进阶许可。合法计划写入与过期拒写另见 01 和 05。','training/state_scope training/daily_decisions workflows/weekly_reading ui/strength_component/workbench.js','after/journey/B/next.json after/journey/affected/receipt.json after/journey/unrelated/receipt.json'),
('C','从空库到第一次自由训练','旧版可保留三组实绩和首组订正。纯运动总览、来源与空白训练重复入口需要修复。','同库完成运动、重复、跳过、身体与两次同步，查心率换表后返回。搜索杠铃卧推，录 32.5、33.75、33.75 kg，首组由 8 改 10，末两组各 9，结束仍为三组。','贯通既有运动统计、导入批次、来源导航与自由记录，减少同功能入口。','RIR 留空、0、2 保持有别。订正组 UUID 和发生时刻不变，原修订可追溯。','日期由隔离的合成时钟提供。未测试真表同步。','ui/overview ui/body_workspace ui/settings_page ui/strength_component/workbench.js','nav/after/C/receipt.json nav/after/checks.json nav/README.md'),
('D','订正、解释与历史签发','4.22 当时签发的 8 次在订正后仍可重开，作为需保留的正例。旧中止卡和心率选日存在缺口。','11/25 上斜修订 2 的 8 次改为修订 3 的 7 次。旧周月和练前仍是 8，重签月报是 7。事实与受控解释分别签发、下载。迟到回答未覆盖锁定实绩。','新冻结字段必须有独立版本和历史读取路径。历史只用原对象，新签发重新取截止前合格修订。','6 个旧版本各 3 份加 4.22 图形跟进共 19 份，53 项跨周跟进。原失败例可读可下载事实。','真实模型请求为 0，不能推断模型质量。没有在旧客户端直接写新版库。','workflows/period_report workflows/report_catalog workflows/report_objects training/session_review','visual/A/revision.json controlled/receipt.json generation/failure/result.json checks/logs/chain06 compat/follow/new/next/receipt.json')]
links['02']['after']+=evidence('train/attempts/after',[('再次中止原文','stop/next.md'),('下一场三分支','checks.json')])
links['03']['after']+=evidence('after/removed-night',[('同库删除一晚后','reissued.md'),('删除前后签发身份','receipt.json')])
links['04']['after']+=evidence('train/extra-history/after',[('跨年和左右侧','checks.json')])
