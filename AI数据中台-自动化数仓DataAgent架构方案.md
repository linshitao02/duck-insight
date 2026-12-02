# Duck Insight 自动化数仓 Data Agent 架构与落地方案

> 面向场景：面对**一大批待接入业务表**，通过 Agent 自动化操控 Duck Insight 接口，端到端完成 **元数据探查 → ODS 离线/实时同步 → DWD 明细清洗 → DWS 轻度汇总 → DAG 编排与调度推送 → ADS 日/月/年指标口径配置与发布**。

---

## 一、核心架构判断：先回答两个最关键的设计问题

### 1. 开发一套适配本系统的 MCP + Skills 给 Agent 装上，是不是相对可控？

**结论：方向非常正确，但「仅靠 MCP + Skills」只适合中小批量交互式开发；要做大批量、生产级自动化，必须是「确定性状态机 + Skills + MCP」三层解耦。**

| 层级 | 职责 | 解决什么问题 | 对应组件 |
|---|---|---|---|
| **执行面：MCP Server** | 把 Duck Insight REST API 封装为强类型工具 + 安全护栏 | 让 Agent「手脚标准、越权不了、能校验、能试跑」 | `duck-insight-mcp` |
| **知识面：Skills (`SKILL.md`)** | 沉淀数仓分层规范、SQL 模板、口径规则、检查清单 | 让 Agent「懂本司数仓规范、不乱起名、少写方言错」 | `skills/dw-*/SKILL.md` |
| **控制面：状态机 / 蓝图编排** | 管理批量任务进度、阶段跳转、失败重试、人工审批门禁 | 解决大批量表上下文爆炸、中途断连无法续跑、跳步漏表 | `PipelineSpec` + 状态机（LangGraph / 后端批处理任务表） |

**为什么大批量表不能只靠纯对话 Agent（ReAct）+ MCP + Skills？**
1. **上下文膨胀**：1 张表从探查到发布日/月/年指标约产生 15~25 次工具调用；一次处理 30 张表，对话上下文迅速超限，模型开始遗忘早期表名和规则。
2. **断点续跑困难**：如刚才遇到的远程 Hive 偶发 `TSocket read 0 bytes`，纯对话式 Agent 很难精准定位哪几张表已建完、哪几张在草稿态、哪几张需要幂等重试。
3. **审批成本高**：如果每建一个任务都问人一次，30 张表要确认 200 次；如果完全不问人，写错口径会污染生产库。正确做法是**蓝图驱动（Spec-Driven）**——让 Agent 先生成一份结构化《数仓建模与指标蓝图》，人只审一次蓝图，通过后自动批量落地。

---

### 2. `SKILL.md` 里写「满足条件就跳转到另一个 `SKILL.md`」，这样链式跳转行不行？

**结论：分场景看——「人机协作（1~5 张表）」完全可行；「大批量自动化（10~100 张表）」不建议把状态跳转写在 Markdown 里。**

#### 场景 A：Cursor / Claude Code 里人机协作（1~5 张表）——适合「Router Skill + Sub-Skills」
这是目前 Anthropic / Cursor 推荐的**渐进式披露（Progressive Disclosure）**模式：
- 主技能 `SKILL.md` 不塞满所有细节，而是写清晰的**阶段路由表**（例如：进入同步阶段先读 `02-ods-sync.md`，校验通过后读 `03-dwd-dws-dev.md`，再读 `05-metric-publish.md`）。
- 优点：实现成本极低（零代码编排）、在 IDE 里人随时看着每一步的输出、能及时叫停纠偏。
- 注意事项：
  - 每个跳转条件必须有**硬性证据门禁**（例如「必须调用 `metric_sql_dry_run` 返回 `ok=true` 且行数 > 0 才能进入发布」），不能只靠模型口头说「我觉得没问题了」。
  - 限制单次最大重试次数（如单步失败超过 3 次必须停下上报，防止死循环）。

#### 场景 B：大批量表自动化（10~100 张表）——**不要用 Markdown 做状态机**
用 Markdown 文本控制多步跳转在批量任务中有 4 个硬伤：
1. **跳转是概率性的**：长上下文下 LLM 容易跳过某个校验步骤或忘记读取下一个 Skill。
2. **没有并发与限流**：50 张表需要按批次并发/限流执行，不能线性塞进同一条对话。
3. **缺少结构化状态落库**：执行到第 23 张表服务重启，Markdown 无法记录 `table_23: dws_done, metric_pending`。
4. **错误恢复弱**：网络抖动（如 Hive `TSocket read 0 bytes`）应该由代码层指数退避重试 3 次，而不是浪费大模型 Token 去重新思考。

**最佳实践（代码控流 + Skill 控质）**：
- **什么时候跳转、重试几次、在哪卡人工审批** → 写在 **代码状态机**（如 LangGraph / Python 状态机）里，100% 确定性。
- **当前这一步 SQL 怎么写、表怎么命名、指标怎么上卷** → 在对应节点里只加载**该阶段的 `SKILL.md`**，上下文极短、生成准确率最高。

---

## 二、市面上流行且可落地的 Data Agent 方案对比

目前工业界真正跑通生产环境的 Data Engineering Agent（Databricks Assistant / Agent Bricks、Snowflake Cortex、阿里云 DataWorks Copilot、火山引擎 DataLeap、以及开源 LangGraph + dbt/MCP 方案），基本收敛为以下 4 条共性原则：

1. **Plan-First / Spec-Driven（先蓝图、后执行）**
   不让 Agent 边想边改生产库，而是先把源库探查结果转成一份可审阅的 **YAML/JSON 建模蓝图**（表映射、分区字段、主键、DIM 维表层实体、DWD 事实过滤条件、DWS 汇总粒度、日/月/年指标清单、DAG 依赖边），人审过蓝图后再进入确定性执行阶段。
2. **Dry-Run & Quality Gate First（先校验试跑、后落表发布）**
   所有生成物必须过「静态规范校验 → 引擎 `EXPLAIN` → `LIMIT 10` 试跑 → 行数/主键空值/金额守恒核对」四关，才允许正式发布或推送调度。
3. **Tool Stratification（工具按风险分级）**
   - **L0 只读探查类**：查数据源、查库表字段、查业务域、查已有任务与指标（完全放开，自动调用）。
   - **L1 校验试跑类**：SQL 静态检查、`EXPLAIN`、`dry-run`、生成 DataX JSON 预览（完全放开，自动调用）。
   - **L2 草稿写入类**：创建/更新同步任务、开发任务、DAG 草稿、指标草稿（幂等 upsert，可批量自动执行）。
   - **L3 生产生效类**：正式执行落表、发布指标视图/表、推送 DolphinScheduler 并开启定时、删除对象（**强制人工审批或批次审批门禁**）。
4. **幂等性设计（Idempotency）**
   所有创建动作按唯一业务键（如任务名、表名、指标 `code`）实现 **Create-or-Update（Upsert）**，重跑整个批次不会产生重复任务或报「已存在」中断。

---

## 三、适配 Duck Insight 的总体架构图

```text
                        ┌─────────────────────────────────────────┐
                        │   入口：对话 / 批量表清单 / Web 作业台    │
                        │  ("接入 oms_* 15张表，生成日/月/年指标") │
                        └────────────────────┬────────────────────┘
                                             │
                                             ▼
┌────────────────────────────────────────────────────────────────────────────────┐
│  控制面：数仓工厂状态机（Phase 1 可用 Cursor/Router Skill；Phase 2 用 LangGraph）│
│                                                                                │
│  [1.探查元数据] ─► [2.生成建模蓝图 Spec] ─► 🛑人工确认蓝图 ─► [3.批量执行流水线] │
│                                                                 │              │
│   每张表/主题独立状态机（可断点续跑、退避重试、审计落库）：         │              │
│   ODS同步 ─► DWD清洗 ─► DWS汇总 ─► DAG编排 ─► 日/月/年指标草稿 ─► 校验试跑      │
│                                                                 │              │
│                                             🛑人工确认发布 ◄────┘              │
│                                                    │                           │
│                                                    ▼                           │
│                                          [4.批量发布 & 推DS]                   │
└───────────────┬─────────────────────────────────────────┬──────────────────────┘
                │ 按阶段按需加载（不串味、不爆上下文）        │ 标准 MCP 协议调用
                ▼                                         ▼
┌──────────────────────────────────┐   ┌─────────────────────────────────────────┐
│  知识面：Skills 规范库            │   │  执行面：duck-insight-mcp (FastMCP)     │
│  ├── SKILL.md (主入口与路由规范)  │   │  ├─ 统一登录鉴权 & Token 续期            │
│  ├── 01-discovery-spec.md        │   │  ├─ L0 只读探查工具（源表/字段/业务域）  │
│  ├── 02-ods-sync.md              │   │  ├─ L1 校验试跑工具（check/validate/dry） │
│  ├── 03-dwd-dws-dev.md           │   │  ├─ L2 幂等草稿工具（upsert 任务/指标）  │
│  ├── 04-dag-orchestration.md     │   │  ├─ L3 生产生效工具（run/publish/push） │
│  └── 05-metric-dmy.md            │   │  └─ 安全护栏（禁外部表TRUNCATE/重试机制）│
└──────────────────────────────────┘   └───────────────────┬─────────────────────┘
                                                           │ HTTP / REST
                                                           ▼
                                       ┌─────────────────────────────────────────┐
                                       │       Duck Insight Backend (:5000)      │
                                       │  /api/offline/sync  /api/dev  /api/metric│
                                       │  /api/dev/dags      /api/domains        │
                                       └─────────────────────────────────────────┘
```

---

## 四、Duck Insight MCP Server 工具清单设计（直接映射现有 API）

推荐使用 Python `FastMCP`（`mcp` 官方 SDK），单独放在仓库 `mcp_server/duck_insight_mcp.py`，通过环境变量 `DUCK_API_BASE`、`DUCK_USER`、`DUCK_PASSWORD` 鉴权，直接复用 Duck Insight 后端已有的 REST 接口。

### 1. 工具分组与风险分级

| 分组 | MCP Tool 名称 | 对应 Duck Insight API | 风险等级 | 核心增强（MCP 层护栏） |
|---|---|---|---|---|
| **主数据 & 源探查** | `list_business_domains` | `GET /api/domains?enabled_only=1` | L0 只读 | 返回启用业务域及 `caliber_presets`，防止乱填域 |
| | `list_datasources` | `GET /api/source/list` | L0 只读 | 隐藏密码，仅返回 `id/name/engine/host/db` |
| | `list_source_tables` | `GET /api/offline/sync/source/tables` | L0 只读 | 支持关键字过滤，避免一次返回上千张表撑爆上下文 |
| | `describe_source_columns` | `GET /api/offline/sync/source/columns` | L0 只读 | 返回列名、类型、注释，供自动推断主键与时间列 |
| | `list_dev_workspaces` | `GET /api/dev/workspaces` | L0 只读 | 获取开发大类（如 Hive 数仓开发）及绑定数据源 |
| | `list_warehouse_tables` | `GET /api/dev/tables` & `/columns` | L0 只读 | 检查 ODS/DWD/DWS 表是否已存在及字段结构 |
| **数据探查 & 蓝图** | `run_data_profile` | `POST /api/profile/run` | L0 只读 | 批量探查表级/字段画像、显式与隐式关联、孤儿检测与健康分 |
| | `get_profile_report` | `GET /api/profile/reports/<id>` | L0 只读 | 读取结构化探查报告 JSON 与 Markdown |
| | `generate_agent_blueprint` | `POST /api/profile/reports/<id>/ai-analyze` | L1 试跑 | 调用默认 LLM 产出业务语义解读与标准 `pipeline_spec.yaml` 蓝图 |
| **离线同步 (ODS)** | `preview_sync_config` | `POST /api/offline/sync/preview-json` | L1 试跑 | 校验 DataX 字段映射与 HDFS/Hive 目标路径 |
| | `upsert_offline_sync_task` | `GET/POST/PUT /api/offline/sync/tasks` | L2 草稿 | **按任务名幂等 Upsert**；强制校验业务域合法 |
| | `run_offline_sync_task` | `POST /api/offline/sync/tasks/<id>/run` | L3 生效 | 触发 DataX 同步，内置超时轮询与失败日志摘要 |
| **数据开发 (DWD/DWS)** | `check_dev_sql` | `POST /api/dev/sql/check` | L1 校验 | 静态 + 引擎语法校验；**额外拦截外部表 `TRUNCATE`** |
| | `upsert_dev_task` | `GET/POST/PUT /api/dev/tasks` | L2 草稿 | **按大类+任务名幂等 Upsert**，自动归入对应目录 |
| | `run_dev_task` | `POST /api/dev/tasks/<id>/run` | L3 生效 | 支持 `dry_run`（试跑）或正式落表，遇 `TSocket read 0 bytes` 自动重试 |
| **DAG 编排** | `get_dag_catalog` | `GET /api/dev/dags/catalog` | L0 只读 | 拉取全部可编排的同步任务与开发任务 ID |
| | `upsert_data_dag` | `GET/POST/PUT /api/dev/dags` | L2 草稿 | **按名称幂等 Upsert**；自动做拓扑环检测与自动排版坐标 |
| | `run_data_dag` | `POST /api/dev/dags/<id>/run` | L3 生效 | 执行本地 DAG 试跑，返回每个节点状态与耗时 |
| | `push_dag_to_dolphinscheduler` | `POST /api/dev/dags/<id>/push-ds` | L3 生效 | 推送到 DS（默认不启用定时，避免误调度） |
| **指标口径 (日/月/年)** | `validate_metric_sql` | `POST /api/metric/sql/validate` | L1 校验 | 刚上线的静态规范 + `EXPLAIN` 校验 |
| | `dry_run_metric_sql` | `POST /api/metric/sql/dry-run` | L1 试跑 | 刚上线的免保存试跑（前 10 行），验证 `dt` / `metric_value` |
| | `upsert_metric` | `GET/POST/PUT /api/metric` | L2 草稿 | **按指标 `code` 幂等 Upsert**；强制校验 `domain` 在启用业务域中 |
| | `publish_metric` | `POST /api/metric/<code>/publish` | L3 生效 | 要求先 `validate` + `dry_run` 通过；遇 Hive 瞬断自动重试 2 次 |
| | `preview_metric` | `GET /api/metric/<code>/preview` | L0 只读 | 发布后做最终数据验收 |

### 2. MCP 层必须内置的 5 条硬护栏（代码保证，不依赖大模型自觉）
1. **幂等 Upsert**：所有写接口先按唯一键查询，存在则 `PUT` 更新，不存在则 `POST` 创建，确保整批重跑安全。
2. **主数据强校验**：写 `domain` / `category` 前自动核对 `list_business_domains`，不在启用列表直接拒绝并返回可选列表。
3. **高危 SQL 拦截**：对 Hive 外部表禁止生成 `TRUNCATE TABLE`（提醒改用 `INSERT OVERWRITE TABLE`）；指标 SQL 禁止任何写操作。
4. **瞬断退避重试**：遇到 HiveServer2 的 `TSocket read 0 bytes` 或短暂连接拒绝，MCP 层自动等待 15 秒重试最多 2 次，对 Agent 透明自愈。
5. **写入模式开关（`DRY_RUN_MODE` / `REQUIRE_APPROVAL`）**：支持给 MCP 配一个启动模式——`plan_only`（只能调 L0/L1/L2 草稿，不能触发 L3 发布与调度）或 `full`（批准后开放 L3）。

---

## 五、Skills 目录结构与「分阶段按需加载」写法

在仓库中建立 `.cursor/skills/duck-dw-factory/`（或给外部 Agent 挂载同目录）：

```text
skills/duck-dw-factory/
├── SKILL.md                     # 主技能：总目标、约束红线、阶段状态表与子技能索引
├── phases/
│   ├── 01-discovery-and-spec.md # 阶段1：批量探查源表 -> 输出标准建模蓝图 YAML（含人工确认门禁）
│   ├── 02-ods-sync.md           # 阶段2：ODS 同步命名规范、HDFS/Hive 路径规则、全量/增量策略
│   ├── 03-dwd-dws-modeling.md   # 阶段3：DWD 清洗模板、DWS 聚合模板、Hive/Doris 方言禁忌
│   ├── 04-dag-orchestration.md  # 阶段4：ODS -> DWD -> DWS 依赖编排规则、扇出/汇合规范
│   └── 05-metric-dmy.md         # 阶段5：日/月/年指标统一模板、加权均值、去重指标注意项
└── templates/
    ├── pipeline_spec.schema.yaml # 蓝图标准结构定义（供 Agent 严格照填）
    └── quality_checklist.md      # 最终交付核对清单（行数守恒、金额核对、空值检查）
```

### 主 `SKILL.md` 的正确写法（关键示范）

不要写成模糊的自然语言跳转，而要写成**带前置门禁与产出物约束的阶段清单**：

```markdown
## 执行阶段（必须按顺序完成，严禁跳步）

| 阶段 | 子技能文件 | 进入前置条件（硬门禁） | 本阶段必须产出 |
|---|---|---|---|
| P1 探查与蓝图 | `phases/01-discovery-and-spec.md` | 用户给出源库及待接入表清单 | `pipeline_spec.yaml` + **等待用户确认** |
| P2 ODS 同步 | `phases/02-ods-sync.md` | 用户已批准 `pipeline_spec.yaml` | 每张表 `upsert_offline_sync_task` + `run` 成功且行数 > 0 |
| P3 DWD/DWS 开发 | `phases/03-dwd-dws-modeling.md` | 上游 ODS 表在 Hive 可查且行数 > 0 | 所有 DWD/DWS SQL 过 `check_dev_sql` 并落表成功 |
| P4 DAG 编排 | `phases/04-dag-orchestration.md` | 所有同步与开发任务 ID 就绪 | 生成 DAG（ODS→DWD→DWS），本地 `run_data_dag` 全节点 SUCCESS |
| P5 日/月/年指标 | `phases/05-metric-dmy.md` | DWS 汇总表验收通过 | 日/月/年指标全部通过 `validate` + `dry_run`，经确认后 `publish` |

## 熔断与升级规则
- 任何单步连续失败 3 次，立即停止该表并记录到失败清单，不得继续执行其下游节点。
- 严禁未经用户确认自动开启 DolphinScheduler 定时调度。
```

### 日/月/年指标子技能 (`05-metric-dmy.md`) 的核心规则示例
- **命名约定**：
  - 编码：`<业务动作>_<度量>_daily` / `_monthly` / `_yearly`（如 `refund_amt_daily` / `refund_amt_monthly` / `refund_amt_yearly`）
  - 视图名：`ads_offline_metric_<缩写>_daily` / `_monthly` / `_yearly`
- **物化策略**：
  - 日/月/年指标优先基于 DWS 日汇总表建 **逻辑视图（VIEW）**，这样底层日表每天 T+1 刷新时，日/月/年指标零维护成本自动更新。
- **聚合口径红线**：
  - 金额、件数、笔数（可加性指标）：直接从 DWS 日表 `SUM(...)` 上卷，月按 `SUBSTR(CAST(dt AS STRING), 1, 7)`，年按 `SUBSTR(CAST(dt AS STRING), 1, 4)`。
  - 比率、客单价、均价（不可直接平均的指标）：严禁 `AVG(daily_avg)`，必须用 `SUM(分子) / NULLIF(SUM(分母), 0)` 加权计算。
  - 去重指标（UV、去重订单数等非可加性指标）：月/年维度若业务要求严格去重，必须注明并改由 DWD 明细表 `COUNT(DISTINCT ...)` 计算，不可盲目 `SUM(daily_distinct_cnt)`。

---

## 六、蓝图文件（`pipeline_spec.yaml`）示例

面对一大批表时，**蓝图是人与 Agent 之间最核心的契约**。Agent 探查完元数据后先吐出这份 YAML，你扫一眼改几个字段或口径，批准后系统自动批量跑完：

```yaml
batch_name: ecommerce_refund_batch_202611
business_domain: 售后风控
target_engine: hive
target_source_id: 5
workspace_name: Hive离线数仓

tables:
  - source_table: oms_refund_order
    sync_mode: overwrite        # overwrite / incremental
    ods_table: ods.ods_oms_refund_order
    time_col: refund_time
    pk_col: refund_id
    dwd:
      table: dwd.dwd_refund_completed_detail
      filter: "status = 'completed'"
    dws:
      - table: dws.dws_refund_daily_summary
        grain: [refund_date]
        measures:
          - { name: total_refund_amt, expr: "SUM(refund_amount)" }
          - { name: refund_cnt, expr: "COUNT(*)" }
          - { name: refund_order_cnt, expr: "COUNT(DISTINCT order_id)" }
    metrics:
      - base_code: refund_amt
        base_name: 退款金额
        unit: 元
        caliber_tags: [仅退款]
        periods: [daily, monthly, yearly]   # 自动展开成 3 条指标
        source_dws: dws.dws_refund_daily_summary
        measure_col: total_refund_amt
        strict_distinct_from_dwd: false

dag:
  name: 售后风控_退款主题T+1流水线
  schedule_cron: "0 0 2 * * ?"
  push_to_ds: true
  enable_schedule_immediately: false
```

---

## 七、分阶段落地路线（务实可执行，不贪大求全）

| 阶段 | 周期 | 交付物 | 适用规模 | 验收标准 |
|---|---|---|---|---|
| **P0：MCP 底座 + 护栏** | 3~5 天 | `mcp_server/duck_insight_mcp.py`（封装 20 个核心 API，含幂等 Upsert、业务域校验、外部表 TRUNCATE 拦截、Hive 瞬断重试） | 全部规模的基础 | 在 Cursor / Claude Code 里挂载 MCP，能用一句话探查表、试跑 SQL、创建草稿 |
| **P1：Router Skill + 蓝图驱动** | 3~4 天 | `skills/duck-dw-factory/`（主路由 + 5 个阶段子技能 + 蓝图模板） | 1~10 张表半自动交付 | 给定 3 张 MySQL 业务表，Agent 自动出蓝图 → 人确认 → 一键跑通 ODS/DWD/DWS/DAG + 日/月/年指标发布 |
| **P2：状态机批量工厂（LangGraph + 进度表）** | 1~2 周 | 后端新增 `agent_batch_job` / `agent_batch_item` 状态表 + LangGraph 编排器 + Duck Insight 前端「批量建模助手」页 | 10~100+ 张表批量生产 | 支持一次导入 30 张表，按批次并发执行、单表失败隔离与断点续跑、全流程审计与汇总验收报告 |

---

## 八、给当前项目的直接落地建议（下一步可以做什么）

结合 Duck Insight 现状（你的离线同步、数据开发、DAG、业务域管理、指标校验与试跑 API **已经全部齐备**），现在启动自动化数仓 Agent 的门槛非常低：

1. **先补 1 个后端小能力（可选，为幂等服务）**：目前接口都齐了，只需在 MCP 层做「先 list 查重再 POST/PUT」即可实现幂等，不需要大改后端。
2. **先做 P0 + P1**：用 1 个 Python 文件把 `duck-insight-mcp` 跑起来，配上 `skills/duck-dw-factory/`，先拿你手头的 2~3 张电商/财务表跑一轮端到端实测。
3. **跑顺后再升级 P2**：等 P1 跑过 5~10 张表，把踩过的所有方言坑和口径特例沉淀进 `phases/*.md` 之后，再把外层循环抽成 LangGraph 状态机挂进 Duck Insight 页面里，做成真正的「批量自动化数仓工厂」。
