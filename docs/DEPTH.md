# 道路管沟迁改工单检索的模块与故障回归

- 领域：AI/ML - 搜索与推荐
- 管线改造工区监督员根据带新旧井号映射的停工管沟移交记录生成传播冻结与承包级别的可领迁改单。

## 功能模块

| 模块 | 操作 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 permit_generations | 增量登记、发布、回滚并记录当前激活代际 | `POST /releases` | `src/gridmark/permit_generations/contracts.py` `src/gridmark/permit_generations/generations.py` `src/gridmark/permit_generations/service.py` | `tests/test_permit_generations.py` |
| M2 manhole_postings | 按变更键更新倒排项，打分使用可见集合内 BM25 统计量 | `POST /find-duct` | `src/gridmark/manhole_postings/contracts.py` `src/gridmark/manhole_postings/postings.py` `src/gridmark/manhole_postings/service.py` | `tests/test_manhole_postings.py` |
| M3 crew_load | 每个来源仅取最新有效观测，由中位数和 MAD 统计预计负载 | `POST /find-duct` | `src/gridmark/crew_load/contracts.py` `src/gridmark/crew_load/load_estimator.py` `src/gridmark/crew_load/service.py` | `tests/test_crew_load.py` |
| M4 work_clearance | 匹配现场或公开发放许可的版本与角色，并计算最迟可领时间 | `POST /find-duct` | `src/gridmark/work_clearance/contracts.py` `src/gridmark/work_clearance/clearance.py` `src/gridmark/work_clearance/service.py` | `tests/test_work_clearance.py` |
| M5 shift_queue | 按组权重使用最大余数法分配位置，可在类别稀缺时回收容量 | `POST /find-duct` | `src/gridmark/shift_queue/contracts.py` `src/gridmark/shift_queue/quota.py` `src/gridmark/shift_queue/service.py` | `tests/test_shift_queue.py` |
| M6 handoff_register | 记录决定与后续结果，按窗口查阅去重后的观测 | `GET /activity` | `src/gridmark/handoff_register/contracts.py` `src/gridmark/handoff_register/events.py` `src/gridmark/handoff_register/service.py` | `tests/test_handoff_register.py` |
| M7 permit_detours | 核对有效验签，搜索避开封路的最短到场路径；达权威门槛的临封向同区传播，高权威解封恢复通行 | `POST /find-duct` | `src/gridmark/permit_detours/contracts.py` `src/gridmark/permit_detours/permit_detours_rules.py` `src/gridmark/permit_detours/service.py` | `tests/test_permit_detours.py` `tests/test_closure_propagation.py` |

## 边界回归

| 编号 | 故障 | 处理位置 | 测试 |
| --- | --- | --- | --- |
| TRAP-23 | 闭区间会重复纳入已经到期的记录 | `src/gridmark/work_clearance/service.py` | `tests/test_work_clearance.py::TestVisibility::test_explicit_end_is_exclusive` |
| TRAP-26 | 陈旧激活代际覆盖新变动 | `src/gridmark/permit_generations/service.py` | `tests/test_permit_generations.py::TestCatalog::test_adjacent_versions_compare_epoch` |
| TRAP-41 | 进程重启不能丢失已发布代际 | `src/gridmark/permit_generations/service.py` | `tests/test_permit_generations.py::TestCatalog::test_commit_and_restart` |
| TRAP-42 | 未来报告与同一来源的旧报告不能拉低当班时长 | `src/gridmark/crew_load/service.py` | `tests/test_crew_load.py::TestSignal::test_load_uses_point_in_time_reports` |
| TRAP-43 | 空查询无候选也有确定结果 | `src/gridmark/manhole_postings/service.py` | `tests/test_manhole_postings.py::TestRetrieval::test_empty_request_distinct_from_dirty_row` |
| TRAP-53 | 加入其他候选不改变已存在候选的信号 | `src/gridmark/crew_load/service.py` | `tests/test_crew_load.py::TestSignal::test_candidate_invariance_in_mixed_batch` `tests/test_manhole_postings.py::TestRetrieval::test_delta_matches_full_snapshot` |
| TRAP-54 | 修改字典后下游不复用上一份索引 | `src/gridmark/manhole_postings/service.py` | `tests/test_manhole_postings.py::TestRetrieval::test_upstream_dictionary_replacement` |
| TRAP-61 | 低权威临封外溢把整片区误判无路，或高权威封路只拦本队致跨队撞封 | `src/gridmark/permit_detours/permit_detours_rules.py` | `tests/test_closure_propagation.py::TestPropagation::test_low_authority_peer_closure_does_not_propagate` `tests/test_closure_propagation.py::TestPropagation::test_authoritative_peer_closure_blocks_detour` |
| TRAP-62 | 高权威解封未压过旧封路，通行无法恢复 | `src/gridmark/permit_detours/permit_detours_rules.py` | `tests/test_closure_propagation.py::TestPropagation::test_high_authority_reopening_restores_traffic` |
| TRAP-63 | 停办或不可见工单的封路向外部外泄 | `src/gridmark/flow.py` `src/gridmark/permit_detours/permit_detours_rules.py` | `tests/test_closure_propagation.py::TestPropagation::test_invisible_work_order_never_broadcasts` `tests/test_closure_propagation.py::TestPropagation::test_other_region_closure_does_not_leak` |

发布安装同一个版本的索引、信号、限制与排序策略。服务以一次读取获得内容和实时限制，每张回执记录使用的版本与激活代际。
