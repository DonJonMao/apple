# 已通过 pytest 临时树清理回执 01

Root独立审阅精确清单并明确授权后，只删除144个已通过测试的可再生合成fixture根；未删除月报验收原件、原私人数据或公共证据。

起止：2026-12-11T11:18:42.844022+00:00 — 2026-12-11T11:18:51.909380+00:00。完成：true。
实际df可用空间增加 19,161,628,672 字节（17.846 GiB）；完成时余量 39.378 GiB。该值是实际观测，不把逻辑文件大小当回收量。

使用平台具备symlink攻击防护的shutil.rmtree，并通过O_NOFOLLOW父目录fd逐根删除；每根重验路径regex、归属、根inode/UID及批次summary SHA。后代软链接仅移除条目，未跟随。删除前还复核全部树的数量/分配大小几何。

保留整份01/02/05、486份树外验收summary/nodes/assigned/source/log/JUnit、全部pytest-cache、公共导出和所有产品DB/KB/reference08/profile/performance/model/facts原件。fixture树内部同名文件属于被测合成输入/输出，不是外层验收凭据。

## 删除后复核

- protected_harness486_sha_unchanged: true
- passed_summary_source_status_unchanged: true
- failed_batch_summaries_unchanged: true
- all_source_tests_tools_config_files_unchanged: true
- ledger_unchanged: true
- public_manifest_unchanged: true
- plan_json_and_md_originals_unchanged: true
- all_144_approved_roots_removed: true
- all_worker_pytest_cache_roots_preserved: true

源码完整快照前后：`81b4c6736b3b6c6c1a30f094e1adb1280a893906f27df802bcd46c3c045ad2e7`；模型账本和公共manifest SHA均独立复核。计划JSON／Markdown原件保持原SHA。

## 逐根结果

| 精确相对路径 | 已删除 | 开始 | 完成 |
| --- | --- | --- | --- |
| `.local/monthly-report-v3/pytest-full-03/worker-00/pytest-base` | true | 2026-12-11T11:18:42.844437+00:00 | 2026-12-11T11:18:42.899719+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-00/tmp` | true | 2026-12-11T11:18:42.900256+00:00 | 2026-12-11T11:18:42.902834+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-01/pytest-base` | true | 2026-12-11T11:18:42.903157+00:00 | 2026-12-11T11:18:42.979074+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-01/tmp` | true | 2026-12-11T11:18:42.979499+00:00 | 2026-12-11T11:18:42.981697+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-02/pytest-base` | true | 2026-12-11T11:18:42.982055+00:00 | 2026-12-11T11:18:43.046920+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-02/tmp` | true | 2026-12-11T11:18:43.047388+00:00 | 2026-12-11T11:18:43.049582+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-03/pytest-base` | true | 2026-12-11T11:18:43.049980+00:00 | 2026-12-11T11:18:43.145742+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-03/tmp` | true | 2026-12-11T11:18:43.146338+00:00 | 2026-12-11T11:18:43.148604+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-04/pytest-base` | true | 2026-12-11T11:18:43.149024+00:00 | 2026-12-11T11:18:43.323539+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-04/tmp` | true | 2026-12-11T11:18:43.324159+00:00 | 2026-12-11T11:18:43.326421+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-05/pytest-base` | true | 2026-12-11T11:18:43.326886+00:00 | 2026-12-11T11:18:43.421512+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-05/tmp` | true | 2026-12-11T11:18:43.422415+00:00 | 2026-12-11T11:18:43.425000+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-06/pytest-base` | true | 2026-12-11T11:18:43.425562+00:00 | 2026-12-11T11:18:43.507668+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-06/tmp` | true | 2026-12-11T11:18:43.508300+00:00 | 2026-12-11T11:18:43.510995+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-07/pytest-base` | true | 2026-12-11T11:18:43.511592+00:00 | 2026-12-11T11:18:43.625577+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-07/tmp` | true | 2026-12-11T11:18:43.632185+00:00 | 2026-12-11T11:18:43.634716+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-08/pytest-base` | true | 2026-12-11T11:18:43.635368+00:00 | 2026-12-11T11:18:43.766455+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-08/tmp` | true | 2026-12-11T11:18:43.767373+00:00 | 2026-12-11T11:18:43.769828+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-09/pytest-base` | true | 2026-12-11T11:18:43.770525+00:00 | 2026-12-11T11:18:43.927879+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-09/tmp` | true | 2026-12-11T11:18:43.928928+00:00 | 2026-12-11T11:18:43.931491+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-10/pytest-base` | true | 2026-12-11T11:18:43.932221+00:00 | 2026-12-11T11:18:44.055371+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-10/tmp` | true | 2026-12-11T11:18:44.056503+00:00 | 2026-12-11T11:18:44.059162+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-11/pytest-base` | true | 2026-12-11T11:18:44.059899+00:00 | 2026-12-11T11:18:44.201435+00:00 |
| `.local/monthly-report-v3/pytest-full-03/worker-11/tmp` | true | 2026-12-11T11:18:44.202475+00:00 | 2026-12-11T11:18:44.204822+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-00/pytest-base` | true | 2026-12-11T11:18:44.205677+00:00 | 2026-12-11T11:18:44.273167+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-00/tmp` | true | 2026-12-11T11:18:44.274195+00:00 | 2026-12-11T11:18:44.276562+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-01/pytest-base` | true | 2026-12-11T11:18:44.277393+00:00 | 2026-12-11T11:18:44.366008+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-01/tmp` | true | 2026-12-11T11:18:44.367115+00:00 | 2026-12-11T11:18:44.369486+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-02/pytest-base` | true | 2026-12-11T11:18:44.370364+00:00 | 2026-12-11T11:18:44.460850+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-02/tmp` | true | 2026-12-11T11:18:44.462022+00:00 | 2026-12-11T11:18:44.464372+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-03/pytest-base` | true | 2026-12-11T11:18:44.465437+00:00 | 2026-12-11T11:18:44.571966+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-03/tmp` | true | 2026-12-11T11:18:44.572996+00:00 | 2026-12-11T11:18:44.575165+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-04/pytest-base` | true | 2026-12-11T11:18:44.576098+00:00 | 2026-12-11T11:18:44.757139+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-04/tmp` | true | 2026-12-11T11:18:44.758452+00:00 | 2026-12-11T11:18:44.760948+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-05/pytest-base` | true | 2026-12-11T11:18:44.761904+00:00 | 2026-12-11T11:18:44.863382+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-05/tmp` | true | 2026-12-11T11:18:44.864474+00:00 | 2026-12-11T11:18:44.866759+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-06/pytest-base` | true | 2026-12-11T11:18:44.867759+00:00 | 2026-12-11T11:18:44.962753+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-06/tmp` | true | 2026-12-11T11:18:44.964264+00:00 | 2026-12-11T11:18:44.967316+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-07/pytest-base` | true | 2026-12-11T11:18:44.968336+00:00 | 2026-12-11T11:18:45.101034+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-07/tmp` | true | 2026-12-11T11:18:45.102341+00:00 | 2026-12-11T11:18:45.104773+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-08/pytest-base` | true | 2026-12-11T11:18:45.105842+00:00 | 2026-12-11T11:18:45.242199+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-08/tmp` | true | 2026-12-11T11:18:45.243639+00:00 | 2026-12-11T11:18:45.246078+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-09/pytest-base` | true | 2026-12-11T11:18:45.247198+00:00 | 2026-12-11T11:18:45.390365+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-09/tmp` | true | 2026-12-11T11:18:45.391879+00:00 | 2026-12-11T11:18:45.394256+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-10/pytest-base` | true | 2026-12-11T11:18:45.395390+00:00 | 2026-12-11T11:18:45.545642+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-10/tmp` | true | 2026-12-11T11:18:45.548049+00:00 | 2026-12-11T11:18:45.550434+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-11/pytest-base` | true | 2026-12-11T11:18:45.551725+00:00 | 2026-12-11T11:18:45.667782+00:00 |
| `.local/monthly-report-v3/pytest-full-04/worker-11/tmp` | true | 2026-12-11T11:18:45.669198+00:00 | 2026-12-11T11:18:45.671440+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-00/pytest-base` | true | 2026-12-11T11:18:45.672668+00:00 | 2026-12-11T11:18:45.726613+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-00/tmp` | true | 2026-12-11T11:18:45.728071+00:00 | 2026-12-11T11:18:45.731020+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-01/pytest-base` | true | 2026-12-11T11:18:45.732296+00:00 | 2026-12-11T11:18:45.780632+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-01/tmp` | true | 2026-12-11T11:18:45.782116+00:00 | 2026-12-11T11:18:45.784785+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-02/pytest-base` | true | 2026-12-11T11:18:45.786077+00:00 | 2026-12-11T11:18:45.894657+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-02/tmp` | true | 2026-12-11T11:18:45.896207+00:00 | 2026-12-11T11:18:45.899220+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-03/pytest-base` | true | 2026-12-11T11:18:45.900546+00:00 | 2026-12-11T11:18:46.000130+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-03/tmp` | true | 2026-12-11T11:18:46.001961+00:00 | 2026-12-11T11:18:46.006431+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-04/pytest-base` | true | 2026-12-11T11:18:46.007861+00:00 | 2026-12-11T11:18:46.118211+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-04/tmp` | true | 2026-12-11T11:18:46.120986+00:00 | 2026-12-11T11:18:46.124559+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-05/pytest-base` | true | 2026-12-11T11:18:46.126050+00:00 | 2026-12-11T11:18:46.312412+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-05/tmp` | true | 2026-12-11T11:18:46.314320+00:00 | 2026-12-11T11:18:46.317855+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-06/pytest-base` | true | 2026-12-11T11:18:46.319371+00:00 | 2026-12-11T11:18:46.414001+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-06/tmp` | true | 2026-12-11T11:18:46.415893+00:00 | 2026-12-11T11:18:46.419760+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-07/pytest-base` | true | 2026-12-11T11:18:46.421286+00:00 | 2026-12-11T11:18:46.527048+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-07/tmp` | true | 2026-12-11T11:18:46.528901+00:00 | 2026-12-11T11:18:46.532038+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-08/pytest-base` | true | 2026-12-11T11:18:46.533598+00:00 | 2026-12-11T11:18:46.650900+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-08/tmp` | true | 2026-12-11T11:18:46.652873+00:00 | 2026-12-11T11:18:46.656670+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-09/pytest-base` | true | 2026-12-11T11:18:46.658254+00:00 | 2026-12-11T11:18:46.783699+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-09/tmp` | true | 2026-12-11T11:18:46.785772+00:00 | 2026-12-11T11:18:46.789730+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-10/pytest-base` | true | 2026-12-11T11:18:46.791396+00:00 | 2026-12-11T11:18:46.932092+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-10/tmp` | true | 2026-12-11T11:18:46.933983+00:00 | 2026-12-11T11:18:46.936821+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-11/pytest-base` | true | 2026-12-11T11:18:46.938444+00:00 | 2026-12-11T11:18:47.038467+00:00 |
| `.local/monthly-report-v3/pytest-full-06/worker-11/tmp` | true | 2026-12-11T11:18:47.040769+00:00 | 2026-12-11T11:18:47.043741+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-00/pytest-base` | true | 2026-12-11T11:18:47.045520+00:00 | 2026-12-11T11:18:47.104346+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-00/tmp` | true | 2026-12-11T11:18:47.106219+00:00 | 2026-12-11T11:18:47.108501+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-01/pytest-base` | true | 2026-12-11T11:18:47.110256+00:00 | 2026-12-11T11:18:47.200624+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-01/tmp` | true | 2026-12-11T11:18:47.202710+00:00 | 2026-12-11T11:18:47.205077+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-02/pytest-base` | true | 2026-12-11T11:18:47.206914+00:00 | 2026-12-11T11:18:47.280814+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-02/tmp` | true | 2026-12-11T11:18:47.283102+00:00 | 2026-12-11T11:18:47.285466+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-03/pytest-base` | true | 2026-12-11T11:18:47.287324+00:00 | 2026-12-11T11:18:47.397470+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-03/tmp` | true | 2026-12-11T11:18:47.399834+00:00 | 2026-12-11T11:18:47.402357+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-04/pytest-base` | true | 2026-12-11T11:18:47.404232+00:00 | 2026-12-11T11:18:47.538420+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-04/tmp` | true | 2026-12-11T11:18:47.540805+00:00 | 2026-12-11T11:18:47.543349+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-05/pytest-base` | true | 2026-12-11T11:18:47.545262+00:00 | 2026-12-11T11:18:47.664757+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-05/tmp` | true | 2026-12-11T11:18:47.667723+00:00 | 2026-12-11T11:18:47.670135+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-06/pytest-base` | true | 2026-12-11T11:18:47.672035+00:00 | 2026-12-11T11:18:47.766671+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-06/tmp` | true | 2026-12-11T11:18:47.768989+00:00 | 2026-12-11T11:18:47.771337+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-07/pytest-base` | true | 2026-12-11T11:18:47.773261+00:00 | 2026-12-11T11:18:47.936485+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-07/tmp` | true | 2026-12-11T11:18:47.938763+00:00 | 2026-12-11T11:18:47.941092+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-08/pytest-base` | true | 2026-12-11T11:18:47.943089+00:00 | 2026-12-11T11:18:48.084434+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-08/tmp` | true | 2026-12-11T11:18:48.086996+00:00 | 2026-12-11T11:18:48.089327+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-09/pytest-base` | true | 2026-12-11T11:18:48.091374+00:00 | 2026-12-11T11:18:48.220404+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-09/tmp` | true | 2026-12-11T11:18:48.222853+00:00 | 2026-12-11T11:18:48.225183+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-10/pytest-base` | true | 2026-12-11T11:18:48.227245+00:00 | 2026-12-11T11:18:48.370426+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-10/tmp` | true | 2026-12-11T11:18:48.372825+00:00 | 2026-12-11T11:18:48.375126+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-11/pytest-base` | true | 2026-12-11T11:18:48.377256+00:00 | 2026-12-11T11:18:48.534200+00:00 |
| `.local/monthly-report-v3/pytest-full-07/worker-11/tmp` | true | 2026-12-11T11:18:48.536622+00:00 | 2026-12-11T11:18:48.538960+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-00/pytest-base` | true | 2026-12-11T11:18:48.541159+00:00 | 2026-12-11T11:18:48.589828+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-00/tmp` | true | 2026-12-11T11:18:48.593730+00:00 | 2026-12-11T11:18:48.596249+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-01/pytest-base` | true | 2026-12-11T11:18:48.598595+00:00 | 2026-12-11T11:18:48.706158+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-01/tmp` | true | 2026-12-11T11:18:48.708679+00:00 | 2026-12-11T11:18:48.711002+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-02/pytest-base` | true | 2026-12-11T11:18:48.713191+00:00 | 2026-12-11T11:18:48.767768+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-02/tmp` | true | 2026-12-11T11:18:48.770284+00:00 | 2026-12-11T11:18:48.772586+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-03/pytest-base` | true | 2026-12-11T11:18:48.774826+00:00 | 2026-12-11T11:18:48.893142+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-03/tmp` | true | 2026-12-11T11:18:48.895964+00:00 | 2026-12-11T11:18:48.898432+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-04/pytest-base` | true | 2026-12-11T11:18:48.900748+00:00 | 2026-12-11T11:18:49.011662+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-04/tmp` | true | 2026-12-11T11:18:49.014255+00:00 | 2026-12-11T11:18:49.016611+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-05/pytest-base` | true | 2026-12-11T11:18:49.018967+00:00 | 2026-12-11T11:18:49.156208+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-05/tmp` | true | 2026-12-11T11:18:49.158859+00:00 | 2026-12-11T11:18:49.161142+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-06/pytest-base` | true | 2026-12-11T11:18:49.163489+00:00 | 2026-12-11T11:18:49.277237+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-06/tmp` | true | 2026-12-11T11:18:49.279901+00:00 | 2026-12-11T11:18:49.282167+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-07/pytest-base` | true | 2026-12-11T11:18:49.284530+00:00 | 2026-12-11T11:18:49.439385+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-07/tmp` | true | 2026-12-11T11:18:49.443134+00:00 | 2026-12-11T11:18:49.445688+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-08/pytest-base` | true | 2026-12-11T11:18:49.448377+00:00 | 2026-12-11T11:18:49.578489+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-08/tmp` | true | 2026-12-11T11:18:49.581209+00:00 | 2026-12-11T11:18:49.583499+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-09/pytest-base` | true | 2026-12-11T11:18:49.585935+00:00 | 2026-12-11T11:18:49.681793+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-09/tmp` | true | 2026-12-11T11:18:49.684818+00:00 | 2026-12-11T11:18:49.687305+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-10/pytest-base` | true | 2026-12-11T11:18:49.689851+00:00 | 2026-12-11T11:18:49.848070+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-10/tmp` | true | 2026-12-11T11:18:49.852099+00:00 | 2026-12-11T11:18:49.854576+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-11/pytest-base` | true | 2026-12-11T11:18:49.857199+00:00 | 2026-12-11T11:18:50.030232+00:00 |
| `.local/monthly-report-v3/pytest-full-08/worker-11/tmp` | true | 2026-12-11T11:18:50.033362+00:00 | 2026-12-11T11:18:50.035788+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-00/pytest-base` | true | 2026-12-11T11:18:50.038506+00:00 | 2026-12-11T11:18:50.097229+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-00/tmp` | true | 2026-12-11T11:18:50.100298+00:00 | 2026-12-11T11:18:50.102649+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-01/pytest-base` | true | 2026-12-11T11:18:50.105300+00:00 | 2026-12-11T11:18:50.186782+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-01/tmp` | true | 2026-12-11T11:18:50.189811+00:00 | 2026-12-11T11:18:50.192176+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-02/pytest-base` | true | 2026-12-11T11:18:50.194817+00:00 | 2026-12-11T11:18:50.297646+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-02/tmp` | true | 2026-12-11T11:18:50.301020+00:00 | 2026-12-11T11:18:50.303471+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-03/pytest-base` | true | 2026-12-11T11:18:50.306232+00:00 | 2026-12-11T11:18:50.419267+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-03/tmp` | true | 2026-12-11T11:18:50.422381+00:00 | 2026-12-11T11:18:50.424701+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-04/pytest-base` | true | 2026-12-11T11:18:50.427512+00:00 | 2026-12-11T11:18:50.536435+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-04/tmp` | true | 2026-12-11T11:18:50.539656+00:00 | 2026-12-11T11:18:50.541994+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-05/pytest-base` | true | 2026-12-11T11:18:50.544833+00:00 | 2026-12-11T11:18:50.726370+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-05/tmp` | true | 2026-12-11T11:18:50.729859+00:00 | 2026-12-11T11:18:50.732256+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-06/pytest-base` | true | 2026-12-11T11:18:50.735082+00:00 | 2026-12-11T11:18:50.853026+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-06/tmp` | true | 2026-12-11T11:18:50.856647+00:00 | 2026-12-11T11:18:50.859136+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-07/pytest-base` | true | 2026-12-11T11:18:50.862017+00:00 | 2026-12-11T11:18:51.018249+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-07/tmp` | true | 2026-12-11T11:18:51.021766+00:00 | 2026-12-11T11:18:51.024235+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-08/pytest-base` | true | 2026-12-11T11:18:51.027173+00:00 | 2026-12-11T11:18:51.128208+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-08/tmp` | true | 2026-12-11T11:18:51.131463+00:00 | 2026-12-11T11:18:51.133729+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-09/pytest-base` | true | 2026-12-11T11:18:51.136621+00:00 | 2026-12-11T11:18:51.260300+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-09/tmp` | true | 2026-12-11T11:18:51.263929+00:00 | 2026-12-11T11:18:51.266343+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-10/pytest-base` | true | 2026-12-11T11:18:51.269396+00:00 | 2026-12-11T11:18:51.448191+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-10/tmp` | true | 2026-12-11T11:18:51.451838+00:00 | 2026-12-11T11:18:51.454251+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-11/pytest-base` | true | 2026-12-11T11:18:51.457297+00:00 | 2026-12-11T11:18:51.652558+00:00 |
| `.local/monthly-report-v3/pytest-full-09/worker-11/tmp` | true | 2026-12-11T11:18:51.656224+00:00 | 2026-12-11T11:18:51.658673+00:00 |

未修改src/tests/tools，未运行产品、测试、模型或基准，未提交Git。
