# 从真实浏览器核对月报

[详细逐次回执](browser.json) · [工作台与练前操作](entry.md) · [签发冻结复核](frozen.json)

Chromium 159.0.8154.6，Playwright，独立 Streamlit 服务和合成库副本。每个情景各启一次服务，先开 390×844，再开 1440×900，再开 320×844。每种宽度新建上下文。390 与 320 开启触控模拟，320 额外把页面根字号设为 200%。桌面用 Enter 打开依据，Esc 关闭。阻断本地服务之外的浏览器请求。没有实体手机、Safari 或浏览器原生缩放的测试结论。

签发标题取 scopes[0].titles.month，签发发现取 brief.finding。可见字数取默认折叠状态下报告 article.innerText，包含需下滑的可见内容，不含外层导航、隐藏内容与关闭的详情。首屏以截图为准。全文以下载 UTF-8 解码后的字符数计算。

|情景|标题 前→后|签发发现 前→后|390 可见 前→后|1440 可见 前→后|下载全文 前→后|
|---|---:|---:|---:|---:|---:|
|load4|451→21|879→94|925→583|925→584|23887→22088|
|split|37→52|742→449|926→1291|926→1294|70510→92022|
|split_quick|76→17|3496→121|5098→1019|5098→1029|120536→109191|
|different_actions|63→38|362→362|777→1053|777→1054|34918→35941|
|month_end|63→38|185→52|716→723|716→724|18634→17743|
|plan_no_start|96→26|183→104|659→642|659→643|13978→14755|

## 两个长摘要的完整原始主图标题

**load4 修前**　签发发现中的“跨场记录不足”出现 16 次。

> 杠铃平板卧推（合计外重60 kg，第 1 组）仅看记录，杠铃平板卧推（合计外重62.5 kg，第 1 组）分段看，杠铃平板卧推（合计外重65 kg，第 1 组）分段看，杠铃平板卧推（合计外重67.5 kg，第 1 组）分段看，杠铃平板卧推（合计外重60 kg，第 2 组）仅看记录，杠铃平板卧推（合计外重62.5 kg，第 2 组）分段看，杠铃平板卧推（合计外重65 kg，第 2 组）分段看，杠铃平板卧推（合计外重67.5 kg，第 2 组）分段看，杠铃平板卧推（合计外重60 kg，第 3 组）仅看记录，杠铃平板卧推（合计外重62.5 kg，第 3 组）分段看，杠铃平板卧推（合计外重65 kg，第 3 组）分段看，杠铃平板卧推（合计外重67.5 kg，第 3 组）分段看，杠铃平板卧推（合计外重60 kg，第 4 组）仅看记录，杠铃平板卧推（合计外重62.5 kg，第 4 组）分段看，杠铃平板卧推（合计外重65 kg，第 4 组）分段看，杠铃平板卧推（合计外重67.5 kg，第 4 组）分段看

**load4 修后**　签发发现中的“跨场记录不足”出现 0 次。

> 杠铃平板卧推 4×8，60→67.5 kg

**split_quick 修前**　签发发现中的“暂不比较同条件表现”出现 33 次。

> 杠铃平板卧推、上斜哑铃卧推、绳索夹胸、高位下拉、坐姿绳索划船、杠铃后蹲、杠铃罗马尼亚硬拉、俯卧腿弯举、杠铃站姿推举、哑铃侧平举 · 仅看实记，条件待确认

**split_quick 修后**　签发发现中的“暂不比较同条件表现”出现 1 次。

> 16 场、10 个动作、132 组

## 两个视口的默认画面与原组

每格按修前、修后排列。默认页面截取打开后的首个视口。点标题或身体卡可看证据，展开“原组与修订”查看 ID、实例和来源。完整图表、逐场展开、DOM 文本和下载文件在交付包的 browser 目录。

|情景|390 默认|390 原组|1440 默认|1440 原组|
|---|---|---|---|---|
|load4|[前](screens/before-load4-390-default.png) / [后](screens/after-load4-390-default.png)|[前](screens/before-load4-390-proof.png) / [后](screens/after-load4-390-proof.png)|[前](screens/before-load4-1440-default.png) / [后](screens/after-load4-1440-default.png)|[前](screens/before-load4-1440-proof.png) / [后](screens/after-load4-1440-proof.png)|
|split|[前](screens/before-split-390-default.png) / [后](screens/after-split-390-default.png)|[前](screens/before-split-390-proof.png) / [后](screens/after-split-390-proof.png)|[前](screens/before-split-1440-default.png) / [后](screens/after-split-1440-default.png)|[前](screens/before-split-1440-proof.png) / [后](screens/after-split-1440-proof.png)|
|split_quick|[前](screens/before-split_quick-390-default.png) / [后](screens/after-split_quick-390-default.png)|[前](screens/before-split_quick-390-proof.png) / [后](screens/after-split_quick-390-proof.png)|[前](screens/before-split_quick-1440-default.png) / [后](screens/after-split_quick-1440-default.png)|[前](screens/before-split_quick-1440-proof.png) / [后](screens/after-split_quick-1440-proof.png)|
|different_actions|[前](screens/before-different_actions-390-default.png) / [后](screens/after-different_actions-390-default.png)|[前](screens/before-different_actions-390-proof.png) / [后](screens/after-different_actions-390-proof.png)|[前](screens/before-different_actions-1440-default.png) / [后](screens/after-different_actions-1440-default.png)|[前](screens/before-different_actions-1440-proof.png) / [后](screens/after-different_actions-1440-proof.png)|
|month_end|[前](screens/before-month_end-390-default.png) / [后](screens/after-month_end-390-default.png)|[前](screens/before-month_end-390-proof.png) / [后](screens/after-month_end-390-proof.png)|[前](screens/before-month_end-1440-default.png) / [后](screens/after-month_end-1440-default.png)|[前](screens/before-month_end-1440-proof.png) / [后](screens/after-month_end-1440-proof.png)|
|plan_no_start|[前](screens/before-plan_no_start-390-default.png) / [后](screens/after-plan_no_start-390-default.png)|[前](screens/before-plan_no_start-390-proof.png) / [后](screens/after-plan_no_start-390-proof.png)|[前](screens/before-plan_no_start-1440-default.png) / [后](screens/after-plan_no_start-1440-default.png)|[前](screens/before-plan_no_start-1440-proof.png) / [后](screens/after-plan_no_start-1440-proof.png)|

[硬拉逐场实绩](screens/after-split-390-visits.png) · [11/26 原组](screens/after-split-390-visit-proof.png) · [快捷完成实休](screens/after-split_quick-390-visits.png) · [已确认条件但未记开始](screens/after-split_confirmed-390-default.png) · [三组换重](screens/after-load3-390-default.png) · [长动作名窄屏](screens/after-long-320-default.png) · [长动作名展开](screens/after-long-320-visits.png)

共 18 个旧版和 27 个新版视口。均能打开、关闭依据并返回焦点，页面与主报告容器未测得横向溢出。新版 27 次逐场打开均保留展开状态，焦点回到原按钮，滚动位置差在 1 px 内。原组 ID 及修订与当前签发标记相同。首次与再次下载共 90 份，逐字节等于对应原件。窄屏放大时需要更多纵向滚动，无法在单屏看尽。

主要路径从复盘的历史月报进入。四分化先切换至其他部位，再选“按动作看”，展开罗马尼亚硬拉，点最后一场并展开原组。身体对照从“身体记录”进入，再查来源时间与修订。旧版缺少独立动作目录时按当时可用的分区、日期与标题查证。脚本对浏览器载荷降级和 JS 异常均会报错。

## 本机交互耗时

单位为秒，每个情景、版本、宽度分别实际操作 1 次。首表按每种宽度汇总六例的中位数，逐次数字在下表及 JSON。首次计从导航到当前签发标记可见且 Streamlit 空闲。重开为同上下文重访相同 URL。图表从展开轨迹（如有）到选择日期或记录。原组计从触发到弹窗可见。下载计点击到文件保存。前后环境与缓存顺序相同，系统并发负载有波动。小样本不能判断稳定加速或长期性能。

|宽度|版本|首次|重开|图表|原组|下载|再下载|
|---:|---|---:|---:|---:|---:|---:|---:|
|390|before|2.375|0.811|0.138|0.103|0.067|0.115|
|390|after|1.926|0.807|0.184|0.114|0.071|0.222|
|1440|before|1.449|0.757|0.120|0.057|0.066|0.117|
|1440|after|1.428|0.834|0.126|0.054|0.066|0.111|
|320|before|1.449|0.778|0.177|0.103|0.059|0.101|
|320|after|1.438|0.788|0.190|0.093|0.071|0.183|

|情景与宽度|首次 前→后|重开 前→后|图表 前→后|原组 前→后|下载 前→后|再下载 前→后|新逐场展开|
|---|---:|---:|---:|---:|---:|---:|---:|
|load4 390|2.367→1.965|0.765→0.935|0.143→0.174|0.108→0.110|0.070→0.058|0.082→0.155|0.084|
|load4 1440|1.446→1.077|0.715→0.770|0.127→0.140|0.059→0.056|0.058→0.064|0.152→0.098|0.047|
|load4 320|1.425→1.440|0.807→0.750|0.194→0.204|0.104→0.099|0.071→0.078|0.111→0.167|0.099|
|split 390|2.388→2.071|0.703→1.052|0.201→0.196|0.105→0.118|0.063→0.091|0.148→0.844|0.155|
|split 1440|1.057→2.457|0.726→1.042|0.116→0.120|0.054→0.053|0.069→0.081|0.126→0.888|0.048|
|split 320|1.448→2.548|0.744→1.023|0.180→0.172|0.094→0.094|0.058→0.087|0.147→1.043|0.152|
|split_quick 390|5.182→4.259|0.997→0.846|0.128→0.208|0.102→0.178|0.084→0.083|1.430→1.011|0.096|
|split_quick 1440|2.889→3.088|0.967→1.048|0.081→0.168|0.071→0.125|0.095→0.087|0.907→0.711|0.052|
|split_quick 320|3.026→3.391|2.314→0.943|0.119→0.209|0.119→0.184|0.095→0.071|0.063→0.909|0.095|
|different_actions 390|2.315→1.790|0.806→0.769|0.145→0.181|0.107→0.117|0.069→0.060|0.177→0.203|0.100|
|different_actions 1440|1.497→1.423|0.819→0.874|0.134→0.115|0.056→0.045|0.063→0.068|0.107→0.121|0.050|
|different_actions 320|1.477→1.124|0.771→0.799|0.177→0.198|0.103→0.093|0.058→0.062|0.170→0.199|0.087|
|month_end 390|2.371→1.888|0.817→0.749|0.133→0.184|0.099→0.097|0.057→0.074|0.079→0.168|0.081|
|month_end 1440|1.452→1.433|0.760→0.794|0.125→0.119|0.051→0.057|0.068→0.063|0.093→0.055|0.033|
|month_end 320|1.449→1.437|0.786→0.776|0.168→0.182|0.106→0.079|0.060→0.070|0.091→0.083|0.098|
|plan_no_start 390|2.380→1.839|0.887→0.627|0.132→0.184|0.096→0.109|0.064→0.068|0.079→0.241|0.085|
|plan_no_start 1440|1.096→1.005|0.754→0.752|0.108→0.132|0.067→0.046|0.057→0.046|0.087→0.102|0.051|
|plan_no_start 320|1.408→1.424|0.738→0.757|0.178→0.164|0.086→0.089|0.055→0.060|0.091→0.098|0.104|
