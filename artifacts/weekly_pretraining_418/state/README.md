# D2 状态、准入和采纳

本目录使用既有合成授权夹具和隔离 SQLite。数字仅用于软件验证。没有调用真实模型或消费真实额度，没有据此验证医学判断、训练效果或实际用户是否拿到过候选数字。

## 对照结果

- 同一组 34 个测试覆盖 33 项新测试及原有正向采纳。4.17 有 24 项失败、10 项通过。4.18 有 34 项通过。前者包括 4.17 缺少独立录入参数、状态字段、主动采纳服务等合同差异，不能把失败项数理解成独立故障数。完整失败见 `before.txt`，修后见 `after.txt`。
- 两份 `replay-*.json` 使用实际签发、阅读和采纳命令。每版 10 组问卷、7 种候选操作，`.txt` 提供简表。案例独立建库，时间、原组 ID、签发号与历史回执分别保存。按问卷输入和变化项配对，禁止跨库比较 ID。
- 准入正例为未回答和明确表示无疲劳、无相关不适。原合成规则分别给出 3 个可选组方案。未回答仍要求当场核对，没有被判为正常。
- 总体疲劳 3 和酸痛 2 只改变部位。4.17 在左胸、胸大肌、位置不清三种输入下会给出 3 个合成授权候选。4.18 五种部位输入均显示明显疲劳，整场与动作建议均为 0 个候选。
- 4.17 已拒绝新增不适、撤权及锁定后的旧命令。4.18 继续拒绝这些命令，同时拒绝浏览器已切换场次、旧命令替换组索引、换成同动作另一实例。正常采纳只写计划，44 kg、3 次的实绩草稿仍在。原签发不变。
- `regression.txt` 是旧建议、问卷、锁定、阅读等相关测试的局部回归。最终全量结果见交付包总回执，计数不叠加。

## 重放

在 4.18 工作区根目录启用开发依赖，将 `B` 指向 4.17 源码副本。脚本均只写临时合成库。

```bash
B="$PWD/.local/repair418/base417"
PYTHONPATH="$B/src:$B:$B/tools" python tools/pretraining_state_replay.py --output /tmp/hz-state-417.json
PYTHONPATH="$PWD/src:$PWD:$PWD/tools" python tools/pretraining_state_replay.py --output /tmp/hz-state-418.json
PYTHONPATH="$B/src:$B:$B/tools" python -m pytest --import-mode=importlib -o "pythonpath=$B/src $B" -q --tb=short tests/integration/test_pretraining_state_418.py tests/integration/test_v171_phase3_workbench_review.py::test_candidate_confirmation_revalidates_review_and_writes_only_the_plan
python -m pytest -q --tb=short tests/integration/test_pretraining_state_418.py tests/integration/test_v171_phase3_workbench_review.py::test_candidate_confirmation_revalidates_review_and_writes_only_the_plan
```

第三条命令在旧基线预期退出非零。若单独运行旧代码，需将测试文件从交付包恢复到相同路径。

## 数据与回滚

问卷量表和原始数值不变。新提交在一笔事务中按指标保存已有表记录，各自保留时间与修订。训练状态按 `training-state-scope-1` 签发，动作评估为 `session-review-action-1.2.0`，逐组候选为 `daily-set-options-1.2.0`，动作建议为 `current-training-2.2.0`。部位只匹配目录区域、已登记目标的标准名及精确侧别，动作明确目标或通过许可的映射用于确认肌肉关系。旧问卷将酸痛与疼痛合并在同一行时，不自动视为同一部位。未澄清的不适保留原文、提示核对并禁止采纳。新采纳事件另外绑定签发号、原组与来源修订。

回滚无须修改私有库结构。历史数据和采纳事件保留。旧版本不能执行新增的部位和组位校验，回退期间请使用自主记录，并在新版本重新核对候选。
