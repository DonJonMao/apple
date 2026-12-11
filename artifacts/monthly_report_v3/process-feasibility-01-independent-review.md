# Process feasibility01独立静态driver审核

**当前版本暂不建议放行：实验计时遗漏部分新增guard和收尾。** 审核仅静态读取五份driver／计划文件及相关产品源码；主审核 `/root/probe01_review`，另有 `/root/probe01_review/process_lifecycle_check` 独立检查IPC和进程清理。均为助手辅助审核，不是真人或专业审核。没有运行产品、child、测试、模型、网络或基准，也没有编辑driver或源码。

阻断项 P01：`run.py:264` 在 `with experiment.install` 内、`create_report` 返回后立即抓取 `returned_seconds`；但 install 的成功guard、finally cleanup／wait及hook恢复还没执行，落在该计时外。它与PLAN所称全部新增guard／收尾计时内不一致。应在这些操作完成后截止计时，或将其置入被计时wrapper；同时准确描述扩展后的实验结束边界，保留Repository构造前起点。当前run SHA为 `87f58d52…`，hooks SHA为 `f62ec19f…`。

另有两项放行前须处理或明确的边界。P02：parent authority直接读产品repo连接，未独立证明fresh committed snapshot；最终原 `BEGIN IMMEDIATE`／input guard仍在，尚未发现可接受错误发布，但PLAN的fresh读保证应由独立只读连接核对落实，开销计时内，不得通过回滚产品连接制造freshness。P03：Python异常路径确有terminate／kill／wait与hook恢复；外部SIGTERM／SIGKILL可能绕过finally，当前没有父死亡联动。若要求外部终止也无child遗留，应补机制及spawn/death竞态处理；否则只能声明Python控制路径的清理。

其余静态链路未发现确定性阻断：实际父组装参数、current所用scope及全部multi选项对照存在；提前questions是明确实验改序，原调用核对同repo／current／kwargs并复用同一list、同一live Workbench上下文。只运行一child，warm异常重算会拒绝而非再spawn，失败无serial回退。

child在产品import前安装网络／DNS／模型deny，SQLite只开放三个副本且mode=ro、query_only和写入／attach authorizer均保留。AnatomyReview构造无DDL、revision纯SELECT；父已初始化时TrainingService正常ready路径不写schema，child实际知识读取使用readonly分支。若意外进入CREATE或迁移，应拒绝而不能放宽guard。私有IPC有权限、nonce、字节上限、SHA、受限Unpickler及两侧builtin无环核对。

完整multi递归比较未忽略字段，Markdown按原字节核对，三份新请求／报告分母不替换；raw／全KB／审计前缀、源码／实际runtime三文件bundle／HEAD／账本guard保留。准备复制及hash的I/O可能预热OS缓存或与full09重叠，应按root记录披露；没有据此宣称实际运行等价或性能。

完整发现、原始文件SHA与待修要求见同名JSON。该回执不授权启动实验，不提供实测结论；即使修正后放行，也只能是runtime-hook可行性实验，不能当原产品、正式p95或15秒达标证据。
