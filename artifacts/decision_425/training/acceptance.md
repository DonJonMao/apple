# 训练工作台与动作进展独立验收

对照为 [4.24 cda61244](base/cases.json)、[4.25 候选 f5fbbbb8](candidate/cases.json) 和[修正工作树](after/cases.json)。三版各 23 个独立合成服务库，各 6 条 390×844 浏览器路径，修正版另走 320×844 和 1440×900 的热身、换侧路径。共 69 次服务场景、22 次 Chromium 操作、128 张截图。浏览器自动化用真实控件和正式服务，均由独立连接复核。历史和计划在临时库内由夹具构造，许可为合成测试授权。无真人有效性、医学结论、真实模型、Safari 或实体设备验证。

[新增测试在候选版上 13 失败、4 通过](candidate/checks.json)。[修正后训练相关 pytest 共 137/137，包含这 17 项，组选择器 Node 专项 18/18](checks.json)。全量数字另由总报告列出，不能累加。[三版服务结果与浏览器清单](audit.json)中 previous 是旧确认，fresh 是重签后再次尝试写入的状态。已采纳的目标不能重复写。例如 active-ordinary 的首次确认成功，第二次拒绝且只产生一次修订。

## 02　保留完成成绩与未核对限制

- [从组详情选择热身、停止原因及不适，点击中止](after/live/saved.png)，结束后重新开始同一计划。4.24 [仍有候选](base/live/review.png)，候选版 [保留原组但不显示原因和来源](candidate/live/originals.png)。修正后[首页](after/live/again.png)和[原组](after/live/originals.png)分别显示 24 kg × 0 热身中止、疼痛或不适、手动记录、修订 5，以及 60 kg × 12 的最近工作组、修订 1。[第二连接读回](after/live/proof.json)显示新场仍为 60 kg × 8–12，实绩为空。独立历史库[照常手动填写 42 kg × 6](after/warm/proof.json)。
- 候选版只检查停止原因、质量、不适和部分时间字段。同场中止若仍保留“达到目标余力”，有时间或缺时间都能用旧确认写成 65 kg。另一连接对旧工作组或热身提出疼痛订正冲突时，旧确认也能写成 65 kg，因为冲突没有更新训练事实失效号。修正后把实际中止状态、受限记录修订和历史组冲突变更纳入核对，旧确认均被拒，原 60 kg 计划及空实绩不变。依据为 active-stopped、active-untimed、conflict-work、conflict-warm，解决冲突后须重新核对。
- 受限热身之后仅在后场做 40 kg 或只完成第 2 个工作组，候选版就解除了第 1 组 60 kg 的限制。轻负荷方案经二次核对还能写成 45 kg。修正后只以时间明确、不同场、条件相符、覆盖待核对计划组位及已指定重量单位、质量和不适许可的后续工作组重新评估。并列、同场继续做、缺时间、疲劳中止和原因未知分别测试。对照为正常热身、未授权、迟到订正、删除，以及后场合格工作组后可重新采纳。

## 06　动作进展

[手选 21、25 日](after/single/manual.png)后，[返回最近完成记录](after/single/back.png)同步恢复 26、28 日，比较 10→11 次，30 日 0 次中止仍单列。[展开原组](after/single/originals.png)后可[打开实际场次](after/single/opened.png)。[页面值、实例与原组 UUID、导航前后账本摘要](after/single/proof.json)一致。只有浏览，无训练写入。组位按工作组核对，热身占用的原始序号仍在详情。

[基线缺快捷入口](base/single/manual.png)。候选版[末次并列时入口消失，手选 28 日后沿用旧的 21 日](candidate/end/proof.json)，修正后[回到未选状态](after/end/back.png)，[点选 14 次后配对 26 日](after/end/chosen.png)。若并列发生在[比较端](after/earlier/back.png)，该端等待选择。四个日期、两端选择和打开原场次以各目录 proof.json 为准。

## 09　换侧再采纳

两页同时打开一场单臂哑铃划船。第一页将左侧改为右侧，第二页[点击旧确认被拒](after/side/stale-receipt.png)。重新核对后[按钮旁](after/side/right-button.png)及[聚焦回执](after/side/accepted.png)均有动作、侧别、器械、工作组位。基线[没有侧别和器械且未聚焦](base/side/proof.json)，[候选版全工作组计划省略了组类型](candidate/side/accepted.png)。最终只把当前组计划从 20 kg × 8–12 改为 22.5 kg × 8。已填未提交的 18 kg、6 次、RIR 3 仍在本机，数据库中实际字段仍为空。见 [390](after/side/proof.json)、[320](after/side-320/proof.json) 和 [1440](after/side-1440/proof.json) 的目标、焦点、坐标及前后值。未知侧别另由服务回归验证。

## 历史兼容与复跑

[4.24](base/compat.json) 和[候选版](candidate/compat.json)各建 3 份独立库，SQLite backup 后用修正版打开副本。原练前摘要和训练行保持一致。旧开练页签发需要重核，正常计划重新获得候选，疼痛热身保持暂停。已结束训练仍锁定原练前。独立回放仅使用本地合成记录及其可见事件。

从装好依赖的最终产品根目录启用虚拟环境并指定 CHROME。BASE、CAN、FINAL 是三份源码绝对目录，OUTPUT 须为新目录。若副本未包含 4.24 助手，请将 OLD 设为原仓库的 artifacts/decision_424。保留可访问的中文字体。

```bash
bash artifacts/decision_425/training/scripts/replay.sh "$BASE" "$CAN" "$FINAL" "$OUTPUT"
python artifacts/decision_425/training/scripts/audit.py "$OUTPUT"
```

开发中首次 UI 采样缺中文字体，补齐后重拍。复开已有计划时，原控件可能已经展开，脚本已改为检查可见性。初版测试夹具曾向已结束场次追加一组，也曾用条件不全的记录期待出现趋势，修正合成前提后重新对照。原仓库测试断言未改。
