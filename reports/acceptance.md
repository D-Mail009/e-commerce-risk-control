# PRD V1.6 功能验收记录

2026-12-22 在 Windows 本地完成。后端、隔离 MySQL 和 Chrome 共 142 项通过，前端 15 项通过，生产构建成功。功能测试命令见 [README](../README.md#功能回归)。按要求停止先前的压测准备并关闭临时实例，本轮回归排除性能测试和历史耗时检查。

第 11 章实际有 48 行，原文未列 AC-18、AC-19、AC-24、AC-44。表内依据对应 [后端测试](../backend/tests)、[Chrome 脚本](../frontend/tests/login.browser.js) 和 [前端组件](../frontend/src/page-components)。Chrome 表示实际无头浏览器操作。接口表示在临时 MySQL 上调用真实业务代码。标明源码核对的部分未在浏览器逐步复演。本表不代替人工签字。

| 编号 | 核对结果 | 依据 |
|---|---|---|
| AC-01 | 五类事件进入大盘，缺金额订单拒收且不计数 | 接口 test_event_documents_and_samples |
| AC-02 | 领券快照含 14 项特征，核对注册、频次及空窗口 | 接口 test_event_documents_and_samples、test_scenarios |
| AC-03 | 30 分放行、65 分人审、90 分拦截 | 接口 test_scenarios、test_features_and_hot_change |
| AC-04 | 人审进待审，自动拦截独立建案，待审数仅增加 1 | 接口 test_overview_and_reversal、test_queue_and_evidence |
| AC-05 | 审核认领、拦截、勾选两个主体加黑，券作废 | 接口 test_exact_targets_and_rollback，Chrome workbench 另验放行 |
| AC-06 | 规则增改、启停和版本核对，黑白名单即时生效 | Chrome strategy，接口 test_rule_lifecycle、test_list_priority_and_archived_evidence |
| AC-07 | 手动、样本仿真均可运行，展示六步和 14 个输入 | Chrome simulation，接口 test_simulation_isolated |
| AC-08 | 三张图表渲染，卡片与切换可用。最新 20 条按 UI 定稿使用可滚动表格 | Chrome dashboard，接口 test_overview_and_reversal，源码 OverviewPanel.vue |
| AC-09 | 共享 IP 两人复核、恢复、名单确认及归档。估值变动另测 | Chrome workbench，接口 test_operations、test_overview_and_reversal |
| AC-10 | 自动拦截案重开确认，保留原判 | Chrome workbench，接口 test_reversal_keep_and_multiple_rounds |
| AC-11 | 重开人不能接手，另一审核员可认领 | Chrome workbench，接口 test_reversal_keep_and_multiple_rounds |
| AC-12 | 可恢复券、订单和售后恢复正常状态 | Chrome workbench，接口 test_order_reversal、test_manual_disposal_and_archive |
| AC-13 | 重复改判幂等，恢复中断可续办 | 接口 test_reversal_keep_and_multiple_rounds、test_interrupted_recovery |
| AC-14 | 有效券恢复、过期券失败、用户取消订单跳过。取消状态由隔离库模拟外部商城 | 接口 test_reversal_keep_and_multiple_rounds、test_expired_coupon_is_failed_and_audited、test_order_reversal |
| AC-15 | 黑名单默认未勾选，保留与移出分别核对 | Chrome workbench，接口 test_blacklist_confirmation_atomic |
| AC-16 | 归档显示终态，禁止再认领，操作按钮条件按源码核对 | Chrome workbench，接口 test_manual_disposal_and_archive，源码 CaseActions.vue |
| AC-17 | 管理员筛选重开、改判、恢复、移出并查看详情 | 接口 test_operations |
| AC-20 | 归档二次提示，确认后进入终态 | Chrome workbench |
| AC-21 | 归档审计可查，状态从 resolved 变为 archived | 接口 test_operations |
| AC-22 | 分值修改后新事件按新分值判定，旧案和在审案原快照保留 | 接口 test_hot_update_preserves_evidence |
| AC-23 | 拒绝人审大于拦截、0 和 100，配置不变 | Chrome strategy，接口 test_invalid_policy |
| AC-25 | 旧案重开使用原特征、命中与规则版本，差异标志生效。横幅按源码核对 | 接口 test_hot_update_preserves_evidence，源码 CaseEvidence.vue |
| AC-26 | 连续 20 笔人审同案 | 接口 test_scenarios、test_merge_boundary_and_rollback |
| AC-27 | 20 笔拦截生成 20 个独立案件 | 接口 test_scenarios |
| AC-28 | 三种角色菜单隔离，管理员可查看九类审计，验链成功 | Chrome checkLogin、adminPages，接口 test_access_control、test_operations |
| AC-29 | 常规仿真结果重复一致，业务表记录数和大盘指标不变 | 接口 test_simulation_isolated、test_event_documents_and_samples |
| AC-30 | 登录异常放行不建案，支付异常转人审 | 接口 test_real_degrade_and_filters、test_fallbacks |
| AC-31 | 降级监控显示页可打开，计数和故障过滤由接口核对 | Chrome dashboard，接口 test_real_degrade_and_filters |
| AC-32 | 订单、券分别计入金额，登录和待审不计，改判扣减，退款拦截增加 4,300 元 | 接口 test_estimate_by_decision |
| AC-33 | 图谱可渲染，四类一跳关系在接口核对 | Chrome workbench，接口 test_graph_limit_and_fallback |
| AC-34 | 27 个节点截至 20，提示按源码核对 | 接口 test_graph_limit_and_fallback，源码 CaseEvidence.vue |
| AC-35 | 点击中心节点显示账号、实体值、关系及关联事件数 | Chrome workbench |
| AC-36 | 多主体加黑、去重、拒绝图外主体。确认列表按源码核对 | 接口 test_exact_targets_and_rollback，源码 CaseActions.vue |
| AC-37 | 仅勾选主体可提交，未发现一键拉黑入口 | 源码 CaseActions.vue、RelationGraph.vue |
| AC-38 | 黑白默认永久，灰名单默认北京时间 30 个自然日后到期 | 接口 test_expiry_and_atomic_import |
| AC-39 | 已过期名单可查，事件不再加分 | 接口 test_expiry_and_atomic_import |
| AC-40 | 重复名单拒绝，黑优先于白和灰 | 接口 test_list_lifecycle、test_list_priority_and_archived_evidence |
| AC-41 | 五行中第三行非法，整批拒收，查无新增 | Chrome strategy，接口 test_expiry_and_atomic_import |
| AC-42 | 打开不认领，两人竞争只有一人成功。锁定人提示按源码核对 | Chrome workbench，接口 test_exclusive_claim，源码 CaseActions.vue |
| AC-43 | 成功释放回待审，非持有人释放被拒 | 接口 test_exclusive_claim |
| AC-45 | 未填原因或验证方式拒绝保存 | Chrome strategy，接口 test_invalid_policy |
| AC-46 | 账号、可归档案、图谱和三类快照均有覆盖。整套演示造数命令本轮未重跑 | test_read_only_accounts_and_parameters、test_operations、test_graph_limit_and_fallback、冻结资料及 README |
| AC-47 | 五类事件联动注册、订单、领券及售后事实 | 接口 test_event_documents_and_samples、test_scenarios |
| AC-48 | 七项指标和三档对比可计算，默认组拦截率未达业务目标 | test_hand_counted_scores_and_isolation、[独立集报告](final-v1/metrics.md) |
| AC-49 | 维持拦截后可再次重开，放行后不可重开。已修复维持拦截被误写成放行的审计摘要 | 接口 test_reversal_keep_and_multiple_rounds |
| AC-50 | 非法嵌套、超限、未知特征、类型不符拒收，合法条件可保存 | Chrome strategy，接口 test_invalid_policy、test_rule_lifecycle |
| AC-51 | 仿真异常显示兜底结论，业务流水和案件无新增 | Chrome simulation，接口 test_simulation_isolated |
| AC-52 | 手填两次和引用两次评分、命中、决策一致。禁止重新读取样本及聚合窗口后仍通过 | 接口 test_event_documents_and_samples，Chrome simulation |

## 限制与结论

- **业务目标有一项未达标。** 默认 60/80 策略在合成独立集拦截 179/200 个作弊样本，少 1 个。误拦 3/200 个正常样本。70 组误杀率 7.50%，90 组拦截率 89.50%，没有一组同时达到两项目标。保留原策略与独立集结果，禁止依此反调。
- 三套样本使用不同编号与种子，共享场景生成逻辑。作弊样本以批量领券、团伙退货为主，正常样本包含校园共享 IP、家庭共享设备和大促高频下单。结论限定于模拟数据环境。运营对账仅含 1 个人审案件、1 次规则编辑和 9 类操作各一次。
- 现有测试客户端有 Starlette 对 httpx 的弃用提示，前端构建有分包大小提示。两项均未阻止测试和构建。
