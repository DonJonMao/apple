# 02 补充复核　换回训练条件后能否重新判断

曾在部分行程热身因痛中止，后来另场已按部分行程完成合格的 60 kg × 12，再另场按全程完成 60 kg × 12。原逻辑只查当前全程的合格记录，导致部分行程的旧限制始终保留。更换已确认的器械设置、工作组受限也可复现。

修正后按原条件和训练协议分别核对，沿用对组位、负荷、时间、质量和不适的要求。原限制的解除依据指向部分行程的工作组，当前候选的成绩依据指向全程的工作组。后者可经确认写入 65 kg × 8，实际值保持空白。只有全程记录、轻负荷、复核时刻并列或侧别不明，均不解除旧限制。另一连接撤回原条件下的复核证据后，旧确认拒写，保留 60 kg × 8–12。

[逐项测试结果](results.json)由 pytest JUnit 限定字段导出。f5fbbbb8 和第一轮修正各 4/8 通过，补修后 8/8 通过。撤回证据用例修前在签发阶段就无法取得预期候选，未到执行撤回步骤。另跑原有 4 份回归文件共 80/80 通过。这些结果仅涉及临时合成库、受控测试许可及正式服务，未新增浏览器或人体效果验证。

从产品根目录运行。单独复验候选时，把新增测试文件复制到仓库外临时目录，用候选源码目录、依赖和相同 PYTHONPATH 指向候选代码，传入临时测试文件的绝对路径。

~~~bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
python -m pytest -q tests/integration/test_history_reassessment_425.py
python -m pytest -q tests/integration/test_nonwork_limits_425.py tests/integration/test_training_recheck_425.py tests/integration/test_training_guard_424.py tests/integration/test_option_scope_422.py
~~~
