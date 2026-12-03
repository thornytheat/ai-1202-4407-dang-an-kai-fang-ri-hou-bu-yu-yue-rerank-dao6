# 档案开放日候补预约重排的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“开放档案日”，查找当前有效叫法“库房参观”并保留位置。 | lexicon | `src/archivevisit/visit_preferences/contracts.py` `src/archivevisit/visit_preferences/phrases.py` `src/archivevisit/visit_preferences/service.py` | `tests/test_visit_preferences.py` |
| M2 目录增量与签发 | 活动签到台隔离坏行，签发或恢复档案开放日候补预约相关名册。 | stage、publish、restore | `src/archivevisit/reservation_rounds/contracts.py` `src/archivevisit/reservation_rounds/changes.py` `src/archivevisit/reservation_rounds/service.py` | `tests/test_reservation_rounds.py` |
| M3 准入和限制 | 候补不进入修复动线或已锁定参观名单。窗口与限制版本按请求时刻读取。 | restrictions | `src/archivevisit/visitor_windows/contracts.py` `src/archivevisit/visitor_windows/eligibility.py` `src/archivevisit/visitor_windows/service.py` | `tests/test_visitor_windows.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | visit | `src/archivevisit/session_finder/contracts.py` `src/archivevisit/session_finder/matching.py` `src/archivevisit/session_finder/service.py` | `tests/test_session_finder.py` |
| M5 特征兼容 | 按采样和到达双时点读取候补小时，并提供明确的目录兜底。 | observations | `src/archivevisit/wait_estimates/contracts.py` `src/archivevisit/wait_estimates/history.py` `src/archivevisit/wait_estimates/service.py` | `tests/test_wait_estimates.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排兼顾馆区分布和报名截止的候补名单。 | visit | `src/archivevisit/branch_balancing/contracts.py` `src/archivevisit/branch_balancing/selection.py` `src/archivevisit/branch_balancing/service.py` | `tests/test_branch_balancing.py` |
| M7 签发和回读 | 生成兼顾馆区分布和报名截止的候补名单的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/archivevisit/waitlist_packet/contracts.py` `src/archivevisit/waitlist_packet/audit.py` `src/archivevisit/waitlist_packet/service.py` | `tests/test_waitlist_packet.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/archivevisit/visit_preferences/service.py` | `tests/test_visit_preferences.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/archivevisit/visitor_windows/eligibility.py` | `tests/test_visitor_windows.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/archivevisit/reservation_rounds/service.py` | `tests/test_reservation_rounds.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/archivevisit/session_finder/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/archivevisit/wait_estimates/history.py` | `tests/test_wait_estimates.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/archivevisit/session_finder/service.py` | `tests/test_session_finder.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/archivevisit/visit_preferences/phrases.py` | `tests/test_visit_preferences.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/archivevisit/session_finder/matching.py` | `tests/test_session_finder.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/archivevisit/session_finder/service.py` | `tests/test_session_finder.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/archivevisit/waitlist_packet/audit.py` | `tests/test_waitlist_packet.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-56 | 已确认看过的场次仍排在前面 | 确认记录没有进入排序 | 生效确认作为排序键把场次往后排 | `src/archivevisit/branch_balancing/selection.py` | `tests/test_confirmation_reorder.py::TestDemotion::test_confirmed_sessions_rank_behind_unconfirmed` |
| TRAP-57 | 同一笔确认同时收到两份相反更正 | 两份更正都生效互相覆盖 | 更正按确认目标唯一落库，后到者拒绝 | `src/archivevisit/waitlist_packet/service.py` | `tests/test_confirmation_reorder.py::TestConfirmationReorder::test_concurrent_opposite_corrections_only_one_takes_effect` |
| TRAP-58 | 更正晚于候补位次入账 | 回读或按原时刻重查的位次被改写 | 记录只追加且按发生时刻截断，回执不可变 | `src/archivevisit/waitlist_packet/audit.py` | `tests/test_confirmation_reorder.py::TestConfirmationReorder::test_late_correction_never_rewrites_positions_seen_before_posting` |
| TRAP-59 | 场次撤下后照原样重刊 | 重新开办的场次继承旧确认 | 按名册世代判断场次连续在架，仅改说明保留确认 | `src/archivevisit/reservation_rounds/service.py` | `tests/test_confirmation_reorder.py::TestConfirmationReorder::test_reopened_session_does_not_inherit_confirmation` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
