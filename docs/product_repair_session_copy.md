# 特殊组整场复制定向修复（2026-11-30）

范围为用户修复合同第四项。基线提交为 `3d57a70cfe3cbed23902a2d0046810c0a680c0c9`，对应既有受验源码 `e884f1fc352cbda185859e44d4cff90c240c8e14`。专项浏览器当时从未发布工作区执行，准确 SHA-256 在各回执的 `source_before` / `source_after` 中，单次运行前后相同。最终受验源码为本地 `095e23ef54f9457190ec5ca9310b556171b7ba88`；复制服务、桥接、组件及普通复制驱动的所有实际观察文件均与该提交精确匹配，见[最终源码等价](../artifacts/product_repair_20261130/session-copy/final-source-equivalence.json)。最终全量 2,737 项另从该提交固定快照重跑。只使用隔离合成数据库，没有改写原训练或历史冻结报告，没有重启 8501 服务。

[直接打开特殊组复制演示](../artifacts/product_repair_20261130/session-copy/demo.html)。

## 复现与修正

合成原场有两动作四组：上斜史密斯卧推第一组与绳索夹胸构成跨动作超级组，卧推第二、三组形成逐级递减链。原实际 RIR 分别为 0、2、≥4、未填。夹具通过正常 `TrainingService` 事件建场与存组，浏览器从日历正常打开原场再复制；本专项不把建夹具描述为四类 RIR 的浏览器手工录入验收。

对冻结基线目录实际启动隔离应用后，四组副本的 `relation_kind`、`relation_group_id`、`parent_set_uuid` 全部为空，证据为 [修前回执](../artifacts/product_repair_20261130/session-copy/before-browser-final/browser.json)、[修前视频](../artifacts/product_repair_20261130/session-copy/before-browser-final/special-session-copy.webm) 及 [修前字段](../artifacts/product_repair_20261130/session-copy/before-browser-final/copied-draft.json)。更早专项测试也明确失败于副本缺关系，见 `before-tests.txt`。

`TrainingService.copy_session` 先为所有当前可见组分配新身份，再复制动作和组，因此跨动作父组即使在后续动作中也能正确映射。每次独立复制命令生成全新的关系身份，同命令重试沿用原事务和事件账本。当前组关系优先于原计划关系；只有计划安排的草稿同样可复制，计划中嵌套的关系与前序组引用也换成副本身份。结构字段表示安排，历史实际 RIR、RPE、质量、实际时间和完成状态不带入；计划目标 RIR 保持目标身份。

源父组已被删除或所在动作已替换时，只复制当前可见组；保留其关系类型和关系组，清除无法映射的前序组引用，不把它猜成替换动作中的组。`copy_source.relation_adjustments` 保存被省略的原引用及原因，副本页面说明省略数。语义版本为 `whole-session-draft-arrangements-2`，没有新增 schema。

逐组页面新增可读的“本次安排：超级组 / 递减组”与前序动作和组位；历史继续显示组间记录。跨日进行中场次的选择文案为“继续这场训练”，并显示原实际日期。

## 正常页面验收

[修后回执](../artifacts/product_repair_20261130/session-copy/after-browser-final/browser.json) 和 [视频](../artifacts/product_repair_20261130/session-copy/after-browser-final/special-session-copy.webm) 覆盖真实双击、丢回执、同业务请求重试。只生成一场副本，四组均为草稿、零完成、实际 RIR 与限定词均为空；两条超级组、两条递减组关系保留，父组指向副本的新组。刷新后逐字段读回相同。

随后页面把副本第二组从 9 改为 10、RIR 2 并完成，删除副本夹胸组，结束副本；副本只有一个完成组，原场逐字段未改变。最后创建昨日开始的未结束场次，正常复制冲突入口显示真实日期与中性继续文案。副本本身通过 320、375、390、430、768、1440 六种窗口宽度检查；没有横向溢出、内部滚动困住或小于 16px 的输入字号。桌面全组图、手机递减链及跨动作超级组截图已由 AI 直接查看，不作为独立人工或实体设备验收。

[普通整场复制防回归回执](../artifacts/product_repair_20261130/session-copy/ordinary-browser-r1/browser.json) 覆盖原三动作逐组顺序、原场准确选择、双击和丢回执重试、编辑与刷新、继续已有场次、另开副本、零完成结束及六宽度布局。

## 回归与边界

专项测试覆盖反向动作排序造成的前向父组引用、删除父组、替换父动作、半途写入失败回滚与同请求重试、两次独立副本身份隔离、只有计划关系的草稿与嵌套计划引用映射。普通复制和训练桥接沿用已有防回归；精确命令、数量、耗时和 JS / Ruff 结果见 [验证摘要](../artifacts/product_repair_20261130/session-copy/validation.json)。

工件中早期 `before-browser-r2` 是浏览器驱动重复点击首页造成的中止，已修正驱动；`before-browser-r3` 是完整的早期产品复现。最终采用 `before-browser-final` 与 `after-browser-final`，两者使用同一最终夹具定义和明确的历史组结束时间。`after-browser-r1` 的六宽度检查发生在跨日空训练，最终版已移到实际特殊组副本上，不以早期布局回执代替最终验收。

本轮是合成软件反例与真实桌面 Chromium 验证；没有宣称实体手机 Safari、人体效度或部署验收。
