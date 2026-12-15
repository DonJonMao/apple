# 身体数据、总览和自由记录的验收

本组只用本地合成数据。对照目录为 `before/apple` 和 `after/apple`。每条流程在独立新库内连续操作，手机与桌面也各用一个库。修前取提交 `0c6025235ee4a196c1d85e92aefa04068cc4a53f` 的副本。修后数据来自冻结副本 final4，覆盖两个视口、迁移、专项、问题分析和顺序回归。实际加载路径见 `loaded.log`、`C-loaded.log`、`C1440-loaded.log`、`I-loaded.log`、`I1440-loaded.log`。早期候选失误与复核另保留在 `checks/interim/apple2/`、`checks/interim/apple3/` 和 `checks/interim/apple3-clock/`。

## 从结果开始

| 项目 | 修前观察 | 修后实测与正常对照 | 在两份目录中对读 |
|---|---|---|---|
| 12 最近实测 | 家用秤页把日中位数 80.0 kg 写成“最近一次体重” | 12/13 20:00 实测 82 kg，当日日中位数 80 kg，共 2 次。逐次首末 +1 kg，按日首末 −1 kg。月卡仍为两个日值的平均 80.5 kg。旅行秤 74 kg 单列 | `I/03-month`、`05-weight-card`、`06-custom-weight`、`07-custom-weight-chart`，另一来源见 `browser.json` 和 `refresh/refresh.json` |
| 13 晚到记录 | 选 12/12–13 后，体重、步数和运动页提示无记录。本月有记录，睡眠本来正常 | 当下查询可读腕表 300、1,100 步，手机 900 步。腕表跨夜净睡眠 7.5 小时，手机 6 小时。跑步 1 次 60 分钟。回放至 13 日结束时看不到 14 日才导入的记录 | `I/06` 至 `12`，`custom.json`、`dates.json`、`refresh/refresh.json` |
| 14 同包扩大范围 | 同一个 ZIP 依次关、开、开、关，周期条数一直是 0 | 0→1→1→1。首次明确打开后只新增 1 条，其他健康与运动已存在 14 条，再关不删除。旧批次缺范围、失败重试和不选时不保存敏感载荷另有专测 | `I/02-import`、`16-cycle`、`17-cycle-again`、`18-off`、`backend.json` |
| 15 同步标识冲突 | 先后导入晚间 82、80 kg 均混入统计，单独导新版与合并日值不同 | 旧来源的同步字符串无法证明修订，原值均保留为待核对。两条暂不参与，早 78 kg 仍在。确认晚 80 后当日 79，家用秤本期代表值 80.0。旅行秤 74.0 不变。旧报告字节不动 | `I/19` 至 `21`、`24-reopened.md`、`25-new.md`，`backend.json` |
| 16 总览入口 | 已有运动和身体资料时，手机首屏看不到开练操作 | 首屏可见“开始训练”，训练中显示“继续本次训练”。继续、结束前后同一组 37.5 kg × 7、RIR 0，训练完成数 0→1，工作组数维持 1 | `I/03-month`、`resume/active.png`、`resume/ended.png`、`resume/resume.json` |
| 17 公共控件 | 浅色数字和日期的文字对比度 1.01∶1，折叠标题 1.07∶1 | 浅色两者 15.75∶1，深色 14.22∶1。开关“减少透明度”、系统深色、周月设置、日历和步进输入已覆盖 | `controls/controls.json`、`controls.log` 及同目录截图 |
| 19 运动附属行 | 三个不同导出包，运动 1 项，统计与事件各 1→2→3 行 | 三轮均为 1/1/1。另一个带新事件的包得到 1/1/2，再传不变。修前重复行只证明写入风险，不能据此推断运动总量翻倍 | `backend.json` 的 a、reexport、correction。新事件见 `I/22`、`23` |
| 20 顺序依赖 | A、B 单跑通过，A→B 一项失败，B→A 通过。两种混排各 17 过 1 败。原顺序 233 过 1 败，调换后 234 过 | 单跑、双向、两种混排各 18 项、原 234 两个顺序全部通过。证据脚本按当前目录各收集 239 项也通过 | `a.log`、`b.log`、`ab.log`、`ba.log`、`mixed.log`、`permutation.log`、`regression*.log`、`reordered*.log` 和对应 `.exit` |

### 流程 I　补入上周末、确认订正、重看报告

上海时间 2026-12-14 17:00 从空库总览进入“导入与同步”，用文件上传和“流式导入”。回到总览选“本月”，先看卡片，再点“查看体重”。卡片默认限家用秤，直接进体重页或改选记录来源才能查旅行秤。自定义控件用键盘逐段输入，勾选“使用上述日期范围”。展开后才看到“按当时已知资料回放”。查完切回当前资料，再从“切换主题或指标”去活动、睡眠，从训练页查运动记录。

本月有跑步、没有力量工作组。早期候选笼统写“本月还没有已完成的训练记录。”并让没有计划的用户“下次按原计划训练”。最终月报首层明示“本月没有已完成的力量工作组记录。”“跑步等运动另列在运动记录里。缺少工作组记录，无法判断力量表现。”下一步改为“下次做力量训练时，记录器械、负荷和实际完成量。”手机、桌面的新旧下载原文与首层都已核对。体重证据要展开“身体证据与反例”或查看下载原文。这里检验身体事实和报告冻结，没有拿无力量样本判断力量趋势。

签发并下载后，返回设置修改许可，按原字节重传两次，再关闭。传入修订包后点“核对体重记录”，看清 82 与 80 两行、设备、原版本和导入时间，选择“按 80 kg 统计”并确认。再传新增事件包两遍，回到“已保存的复盘”打开并下载，最后返回当前周期另签一份。每一步用新只读连接取表计数、来源、原值状态和报告 ID、原文、载荷的摘要。

- 手机 `I` 为 390×844，桌面 `I1440` 为 1440×900。各目录含 `steps.json`、原始 ZIP、逐步 `.png`、`.txt` 和三份下载 `15-old.md`、`24-reopened.md`、`25-new.md`。截图是当前视口，`.txt` 是可滚动页面文字。`steps.json` 的 visible 是视口内部分可见元素，dims 依次为视口宽、主区客户宽、主区滚动宽及纵向滚动位置。
- 两个视口各自修前 21 步、修后 25 步，均走到新签发。修前没有相应的回放开关、手机步数行和冲突确认按钮，未伪造 08、10、20、21 的点击和截图。旧、新签发指同一库内核对前后两份，不能将其中任一份的 ID 与另一套库对齐。
- 修后手机旧件及重开件 SHA-256 同为 `a8e7ce1dc6d2c66f37ed9bc8bffe58b63bc4f7991c1082a4054bba13a45d8581`，新件 `3d4b400cfe0c487aa929cff5064e5f32d4d79bc574f0e99faad38b0cd0bb3a12`。桌面对应值为 `278c642f11c2f4890ad42ef35cec0ece73a99cbbd2d0483045766c41cf92388e` 与 `5a73575e140a48414c4e8723e0fd476560c1cd6d4aab9989846e234baa17078e`。
- `refresh/` 另用一套桌面数据，12/11 空日→12/12–13→回放→当前→旅行秤→刷新并重选同一日期→家用秤。核对了来源，刷新后手动重选日期，没有宣称日期自动恢复。

### 流程 C　从空库到三组自由训练

上海时间 2026-12-13 16:56 从总览开始。上传 3 项运动，本周只含骑行、跑步共 75 分钟。重导提示“此前已导入，未重复写入”，未知指标提示“暂不支持 1 条”。导入身体包，扫描两次增量目录，健康样本 85→86→86。总览看 Z 主手表 61.0 bpm，在身体页改 A 旅行表为 91.0 bpm，点“返回总览卡片”仍是主表 61.0。开始训练，按别名“杠铃卧推”找到“杠铃平板卧推”，首组 32.5 kg × 8，第二、三组均 33.75 kg × 9。余力分别未填、0、2。订正首组为 10 次，核对原组身份和发生时刻再结束。该流程修前也能完成，作为正常对照。

`Cdriver/C` 与 `Cdriver/C1440` 的 `results.json` 含导入、切表、返回各步的读库结果。`receipt.json` 含训练写入、订正前后数据及最终独立查询。修前、修后均从总览入口真实点击。手机沿用 4.23 流程，桌面仅把视口与菜单切换改为顶栏选择。

## 迁移、正确性和限制

- 观察窗是本地日期从起日零点到止日次日零点的左闭右开区间，截止不超过现在。一般历史读取用当前可见修订，回放和签发使用既定时点。底层全局过滤未放宽。`tests/integration/test_apple_history_424.py` 另用 2024 年独立夹具，覆盖显式主测量、同秒并列、磅换算、其他来源复用标识、删除、止日午夜、跨时区、未获许可、失败后重试、同版异值、反向导入、第三份到达使旧选择失效，以及子项元数据、空值、换序和一包内同类多次事件。与原专题合跑 54 项，见 `after/apple/apple-tests.log`。
- `migration.py` 读取修前流程 I 的真实合成库，通过 SQLite backup 生成副本，模拟迁移中断，校验成功升级、重复重开、核对体重、重复导入、备份恢复和原副本保持。`migration.json` 比对两个旧签发的身份、时间、原文和载荷 SHA-256，逐阶段完整性检查均为 ok。schema_version 仍为 5，仓库迁移修订从 9 到 10，附属观察账本修订从 1 到 2。`import_batch.apple_scope_json` 仅用成功批次累计覆盖，`apple_weight_decision` 保存用户选择。提交选择前在写事务里重新校验候选修订摘要。
- 旧版没有可靠的运动子项批次身份。旧库保留统计 3 行、事件 4 行供当时回放，升级后的当前有效行为 1、2，其余同值行标为 `legacy_duplicate_unverified`。旧数据无法证明完全相同的同包重复次数，仍需保留原包查证。新导入按同包出现次数处理。回滚已实测恢复旧副本，未验证旧程序直接打开升级库。
- 顺序复现 A 是 `test_shared_navigation_retains_an_active_saved_draft_when_switching_body_workspaces`，B 是 `test_overview_direct_training_counts_only_completed_facts`。首次导入时绑定了 A 的临时日期替换，现从使用模块在调用时取函数。此项证明测试污染，不能推出线上用户一定看到旧日期。`exact.sh` 从基线收集原顺序和调换顺序的节点清单，另在候选副本执行。两批与增量脚本及全量有重叠，不能累加。
- 公共控件 34 个状态，按实际文字填色、透明度、背景层和伪元素计算。浅、深色日期及数字边框分别 4.57、6.62，日期键盘焦点和选中日历文字 6.14，禁用日历和禁用减号 6.25。加减按钮 44×44 CSS 像素。日历日期格仍约 24–32 像素宽、24 像素高。只测了选中的控件和边界。总览、体重、自定义分别在 390×844、1440×900、320×844 默认字号及两种窄屏 150% 字号下检查主区无页面横滚。字号测试仅将根字号调到 24px，实测对照 16px，未更改产品文字、可见性或容器。未将其当作系统动态字体测试。
- 签发链接使用 `st.link_button`，实际渲染为锚点。早期普通按钮规则没有覆盖它，浅色文字对比度仅 1.08∶1，边框 1.83∶1，见 `checks/interim/apple3/apple/links.log`。`after/apple/links/controls.json` 测量同一控件的文字与边框。浅色常态文字 15.75、悬停和键盘焦点 13.58，边框分别 4.57 和 5.85。深色常态文字 14.22、悬停和焦点 9.97，边框 6.62 和 6.70。实测尺寸从 180×40 调至 180×44。通过 Tab 再 Shift+Tab 实际移入，检查焦点轮廓及报告地址。`after/apple/links/link-light-focus.png` 为浅色键盘焦点。此处只检查有可用地址的链接，未测试禁用链接。另见修后流程 I 的 `25-new.png`。
- 这是 Chromium 159.0.8154.6 模拟视口的内部检查。没有 Safari、WebKit、实体手机软键盘、读屏和真人试用结果，也没有完整无障碍认证。`controls.py` 从指定工作区直达，用已生成的合成库和受控到达时间测控件。正式 C、I 走总览、导航、文件上传和训练按钮。`custom.py` 为 AppTest。`replay.py` 含服务层和浏览器两部分。`dates.py` 从专题地址进入。Streamlit 控制台有 `use_container_width` 弃用及 `body_custom_dates` 同时设置默认值与会话状态的告警，见 `custom.log`。完成的 C、I 浏览器回执无页面异常或外发请求。
- `pilot/` 保留开发期失败。一次旧摘要元数据回填后重复导入仍为 completed，补写旧摘要后重测 19 项通过。新增测试曾使用不支持的 count 表名，测试改为 SQL 查询。初次旧版没有手机行，驱动等待超时，现只在该行存在时拍摄，验收仍要求实际值。天数改变折叠后最初无法点击，驱动重新展开。中文字体缺失后改用本地 CJK 字体重拍，未打包字体。早期浏览器默认字号设置没有生效，改测实际根字号后发现窄屏日期被裁切，`pilot/custom-390-150.png` 为中间失败，最终截图见 `after/apple/controls/`。

## 只读核验与重跑

离线在交付根目录运行 `python apple/verify.py`，只需 Python 标准库。它核对 C、I 两个视口的终点、旧件与重开件、独立数据库回执和顺序结果。`judge.py` 按本轮产品预期检查手机流程及专题，并在传入目录生成 `judge.json`，请传新运行目录。修前返回 1，修后返回 0。若驱动中断，先检查各自 `.exit` 和日志。

下面命令需要 Bash、GNU date、Linux gcc、本地中文字库、项目测试依赖、Playwright、与其匹配的 Chromium。将 `D` 设为交付根，`BASE` 和 `CANDIDATE` 分别指向独立的 4.23、4.24 源码副本，`CHROME` 指向可执行文件。均用绝对路径。使用不含模型凭据的隔离环境，所有输出写入新目录。以下命令直接用交付内的驱动和合成生成器，不依赖真实数据。

```bash
set -eu
export D BASE CANDIDATE CHROME
export RUN="$(mktemp -d)/apple-run"
export E="$RUN/evidence" OLD="$RUN/old"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export SET_APPLE_CLOCK=1
mkdir -p "$E/tests" "$OLD/nav" "$RUN"/{before,after}/apple
cp "$D/scripts/"{regression,reordered}.sh "$E/tests/"
cp "$D/before/apple/Cdriver/"{calendar.c,calendar_app.py,flow_c.py} "$OLD/nav/"
for phase in before after; do
  cp "$D/$phase/apple/"{replay,dates,custom}.py "$RUN/$phase/apple/"
  export ROOT="$BASE"
  if [[ $phase == after ]]; then export ROOT="$CANDIDATE"; fi
  export PYTHONPATH="$ROOT/src:$ROOT:$ROOT/tools:$ROOT/tests/training"
  cd "$ROOT"
  rc=0
  bash "$D/apple/base.sh" "$phase" || rc=$?
  if [[ $phase == before ]]; then test "$rc" = 1; else test "$rc" = 0; fi
  bash "$D/apple/desktop.sh" "$phase"
  bash "$D/apple/desktop-c.sh" "$phase"
done
bash "$D/apple/exact.sh"
python "$D/apple/judge.py" "$RUN/after/apple"
python "$D/apple/verify.py" "$RUN"
```

原任务包也可先在空目录按其 `prepare.py` 生成 `RUN`，让 `E` 指向解压的证据目录、`OLD` 指向旧交付，并略过上述目录创建及复制。发布前本轮运行按负载分批，原顺序脚本复用同一份冻结源码的独立回归输出，`resume.py`、`refresh.py` 等曾单独启动，`base.sh` 汇总为一条重跑入口。`browser-baseline.sh` 只用于最初缺字体后的部分重拍，无需在新目录重跑时重复执行。原三份 Apple 探针本轮直接使用 12/14 的时钟，另已核对 17:00 的进程偏移方式。`SET_APPLE_CLOCK=1` 或在其他日期重跑时对它们使用隔离时钟，其余交互脚本自行对齐应用与浏览器。只改本地测试进程时间。`collect.py` 复制截图、原文、合成 ZIP、回执和日志，替换本机目录，不带用户数据库、临时库和二进制时钟。

## 问题分析页追加抽查

`apple/questions/` 为 final4 的独立浏览器检查。用 7 份新库，分别走总览、菜单、复盘、问题分析、本月、选题，记录 43 组 390×844 的截图和可滚动文字。查询前后另连 SQLite 比较样本、实绩字段、训练事件和签发计数，没有变化。`receipt.json` 含输入快照、逐页宽度和异常列表。此项只测试候选，不将其计入修前复现。

- `empty`、`strength`、`weight`、`sleep`、`sdnn` 分别为空、仅力量、仅体重、仅睡眠、仅 SDNN。`combined` 含两次同组卧推、体重、睡眠和无已知协议的 SDNN。数据由既有训练服务测试夹具和 Apple 导入器准备，来源账本可见时点设在 12/14 上午，身体资料按 12/12–13 发生。问题页操作全部来自浏览器。`source.zip` 是生成素材，`input.zip` 为剔除无关记录后实际导入的合成包。
- W4 展开“普通训练的完整轨迹与阶段对照”，看到 12/12 和 13 日第 1 组 60 kg × 9→11。选择家用秤和旅行秤，身体证据切换，原组不变。按历史时点回放只剩已记录卧推。旧目标与行动入口受既有 `legacy_actions=False` 合同限制，见 `tests/science/test_product_period_context.py`。本次不据此声称已验证旧目标重新启用。
- W5 并列 82 kg 末次、80 kg 日值和 80.5 kg 期间代表值。13 日 18:03 结束的卧推只用此前已称的 78 kg，20:00 的 82 kg 不会倒算这次相对重量。只选旅行秤，看到 12 日 74 kg 配 9 次。回放看不到次日补入的称重，切回当前后两台秤恢复。
- W6 单类输入提示所缺维度。无已知协议时没有产生可用关联。`known` 为单独的正反对照，导入后只在该合成库中为样本及修订载荷注明测试协议。腕表睡眠结束于 07:00，净记录 7.5 小时。06:15 的 99 ms 早于结束，08:30 的 46 ms 配上。前一条的排除原因和后一条配对见 `known/paired.json`，由浏览器操作结束后的独立分析取得。仅一个配对日，页面提示“本组暂不能估计条件关联”。
- `checks/interim/apple2/questions/known/W6-unpaired.png` 中，排除项的“实际 SDNN”显示 None，未配对散点横轴采用 UTC。原因是诊断分支只保留记录 ID 和排除原因，图表直接使用 UTC。`checks/interim/apple2/w6-fail.log` 中新增两项均失败。现在每条未配对观察保留实测值、设备、时刻、单位、来源引用及原因。无条件标识的同日多次测量不再折成一个日值。初始值不变，界面将配对、原始数据、散点与时间窗显示成分析时区。空数据结果先显示缺项并提供核对入口。缓存版本 `question-period-context-3`。`known/W6-unpaired.png` 可读“2026-12-13 06:15:00 · 腕表 · SDNN 99 ms”和原因。`after/apple/W6-tests.log` 记录新旧 25 项通过。
- final3 首轮并行试读时，known 库选 W6 后还未渲染完成，截图仍是 W5。复核发现只保留了 3 步，断言失败，见 `checks/interim/apple3-clock/`。驱动改为等待所选问题标题与配对操作可见，重跑通过。final4 七套全重跑均达终点。

离线在交付根运行 `python apple/verify_questions.py`。重跑时在上节命令之后、仍指向候选副本时运行下面的命令。

```bash
bash "$D/apple/questions.sh" empty strength weight sleep sdnn combined known
python "$D/apple/verify_questions.py" "$RUN/after/apple/questions"
```
