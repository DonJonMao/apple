# 睡眠 reference 复制实现 01

synthetic_only。窄实现仅改 sleep_strength.py，新增一个针对性测试文件；copying.py 公共接口、算法版本、科学/AI及storage均未改。每个reference第二次使用才编译私有exact容器图计划，C层shallow copy全部容器后修补所有容器边；别名、cycle、原子identity及dict顺序保留，跨行mutable图独立。认证纯type identity检查，自定义metaclass也不会被提前调用；任何扩展或深/大图完整回退原isolated_copy。

最终15条目标测试通过（1.02s）；生产代码同版的目标及必要邻接51条通过（11.25s，之后仅追加1条测试与一个隔离断言）。Ruff及owned diff-check通过。没有新worker/profile/model/browser/性能/微基准。

旧profile03 reference复制边2.224574983 prof秒是忽略新计划成本的理论收益上限，不是墙钟实测或15秒达标证明。跨不同scope的raw/episodes/reference复用未加入。

冻结SHA256：

- `src/healthzip/analytics/sleep_strength.py`: `c86fe4b7128a552d6c95c349d6fbaf4b6280ef5659137e781358b25e5f97eee3`
- `tests/science/test_sleep_strength_reference_copy_plan.py`: `70267fc4c8c3346c341ec899d4c8808f710f86137314a1b8b77ebd489972fb5b`
