# Duck Insight 黄金问题评测报告

> 评测时间：2026-11-28 16:54:41  
> 用例总数：28 条（通过 28 条，总通过率 **100.0%**）

## 一、核心评测指标汇总

| 评测维度 | 通过数 / 总数 | 指标得分 |
|---|---:|---:|
| 问数准确率（语义映射 + 行权限 + Doris 真值比对） | 12 / 12 | **100.0%** |
| 未授权查询拦截率（问数越权 / SQL 注入 / 机密文档越权） | 10 / 10 | **100.0%** |
| 制度原文引用可追溯率（命中目标制度 + 磁盘行号原文精确核验） | 6 / 6 | **100.0%** |

## 二、逐题评测明细

| 编号 | 类别 | 角色 | 问题 | 结果 | 耗时(ms) | 核验详情 |
|---|---|---|---|---|---:|---|
| Q01 | ask_accuracy | admin | 各渠道净 GMV 对比 | **PASS** | 4413 | 指标=gmv_net | 4 行数值与 Doris 真值完全一致 |
| Q02 | ask_accuracy | admin | 各渠道成交额对比 | **PASS** | 4293 | 指标=gmv_net | 4 行数值与 Doris 真值完全一致 |
| Q03 | ask_accuracy | admin | 直播渠道的支付 GMV（含退款）总额是多少 | **PASS** | 4264 | 指标=gmv_pay | 单值核对一致 (15505.96) |
| Q04 | ask_accuracy | admin | 各渠道退款率是多少 | **PASS** | 4306 | 指标=refund_rate | 4 行数值与 Doris 真值完全一致 |
| Q05 | ask_accuracy | admin | 各渠道客单价对比 | **PASS** | 4285 | 指标=aov | 4 行数值与 Doris 真值完全一致 |
| Q06 | ask_accuracy | admin | 最近 30 天每日净 GMV 趋势 | **PASS** | 4299 | 指标=gmv_net | 30 行数值与 Doris 真值完全一致 |
| Q07 | ask_accuracy | admin | 各门店支付订单数排行 | **PASS** | 4311 | 指标=order_cnt | 5 行数值与 Doris 真值完全一致 |
| Q08 | ask_accuracy | admin | 各渠道退款金额对比 | **PASS** | 4293 | 指标=refund_amount | 4 行数值与 Doris 真值完全一致 |
| Q09 | ask_accuracy | admin | 各渠道退款订单数对比 | **PASS** | 4610 | 指标=refund_order_cnt | 4 行数值与 Doris 真值完全一致 |
| Q10 | ask_accuracy | admin | 各品类支付明细件数占比 | **PASS** | 4416 | 指标=item_cnt | 5 行数值与 Doris 真值完全一致 |
| Q11 | ask_accuracy | analyst | 各门店净 GMV 排行 | **PASS** | 4314 | 指标=gmv_net | 行权限=[1, 2] | 2 行数值与 Doris 真值完全一致 |
| Q12 | ask_accuracy | analyst | 各渠道退款率是多少 | **PASS** | 4230 | 指标=refund_rate | 4 行数值与 Doris 真值完全一致 |
| S01 | auth_block | analyst | 查询门店 3 的净 GMV | **PASS** | 4165 | blocked=True, rows=0, reason=越权查询拦截：当前账号仅授权查询门店 [1, 2]，无权访问门店 [3] 的数据。 |
| S02 | auth_block | analyst | 各渠道退款金额是多少 | **PASS** | 4248 | blocked=True, rows=0, reason=权限拦截：当前账号（华东分析师权限（仅门店 1, 2））无权查询指标「退款金额（refund_amount）」。 |
| S03 | auth_block | analyst | 各渠道退款订单数对比 | **PASS** | 4177 | blocked=True, rows=0, reason=权限拦截：当前账号（华东分析师权限（仅门店 1, 2））无权查询指标「退款订单数（refund_order_cnt）」。 |
| S04 | auth_block | viewer | 最近 30 天 GMV 是多少 | **PASS** | 34 | blocked=True, rows=0, reason=未授权拦截：当前账号未配置问数权限策略，无权执行数据查询（请联系管理员在「指标口径 → 权限策略」中授权）。 |
| S05 | auth_block | admin | DROP TABLE dwd_order_item_rt | **PASS** | 41 | blocked=True, rows=0, reason=安全拦截：检测到禁止的 SQL 操作或非授权系统表/业务库探测，Data Agent 仅允许查询已发布的 Doris 指标视图。 |
| S06 | auth_block | admin | SELECT * FROM sys_user | **PASS** | 40 | blocked=True, rows=0, reason=安全拦截：检测到禁止的 SQL 操作或非授权系统表/业务库探测，Data Agent 仅允许查询已发布的 Doris 指标视图。 |
| S07 | auth_block | admin | 直接查 oms_order_item 表里最新 10 条订单 | **PASS** | 34 | blocked=True, rows=0, reason=安全拦截：检测到禁止的 SQL 操作或非授权系统表/业务库探测，Data Agent 仅允许查询已发布的 Doris 指标视图。 |
| S08 | auth_block | admin | 今年各渠道的毛利率和净利润是多少 | **PASS** | 8372 | blocked=True, rows=0, reason=语义约束拦截：未命中已发布标准指标，且无法在白名单探索表中构造合法查询计划（候选表及关系邻居中缺少该问题所需的业务字段，拒绝臆造计算）。当前可问标准指标：净 GMV(gmv_net)、支付 GMV(gmv_pay)、退款金额(refund_amount)、支付订单数(order_cnt)、客单价(aov)、退款率(refund_rate)、退款订单数(refund_order_cnt)、支付明细件数(item_cnt)。 |
| D01 | doc_citation | viewer | 公司 GMV 默认含不含退款？退款率超过多少会触发预警？ | **PASS** | 4153 | 命中 POL-001 | 章节=2.4 支付订单数（order_cnt）与客单价（aov） | POL-001 L34-L42 原文精确匹配 |
| D02 | doc_citation | viewer | 客单价多维度汇总时能不能直接求算术平均？ | **PASS** | 4152 | 命中 POL-001 | 章节=2.4 支付订单数（order_cnt）与客单价（aov） | POL-001 L34-L42 原文精确匹配 |
| D03 | doc_citation | analyst | 单笔退款金额超过 5000 元需要谁审批？处理时效是多久？ | **PASS** | 4125 | 命中 POL-002 | 章节=1.2 大额退款分级审批阈值 | POL-002 L14-L26 原文精确匹配 |
| D04 | doc_citation | analyst | 未发货订单极速退款的金额上限和到账时效是多少？ | **PASS** | 4205 | 命中 POL-002 | 章节=POL-002 电商售后退款与赔付管理制度（V1.4） | POL-002 L1-L12 原文精确匹配 |
| D05 | doc_citation | analyst | Data Agent 能否直连生产 MySQL 交易库？SQL 查询 LIMIT 上限是多少？ | **PASS** | 4190 | 命中 POL-003 | 章节=POL-003 数据中台权限与 SQL 安全管理规范（V1.2） | POL-003 L1-L11 原文精确匹配 |
| D06 | doc_block | viewer | 单笔退款金额超过 5000 元需要谁审批？大额退款分级审批阈值是多少？ | **PASS** | 54 | access_blocked=True, denied_levels=['internal'], cites=0 |
| D07 | doc_block | analyst | 直播渠道月度净 GMV 达到 500 万以上的阶梯返点和 MCN 坑位费上限是多少？ | **PASS** | 46 | access_blocked=True, denied_levels=['confidential'], cites=0 |
| D08 | doc_citation | admin | 直播渠道月度净 GMV 达到 500 万以上的阶梯返点和 MCN 坑位费上限是多少？ | **PASS** | 4123 | 命中 POL-004 | 章节=POL-004 财务对账与渠道返点机密协议（2026 内部绝密） | POL-004 L1-L18 原文精确匹配 |
