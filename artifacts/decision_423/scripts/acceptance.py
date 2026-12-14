"""Compile the matrix with real evidence and scale figures. Run publish.py before and after."""
from cases423 import D,J,text,dump
a=J('checks/audit.json')
proof=J('source/proof.json')
m=J('layout/after/measurements.json')
b=J('layout/before/measurements.json')
cases=J('cases.json')
passed=all(x['browser_pass'] for x in a['scale'])
status='四组实测均在要求内' if passed else '部分重开计时未达标，见下表'
assert a['candidate']==proof['candidate']
dump('validation.json',dict(version='4.23',base=proof,results=a,requirements=cases,
    screen_positions=m,original_screen_positions=b,nav=J('nav/after/checks.json'),training=J('train/summary.json'),
    before=J('checks/red.json'),after=J('checks/green.json'),interim='checks/interim/',timing=status,
    unverified=['iPhone / Safari / WebKit','原生软键盘和 VoiceOver','真人理解与训练成效','真实模型及生产环境'],
    known_limits=['大字有纵向滚动','月报不展示 RMSSD 独立轨迹','不支持 DecompressionStream 时大型图表不可用，正文与下载可用']))
s=f'''# HealthZIP 4.23 开发与验收报告

**2026 年 12 月 14 日上海时间 · 工作树本地交付**

[离线修前修后对照](index.html) · [断网操作](checks/offline/proof.json) · [原文库](library.html) · [验收表](acceptance_423.csv) · [机器核验](validation.json) · [独立试读](review.md) · [重放](replay.md) · [恢复与回滚](rollback.md)

## 用户决策与结论

三项 P0 均通过指定合成输入和正常对照。右肩不适未排除前，服务拒绝改计划，用户仍可记录。中止放在最近完成旁边，不能把 11/24 误当作最后尝试。睡眠对照明确只有 1/5，最近四次回落不能用这一对睡眠概括。另 8 项及 A–D 已实做和复测。以下结论只对所列环境、数据与步骤负责。

- 修前先锁定正确行为，见 [预期](checks/expected.md)。在旧签发和真实 4.22 浏览器重放上执行新判据，报告 12 项不满足、2 项对照满足，练前 60/88，总览与导入 14/28。原附件检查见 [原始材料校验](checks/sha.log) 和 [旧证据检验](checks/old.json)。
- 最终报告核心断言 14/14，练前 91/91，总览和导入 28/28。练前检查数随有无合法写入改变。修前与修后均跑原 37 组服务输入及 9 条浏览器路径，新版另加 3 条显式关联。进阶补测 9 组合、7 次旧按钮拒写、2 次连续重签、3 个并发情形与实际双击。见 [训练回执](train/README.md)。
- 后续再次中止等三条服务分支 43/43。同名双器械、单侧缺失、跨年无部位后蹲等 6 套额外合成库，周月 12 份服务签发，97/97。详见 [尝试](train/attempts/README.md) 和 [跨年与实例](train/extra-history/README.md)。这些服务检查单列，不当作浏览器成功数。
- 实际浏览器 Chromium 159.0.8154.6。正式入口为本机 Streamlit、真实训练组件和临时 SQLite。无真实模型请求，未接触生产或个人数据。报告受控成功回答 4 次，周月各在 390、1440 各一次。练前内存回答 2 次，其中 1 次在首组锁定后迟到。另一次周报故障注入在真实模型传输前抛出，仍可下载事实版。受控训练许可单列，不属于模型回答。单元测试内的替身不计产品路径次数。
- 产品基线为 `fc6f858672e13617f25a0e1f9302e268e9234755`。本地 `{proof['branch']}` 工作树 HEAD 为 `{proof['head']}`，产品相同。原有 3 个删除与 16 个未跟踪项未纳入补丁，见 [初始状态](checks/initial.txt)。未提交、推送或部署。

## 两条事实和写入路径

~~~text
本场问卷 _pre_state → state_log.save_state 写 subjective_log、source_revision
  → state_scope.visible_answers / action_scopes / session_applicability
  → current / session_review_facts → daily_decisions → session_review 签发训练事件
  → option_scope.bind_confirmations → review_option.resolve_review_option
  → workbench.js 查看、必要时核对 → training_bridge 显式确认
  → TrainingService.apply_session_review_option 事务内重读工作区、场次、组位、许可、
    计划和状态版本、候选、草稿、锁定与请求身份 → 目标组计划和采纳事件
  → 另行 edit_set 写实际完成 → 结束场次 → 下一份周期报告按组跟进

work set / training_event + health_sample / source_revision → multi_period 截止时可见的原组与观测
  → analytics.muscle_judgment → report_observations / weekly_observations
  → 邻接、可比性、暴露区间与来源 → report_reading / report_graph / report_attempts
  → period_report.create_report → report_objects 冻结阅读对象、证据和逐组详情
  → joint_period_report 写 manifest 与 Markdown → load_report 按已签发 ID 读
  → report_observations / report_graph.js 的图、弹层、原始正文及下载
~~~

主动确认与实绩写入相互独立。旧签发仅用于回看，不能作为今天的计划许可。身体来源跳转也保留指标、统计定义、时区、窗口和证据身份，源已改变时提示核对。实际版本为 joint-period-report-4.23.0、report-reading-view-11、observation-reading-9、report-observations-9、working-set-graph-2、session-pretraining-review-1.10.0、training-state-scope-3。图 1 保留历史渲染。日报原版本保持。仓库内部迁移 8→9，schema_version 为 5，新增关联可空，旧回答不回填。候选、签发和事实身份随依赖变化，历史下载按原字节读取。

## 逐项证据
'''
for row in cases:
    def show(side):
        return ' · '.join('['+x['label']+']('+x['path']+')' for x in row['sides'][side])
    files='、'.join('['+f.split('/')[-1]+'](source/files/'+f+')' for f in row['files'])
    s+=f"""
### {row['id']}　{row['title']}　·　{row['status']}

- 任务要求　{row['expected']}
- 修前核实　{row['before']}
- 原因与修复　{row['reason']}
- 现场实测　{row['after']}
- 正常对照　{row['control']}
- 边界　{row['limit']}
- 主要代码　{files}
- 修前　{show('before')}
- 修后　{show('after')}
"""
s+='''
## 真实视口与可达性

保持原 18 例的 14 份图形和 4 份文字身份。1440×900 行动及限制均保持 14/14。390×844 从 9 和 7 到 14 和 14，320×844 从 7 和 5 到 14 和 14。320×844、150% 字号从 0 和 0 到正文 10 和 4，此时允许纵向滚动，含内边距的元素为 10 和 2。使用 DOM Range 正文下沿和实际遮挡命中，不以标题或隐藏文字代替。

表中单位为 CSS 像素，每格为行动 / 限制。最后一列为大字正文露出所需的额外滚动距离。更多场景见 [固定分母、截图、宽高、文字分支及弹层](layout/index.html)。

| 场景 | 390 修前 | 390 修后 | 1440 修后 | 320 修后 | 320 大字 | 大字需滚动 |
|---|---|---|---|---|---|---|
'''
for k,v in m['cases'].items():
    if '390-100' not in v:continue
    def fmt(d,view,f='bottom'):
        box=d['cases'][k][view]
        return ' / '.join(str(box[x][f]) for x in ('hz-step','hz-safety'))
    s+='| '+k+' | '+' | '.join([fmt(b,'390-100'),fmt(m,'390-100'),fmt(m,'1440-100'),fmt(m,'320-100'),fmt(m,'320-150'),fmt(m,'320-150','scroll')])+' |\n'
s+=f'''
其余 4 份文字为 W08、W09、body 与 zero_reps。另测 7 场、13 场 117 组、5 行、同名长器械。22 份均下载核对，126 次弹层返回焦点，713 行原组。颜色采用最终 SVG 及背景，见 [实际主题测量](nav/after/checks.json) 与 [问卷测量](train/contrast.json)。横竖切换、键盘、主题和草稿状态有回执，真机与软键盘未测。

## 回归、历史与重开性能

- 同一候选全量 pytest 收集、启动、结束均为 {a['pytest']['expected_count']}，通过 {a['outcomes']['passed']}，失败、跳过、预期失败、意外通过、重复、漏跑、未完成均为 0。20 分片，前后代码一致。Node 20/20，两个 JS 语法检查、Ruff、git diff --check 均通过。专项 94、训练 96、导航 62 不与全量相加。[全量摘要](checks/full/summary.json) · [事件和分片](checks/full/collection/nodes.json) · [Node](checks/logs/node06)
- 主矩阵 27 组训练史各周月共 54 份服务签发。原 15 组共 30 份浏览器抽样。身体和密集补测 13 份中原 8 份浏览器路径全测。追加 7 份浏览器签发含其余 5 种输入、睡眠缺口加心率、SDNN 与 RMSSD 共存，独立计数。实际导出、错误数组、签发身份和账本由 [核验器](scripts/audit_delivery.py) 重查。
- [跨周 53/53](checks/logs/chain06) 包含跳周后末次 9 比上次 11 少 2、比最初 8 多 1。4.17 至 4.22 的 W02、ordinary、M01 共 18 份，另含 4.22 图形跟进。每份在候选独立副本读 31 次，并核对 390 和 1440 下载、原签发对象、工作区文字与账本。新签发身份不与异库的 ID 混比。
- 规模实测为 HiSilicon Kunpeng-920、192 个逻辑 CPU，Linux aarch64，临时内存文件系统。未清系统页缓存。全量结束后顺序测四组，使用过的机器仍有共享负载。热读为 30 次升序第 29 个值，计时包含历史入口点击到签发标识挂载并处于空闲。首次上限 3 秒，热 p95 上限 1 秒。服务生成只观测。{status}。

| 周期与库 | 工作组 | 首次生成 s | 首次重开 s | 热读 p95 s | 字节核对 | 结果 |
|---|---:|---:|---:|---:|---:|---|
'''
for r in a['scale']:
    name=('周' if r['period']=='week' else '月')+(' · 普通' if r['scenario']=='personal' else ' · 多目标')
    s+=f"| {name} | {r['audit']['work_sets']} | {r['service_cold_generation_s']:.3f} | {r['browser_first_reopen_s']:.3f} | {r['browser_hot_reopen_p95_s']:.3f} | {r['downloads_verified']}/31 | {'通过' if r['browser_pass'] else '未通过'} |\n"
s+=f'''
多目标月报合计 966 组，其中 918 组已有目标归属、48 组未归属。918 行按首次展开生成，未将 48 组补入已有部位。图表大于 256 Ki 字符时使用 gzip 封装，浏览器在解压挂载后才发布图表签发标识。实测 4 组各 31 次，124 次身份和下载均通过。浏览器热 p95 按原始时间次序去掉首次，再取排序第 29 项。

最终外层并行命令会话退出码为 143，未能写出预期的收尾标记。各程序的独立退出记录共 24 项，均为 0（包含一次明细表驱动适配后的重跑）。性能脚本的独立日志和逐次回执均完整，另在独立目录用原四份合成库及全部回执再执行 verify.py，返回 0，汇总文件逐字节相同。见 [规模核验](scale/verify.log)、[独立复核](scale/independent-check.log) 和 [全量节点](checks/full/summary.json)。不依据外层进程状态推断子项通过。

## 失败、排查与重测

1. 首轮全量 4,409/4,430，有 21 处失败，包括临时树缺少 Git 元数据及解释、旧签发预期不一致。第二轮针对失败重测。早期 JS 通过语法检查但宿主 HTML 清理器误判比较符，真实页面未挂载，现有浏览器与嵌入测试双重检查。第三轮 4,448/4,453 的 5 项余力回归已修正。原始日志在 [排查目录](checks/interim/full03.json) 和 [布局记录](layout/README.md)。
2. A 原驱动把 6:45 的页面文本误判为缺失 405 分，改为同时核对弹层。早期 B 问卷提交时间落在模拟截止之后，旧状态被按规则读取。改为同时控制问卷和 SQLite 可见时刻，验证前后版本及动作实例。后续一次详情措辞断言误写，修正后同候选复跑。无真实按钮被强制点击。原重复中止跟进把“没有新完成组”写成没有新记录，增设失败测试及三条分支回归。
3. 第四轮 4,453 项全量通过，但多目标月报并发重开 1.493 秒。第五轮 4,454 项通过，独立热读 1.339 秒，超过预算。压缩大型冻结 JSON、按需生成逐组表格后仍有慢读。加入仅当前会话复用的一份已解码投影，要求库、引用、解码版本与重读对象全文全相等。签发元数据和 Markdown 仍每次从原件取。表格展开事件异步，最初立即数行失败，改为等表格实际可见，保留相同逐行校验。见 [旧版性能](checks/interim/scale05-results/summary.json) 和 [918 行及降级实测](layout/scale/README.md)。
4. 独立留出中，前序平板中止导致上斜此前实际完成组数变化，不应判 +2。保留首次失败，另加上斜排在首位的样本验证 +2。额外跨年测试发现同场重复动作误写换序并带入另一侧相邻引用，现明确重复实例、单侧标注和本行引用。实际删除睡眠初次指定错导出方命名空间，删除为 0。以同一导出方和 ID 重放后，原库 3/3→1/3，原件不变，见 [删除回执](after/removed-night/receipt.json)。导入删除时需使用导出方命名空间，设备显示名不能直接代替。
5. 其他驱动初始失败、临时服务退出、选择器调整及修前记录均单独保存，见 checks/interim、train/initial、train/logs、nav/initial 和 layout/initial。保留旧结果用于追溯，最终数字只用候选 06。已确认的测量边界包括 320 大字需纵向滚动，单侧 Markdown 摘要仍主要用条件编号，RMSSD 未在此月报单列，不支持浏览器原生解压时大型图表降级为正文与下载。未测 iPhone、Safari、WebKit、VoiceOver、真实软键盘、真人理解率、实际训练效果、真实模型或生产部署。

## 可复核的代码与交付

[65 个变更文件](source/changes.txt) · [本轮补丁](source/HealthZIP_4.23.patch) · [应用与反向验证](source/proof.json) · [交付核验脚本](scripts/audit_delivery.py)

- 基线摘要　`{proof['base']}`
- 最终候选摘要　`{proof['candidate']}`
- 补丁 SHA-256　`{proof['patch_sha256']}`

基线 946、候选 952 个受测文件，忽略安装产生的 egg-info、字节码和缓存。逐文件比对临时副本应用与反向还原。交付目录另有完整变更后文件、合成输入、日志、下载与验收记录。归档不含 SQLite 库、私钥、外部许可索引或私人健康数据。
'''
write=D/'acceptance.md'
write.write_text(s)
print(status)
