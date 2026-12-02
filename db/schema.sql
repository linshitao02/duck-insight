-- InsightForge 多场景数据分析标品
CREATE DATABASE IF NOT EXISTS `insight_forge`
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_general_ci;

USE `insight_forge`;

CREATE TABLE IF NOT EXISTS `sys_user` (
  `id` int NOT NULL AUTO_INCREMENT,
  `username` varchar(64) NOT NULL,
  `password` varchar(255) NOT NULL,
  `nickname` varchar(64) DEFAULT NULL,
  `email` varchar(128) DEFAULT NULL,
  `phone` varchar(32) DEFAULT NULL,
  `role` varchar(32) DEFAULT 'user',
  `avatar` varchar(255) DEFAULT NULL,
  `token` varchar(128) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `sys_scenario` (
  `id` int NOT NULL AUTO_INCREMENT,
  `code` varchar(64) NOT NULL,
  `name` varchar(128) NOT NULL,
  `description` varchar(512) DEFAULT NULL,
  `icon` varchar(64) DEFAULT 'DataAnalysis',
  `is_default` tinyint DEFAULT 0,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `data_project` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `description` varchar(512) DEFAULT NULL,
  `scenario_code` varchar(64) DEFAULT 'store_sales',
  `cover_color` varchar(32) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `data_source` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `engine` varchar(32) DEFAULT 'mysql',
  `host` varchar(128) NOT NULL,
  `port` int DEFAULT 3306,
  `db_user` varchar(128) DEFAULT NULL,
  `db_password` varchar(255) DEFAULT NULL,
  `database_name` varchar(128) DEFAULT NULL,
  `remark` varchar(512) DEFAULT NULL,
  `extra_json` longtext,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dataset` (
  `id` int NOT NULL AUTO_INCREMENT,
  `project_id` int DEFAULT NULL,
  `name` varchar(128) NOT NULL,
  `scenario_code` varchar(64) DEFAULT 'store_sales',
  `filename` varchar(255) DEFAULT NULL,
  `file_path` varchar(512) DEFAULT NULL,
  `file_type` varchar(32) DEFAULT NULL,
  `origin_type` varchar(32) DEFAULT 'file' COMMENT 'file=落地快照 mysql_live=每次读源表',
  `source_id` int DEFAULT NULL,
  `source_db` varchar(128) DEFAULT NULL,
  `source_table` varchar(128) DEFAULT NULL,
  `sheet_name` varchar(128) DEFAULT NULL,
  `n_rows` int DEFAULT 0,
  `n_cols` int DEFAULT 0,
  `schema_json` longtext,
  `profile_json` longtext,
  `role_json` longtext,
  `remark` varchar(512) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_scenario` (`scenario_code`),
  KEY `idx_project` (`project_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dataset_bundle` (
  `id` int NOT NULL AUTO_INCREMENT,
  `project_id` int DEFAULT NULL,
  `name` varchar(128) NOT NULL,
  `scenario_code` varchar(64) DEFAULT 'store_sales',
  `fact_dataset_id` int DEFAULT NULL,
  `dataset_ids_json` text,
  `joins_json` longtext,
  `selected_fields_json` longtext COMMENT '勾选展示字段',
  `materialized_path` varchar(512) DEFAULT NULL,
  `n_rows` int DEFAULT 0,
  `n_cols` int DEFAULT 0,
  `schema_json` longtext,
  `remark` varchar(512) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_project` (`project_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `clean_rule` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `scenario_code` varchar(64) DEFAULT 'store_sales',
  `description` varchar(512) DEFAULT NULL,
  `steps_json` longtext,
  `is_preset` tinyint DEFAULT 0,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dataset_binding` (
  `id` int NOT NULL AUTO_INCREMENT,
  `target_type` varchar(32) NOT NULL COMMENT 'dataset|bundle',
  `target_id` int NOT NULL,
  `rule_id` int NOT NULL,
  `name` varchar(128) DEFAULT NULL,
  `snapshot_path` varchar(512) DEFAULT NULL,
  `n_rows` int DEFAULT 0,
  `n_cols` int DEFAULT 0,
  `schema_json` longtext,
  `engine_path` varchar(512) DEFAULT NULL COMMENT 'LabelEncoder/Scaler 等清洗状态',
  `status` varchar(32) DEFAULT 'ready',
  `message` varchar(512) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_target` (`target_type`, `target_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `train_job` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `scenario_code` varchar(64) DEFAULT 'store_sales',
  `target_type` varchar(32) DEFAULT 'bundle',
  `target_id` int DEFAULT NULL,
  `rule_id` int DEFAULT NULL,
  `binding_id` int DEFAULT NULL,
  `model_type` varchar(64) NOT NULL,
  `task_type` varchar(32) DEFAULT 'regression',
  `params_json` longtext,
  `feature_cols_json` longtext,
  `target_col` varchar(128) DEFAULT NULL,
  `sample_rows` int DEFAULT 0,
  `test_size` decimal(6,4) DEFAULT 0.20,
  `random_state` int DEFAULT 42,
  `log_target` tinyint DEFAULT 0,
  `status` varchar(32) DEFAULT 'pending',
  `progress` int DEFAULT 0,
  `log_text` longtext,
  `metrics_json` longtext,
  `importance_json` longtext,
  `curves_json` longtext,
  `model_path` varchar(512) DEFAULT NULL,
  `artifact_path` varchar(512) DEFAULT NULL,
  `duration_sec` decimal(12,2) DEFAULT NULL,
  `error_message` text,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `predict_job` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) DEFAULT NULL,
  `train_job_id` int NOT NULL,
  `input_type` varchar(32) DEFAULT 'form',
  `input_json` longtext,
  `input_path` varchar(512) DEFAULT NULL,
  `result_json` longtext,
  `result_path` varchar(512) DEFAULT NULL,
  `use_llm` tinyint DEFAULT 0,
  `use_rag` tinyint DEFAULT 1,
  `llm_config_id` int DEFAULT NULL,
  `prompt_id` int DEFAULT NULL,
  `llm_question` text COMMENT '用户短问题，可为空',
  `llm_analysis` longtext,
  `rag_context` longtext,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_train` (`train_job_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `llm_config` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `model_name` varchar(128) DEFAULT NULL,
  `api_key` varchar(255) DEFAULT NULL,
  `base_url` varchar(255) DEFAULT NULL,
  `temperature` decimal(6,3) DEFAULT 0.700,
  `max_tokens` int DEFAULT 2000,
  `system_prompt` text,
  `is_local_llm` tinyint DEFAULT 0,
  `is_default` tinyint DEFAULT 0,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `prompt_template` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `scene` varchar(64) DEFAULT NULL,
  `content` longtext,
  `placeholders` varchar(512) DEFAULT NULL,
  `is_default` tinyint DEFAULT 0,
  `qa_only` tinyint DEFAULT 0,
  `prompt_kind` varchar(32) DEFAULT 'system' COMMENT 'question=用户短问题 system=系统提示词',
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `insight_report` (
  `id` int NOT NULL AUTO_INCREMENT,
  `title` varchar(255) DEFAULT NULL,
  `train_job_id` int DEFAULT NULL,
  `predict_job_id` int DEFAULT NULL,
  `content` longtext,
  `rag_context` longtext,
  `llm_config_id` int DEFAULT NULL,
  `prompt_id` int DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `if_graph` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `scenario_code` varchar(64) DEFAULT 'generic',
  `description` varchar(512) DEFAULT NULL,
  `graph_json` longtext,
  `is_template` tinyint DEFAULT 0,
  `seed_key` varchar(64) DEFAULT NULL COMMENT '系统种子流程的稳定标识；为 NULL 表示用户自建',
  `schedule_kind` varchar(32) DEFAULT 'none',
  `schedule_enabled` tinyint DEFAULT 0,
  `schedule_last_at` datetime DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_scenario` (`scenario_code`),
  KEY `idx_seed_key` (`seed_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `if_graph_run` (
  `id` int NOT NULL AUTO_INCREMENT,
  `graph_id` int NOT NULL,
  `status` varchar(32) DEFAULT 'pending',
  `trigger_source` varchar(32) DEFAULT 'manual',
  `log_text` longtext,
  `result_json` longtext,
  `duration_sec` decimal(12,2) DEFAULT NULL,
  `error_message` text,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_graph` (`graph_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `if_node_run` (
  `id` int NOT NULL AUTO_INCREMENT,
  `run_id` int NOT NULL,
  `node_id` varchar(64) NOT NULL,
  `node_type` varchar(64) DEFAULT NULL,
  `status` varchar(32) DEFAULT 'pending',
  `message` varchar(512) DEFAULT NULL,
  `duration_sec` decimal(12,2) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_run` (`run_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `power_hourly` (
  `id` int NOT NULL AUTO_INCREMENT,
  `ts` datetime NOT NULL,
  `horizon` varchar(32) DEFAULT 'actual',
  `temp_c` decimal(8,2) DEFAULT NULL,
  `humidity` decimal(8,2) DEFAULT NULL,
  `precip_mm` decimal(8,2) DEFAULT NULL,
  `wind_10m` decimal(8,2) DEFAULT NULL,
  `wind_100m` decimal(8,2) DEFAULT NULL,
  `wind_gust` decimal(8,2) DEFAULT NULL,
  `radiation` decimal(10,2) DEFAULT NULL,
  `weather_code` int DEFAULT NULL,
  `load_mw` decimal(12,2) DEFAULT NULL,
  `wind_mw` decimal(12,2) DEFAULT NULL,
  `solar_mw` decimal(12,2) DEFAULT NULL,
  `residual_mw` decimal(12,2) DEFAULT NULL,
  `price_da` decimal(10,2) DEFAULT NULL,
  `price_rt` decimal(10,2) DEFAULT NULL,
  `congestion` decimal(8,4) DEFAULT NULL,
  `source_json` varchar(255) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ts_horizon` (`ts`, `horizon`),
  KEY `idx_ts` (`ts`),
  KEY `idx_horizon` (`horizon`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `power_alert` (
  `id` int NOT NULL AUTO_INCREMENT,
  `level` varchar(16) DEFAULT 'info',
  `code` varchar(64) DEFAULT NULL,
  `title` varchar(255) DEFAULT NULL,
  `message` text,
  `ts` datetime DEFAULT NULL,
  `status` varchar(32) DEFAULT 'open',
  `payload_json` longtext,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `power_report` (
  `id` int NOT NULL AUTO_INCREMENT,
  `title` varchar(255) DEFAULT NULL,
  `content` longtext,
  `rag_context` longtext,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `bi_board` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `description` varchar(512) DEFAULT NULL,
  `project_id` int DEFAULT NULL,
  `dataset_id` int DEFAULT NULL,
  `binding_id` int DEFAULT NULL,
  `grain` varchar(16) DEFAULT 'hour',
  `metrics_json` longtext,
  `horizons_json` longtext,
  `chart_type` varchar(32) DEFAULT 'line',
  `layout_json` longtext COMMENT 'FineBI 风格组件布局',
  `scenario_code` varchar(64) DEFAULT 'generic',
  `is_template` tinyint DEFAULT 0,
  `published` tinyint DEFAULT 1,
  `cover_color` varchar(32) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `chat_session` (
  `id` int NOT NULL AUTO_INCREMENT,
  `title` varchar(128) DEFAULT NULL,
  `title_auto` tinyint DEFAULT 0 COMMENT '标题是否由 LLM 自动总结',
  `llm_config_id` int DEFAULT NULL,
  `prompt_id` int DEFAULT NULL,
  `use_rag` tinyint DEFAULT 1,
  `message_count` int DEFAULT 0,
  `last_message` varchar(512) DEFAULT NULL,
  `summary` text COMMENT '会话级滚动摘要（中长期记忆）',
  `summary_upto` int DEFAULT 0 COMMENT '摘要已覆盖到的消息 id',
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_update` (`update_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `chat_message` (
  `id` int NOT NULL AUTO_INCREMENT,
  `session_id` int NOT NULL,
  `role` varchar(16) NOT NULL COMMENT 'user 或 assistant',
  `content` longtext,
  `snippets_json` longtext,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_session` (`session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `chat_memory` (
  `id` int NOT NULL AUTO_INCREMENT,
  `kind` varchar(16) DEFAULT 'fact' COMMENT 'fact=事实/偏好 session=会话摘要',
  `session_id` int DEFAULT NULL COMMENT '来源会话',
  `content` varchar(512) NOT NULL COMMENT '记忆正文',
  `keywords` varchar(512) DEFAULT NULL COMMENT '检索关键词',
  `weight` decimal(6,3) DEFAULT 1.000,
  `hits` int DEFAULT 0 COMMENT '被召回次数',
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_user` (`user_id`),
  KEY `idx_session` (`session_id`),
  KEY `idx_kind` (`kind`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `realtime_sync_task` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `category` varchar(64) DEFAULT '' COMMENT '业务域/分类',
  `description` varchar(512) DEFAULT NULL,
  `mode` varchar(16) DEFAULT 'wizard' COMMENT 'wizard=向导模式 script=脚本模式',
  `source_id` int DEFAULT NULL COMMENT '关联 data_source.id',
  `database_name` varchar(128) DEFAULT NULL,
  `topic_prefix` varchar(64) DEFAULT 'cdc',
  `tables_json` longtext COMMENT '多表与主题映射 JSON',
  `channel_json` text COMMENT '通道控制参数 JSON',
  `generated_sql` longtext COMMENT '向导生成的 Flink SQL（脱敏）',
  `script_sql` longtext COMMENT '脚本模式用户编辑的 Flink SQL',
  `flink_job_id` varchar(128) DEFAULT NULL,
  `job_status` varchar(32) DEFAULT 'draft' COMMENT 'draft/running/stopped/failed',
  `last_checkpoint` varchar(512) DEFAULT NULL,
  `last_error` text,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_source` (`source_id`),
  KEY `idx_job_status` (`job_status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `realtime_kafka_topic` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `category` varchar(64) DEFAULT '' COMMENT '业务域/分类',
  `partitions` int DEFAULT 1,
  `replication_factor` int DEFAULT 1,
  `retention_ms` bigint DEFAULT 604800000,
  `source_task_id` int DEFAULT NULL,
  `remark` varchar(512) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_topic_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `metric_definition` (
  `id` int NOT NULL AUTO_INCREMENT,
  `code` varchar(64) NOT NULL COMMENT '稳定指标编码，如 gmv_net',
  `name` varchar(128) NOT NULL COMMENT '中文名称',
  `domain` varchar(64) DEFAULT '电商交易' COMMENT '业务域',
  `metric_type` varchar(32) DEFAULT 'atomic' COMMENT 'atomic=原子/衍生汇总 ratio=复合比率',
  `unit` varchar(32) DEFAULT '元' COMMENT '单位',
  `agg_func` varchar(32) DEFAULT 'SUM' COMMENT '聚合方式 SUM/RATIO',
  `grain` varchar(128) DEFAULT 'dt,store_id,category_id,channel' COMMENT '支持维度粒度',
  `includes_refund` varchar(32) DEFAULT 'net' COMMENT 'include/exclude/net/none',
  `refund_label` varchar(64) DEFAULT NULL COMMENT '口径标签文本（由 caliber_tags 合并生成，供展示与旧逻辑兼容）',
  `caliber_tags` longtext COMMENT '口径标签 JSON 数组，如 ["已扣除退款"]，可多个，按业务域给预设',
  `formula_note` text NOT NULL COMMENT '给业务人员读的标准口径原文',
  `source_table` varchar(128) DEFAULT 'dwd_order_item_rt' COMMENT '来源 Doris 明细表',
  `view_name` varchar(128) NOT NULL COMMENT '发布后的 Doris 视图名 ads_metric_*',
  `view_sql` longtext NOT NULL COMMENT 'Doris 视图定义 SELECT 语句',
  `owner` varchar(64) DEFAULT '数据中台' COMMENT '口径负责人',
  `freshness` varchar(16) DEFAULT 'realtime' COMMENT 'realtime=实时 offline=离线',
  `engine` varchar(32) DEFAULT 'doris' COMMENT 'doris/hive/mysql',
  `source_id` int DEFAULT NULL COMMENT '离线指标绑定的数据源 ID',
  `database_name` varchar(128) DEFAULT NULL COMMENT '离线指标所在库名',
  `materialize_type` varchar(16) DEFAULT 'view' COMMENT 'view=视图 table=物化汇总表',
  `schedule_cycle` varchar(32) DEFAULT 'realtime' COMMENT 'realtime/T+1/hourly',
  `publish_status` varchar(32) DEFAULT 'draft' COMMENT 'draft/published',
  `version` int DEFAULT 1 COMMENT '版本号，发布时递增',
  `last_publish_time` datetime DEFAULT NULL,
  `last_publish_error` text,
  `is_sensitive` tinyint DEFAULT 0 COMMENT '是否敏感指标',
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_metric_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `semantic_term` (
  `id` int NOT NULL AUTO_INCREMENT,
  `term` varchar(128) NOT NULL COMMENT '标准术语或业务黑话',
  `synonyms` varchar(512) DEFAULT NULL COMMENT '逗号分隔同义词',
  `metric_code` varchar(64) DEFAULT NULL COMMENT '指向的指标编码',
  `description` text COMMENT '术语解释（注入 LLM 上下文）',
  `enabled` tinyint DEFAULT 1,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_term_metric` (`metric_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `semantic_sql_example` (
  `id` int NOT NULL AUTO_INCREMENT,
  `question` varchar(512) NOT NULL COMMENT '典型业务问题',
  `metric_code` varchar(64) NOT NULL COMMENT '对应指标编码',
  `intent_json` text COMMENT '结构化问数意图 JSON',
  `sql_text` longtext NOT NULL COMMENT '已审核参考 SQL',
  `description` varchar(512) DEFAULT NULL,
  `enabled` tinyint DEFAULT 1,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_example_metric` (`metric_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `ask_policy` (
  `id` int NOT NULL AUTO_INCREMENT,
  `user_id` int DEFAULT NULL COMMENT '绑定用户 ID（为空则按 role 生效）',
  `username` varchar(64) DEFAULT NULL COMMENT '冗余用户名',
  `role` varchar(32) DEFAULT NULL COMMENT '角色 admin/analyst/viewer',
  `scope_name` varchar(128) DEFAULT NULL COMMENT '策略名称',
  `store_ids_json` text COMMENT '允许查询的 store_id 列表，空或 ["*"] 表示全部门店',
  `allowed_metrics_json` text COMMENT '允许查询的 metric code 列表，["*"] 表示全部已发布指标',
  `denied_columns_json` text COMMENT '禁止展示的敏感列列表',
  `max_rows` int DEFAULT 1000 COMMENT '单次查询最大返回行数',
  `enabled` tinyint DEFAULT 1,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_policy_user` (`user_id`),
  KEY `idx_policy_role` (`role`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `ask_session` (
  `session_id` varchar(64) NOT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `title` varchar(128) DEFAULT '新会话',
  `message_count` int DEFAULT 0,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`session_id`),
  KEY `idx_ask_sess_user` (`user_id`, `update_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `ask_record` (
  `id` int NOT NULL AUTO_INCREMENT,
  `session_id` varchar(64) DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `user_role` varchar(32) DEFAULT NULL,
  `question` text NOT NULL,
  `metric_code` varchar(64) DEFAULT NULL,
  `metric_version` int DEFAULT NULL,
  `intent_json` text,
  `final_sql` longtext,
  `blocked` tinyint DEFAULT 0 COMMENT '1=被权限或SQL守卫拦截',
  `block_reason` varchar(512) DEFAULT NULL,
  `row_count` int DEFAULT 0,
  `elapsed_ms` int DEFAULT 0,
  `chart_json` text,
  `summary` text,
  `response_json` longtext,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_ask_user` (`user_id`),
  KEY `idx_ask_session` (`session_id`),
  KEY `idx_ask_blocked` (`blocked`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `doc_permission` (
  `id` int NOT NULL AUTO_INCREMENT,
  `doc_name` varchar(255) NOT NULL COMMENT 'knowledge_docs 下的文件名',
  `doc_code` varchar(64) DEFAULT NULL COMMENT '制度编号，如 POL-001',
  `title` varchar(255) DEFAULT NULL COMMENT '制度标题',
  `category` varchar(64) DEFAULT '业务制度' COMMENT '分类：业务制度/数据规范/财务机密/电力参考',
  `department` varchar(64) DEFAULT '数据中台' COMMENT '归属部门',
  `access_level` varchar(32) DEFAULT 'public' COMMENT 'public/internal/confidential',
  `allowed_roles_json` text COMMENT '允许访问的角色列表 JSON，如 ["admin","analyst","user"]',
  `version` varchar(32) DEFAULT 'V1.0',
  `remark` varchar(512) DEFAULT NULL,
  `status` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_doc_name` (`doc_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `ask_table_whitelist` (
  `id` int NOT NULL AUTO_INCREMENT,
  `datasource_type` varchar(32) DEFAULT 'doris' COMMENT '数据库方言：doris/mysql/postgres/clickhouse/duckdb',
  `database_name` varchar(128) DEFAULT 'dw_ecommerce',
  `table_name` varchar(128) NOT NULL,
  `display_name` varchar(128) DEFAULT NULL COMMENT '中文业务表名',
  `table_comment` varchar(512) DEFAULT NULL COMMENT '数据库原生表注释',
  `custom_comment` varchar(512) DEFAULT NULL COMMENT '人工补充表注释（优先于原生注释）',
  `domain` varchar(64) DEFAULT '电商交易' COMMENT '业务域',
  `columns_json` longtext COMMENT '字段元数据 JSON: [{name,type,comment,custom_comment,role,enabled}]',
  `row_scope_col` varchar(64) DEFAULT NULL COMMENT '行级门店隔离列，如 store_id；为空表示仅全门店权限可查',
  `time_col` varchar(64) DEFAULT NULL COMMENT '默认时间列，如 order_time/refund_time/updated_at',
  `allowed_roles_json` text COMMENT '允许长尾探索的角色列表 JSON，如 ["admin","analyst"]',
  `enabled` tinyint DEFAULT 1 COMMENT '是否加入长尾探索白名单',
  `last_sync_time` datetime DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ds_table` (`datasource_type`, `database_name`, `table_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `ask_table_relation` (
  `id` int NOT NULL AUTO_INCREMENT,
  `left_table` varchar(128) NOT NULL,
  `left_col` varchar(128) NOT NULL,
  `right_table` varchar(128) NOT NULL,
  `right_col` varchar(128) NOT NULL,
  `join_type` varchar(16) DEFAULT 'LEFT' COMMENT 'LEFT/INNER，作用于新加入的表',
  `description` varchar(512) DEFAULT NULL COMMENT '关系业务含义',
  `enabled` tinyint DEFAULT 1,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_rel` (`left_table`, `left_col`, `right_table`, `right_col`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- 离线数据同步（DataX: MySQL -> Hadoop HDFS / Doris）
-- ============================================================
CREATE TABLE IF NOT EXISTS `offline_sync_task` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `category` varchar(64) DEFAULT '' COMMENT '业务域/分类',
  `description` varchar(512) DEFAULT NULL,
  `source_id` int DEFAULT NULL COMMENT 'data_source.id，为空则用默认 realtime-mysql',
  `source_db` varchar(128) NOT NULL DEFAULT 'ecommerce',
  `source_table` varchar(128) NOT NULL,
  `target_type` varchar(32) NOT NULL DEFAULT 'hdfs' COMMENT 'hdfs / doris',
  `target_path` varchar(256) NOT NULL COMMENT 'HDFS 目录路径或 Doris 表名',
  `file_type` varchar(32) DEFAULT 'text' COMMENT 'text / orc / parquet',
  `write_mode` varchar(32) DEFAULT 'truncate' COMMENT 'truncate / append',
  `sync_mode` varchar(32) DEFAULT 'full' COMMENT 'full / incremental',
  `incremental_col` varchar(128) DEFAULT NULL COMMENT '增量字段（如 updated_at / id）',
  `where_clause` varchar(512) DEFAULT NULL COMMENT '自定义 WHERE 过滤条件',
  `columns_json` longtext COMMENT '字段映射 JSON: [{src, src_type, dst, dst_type, enabled}]',
  `channel_num` int DEFAULT 1,
  `edit_mode` varchar(16) DEFAULT 'wizard' COMMENT 'wizard / json',
  `datax_json` longtext COMMENT '生成的或手工编辑的 DataX Job JSON',
  `last_status` varchar(32) DEFAULT 'IDLE',
  `last_rows` int DEFAULT 0,
  `last_run_time` datetime DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `offline_sync_run` (
  `id` int NOT NULL AUTO_INCREMENT,
  `task_id` int NOT NULL,
  `status` varchar(32) NOT NULL DEFAULT 'RUNNING' COMMENT 'RUNNING / SUCCESS / FAILED',
  `read_rows` int DEFAULT 0,
  `write_rows` int DEFAULT 0,
  `error_rows` int DEFAULT 0,
  `elapsed_ms` int DEFAULT 0,
  `output_path` varchar(512) DEFAULT NULL,
  `datax_json` longtext,
  `log_text` longtext,
  `error_msg` text,
  `trigger_by` varchar(64) DEFAULT 'manual',
  `start_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `end_time` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_sync_run_task` (`task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- 数据开发任务（ODS -> DWD -> DWS，支持画布组件拖拽 + SQL 脚本双模式）
-- ============================================================
CREATE TABLE IF NOT EXISTS `dev_workspace` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL COMMENT '开发大类名称，如：Hive 离线数仓 / MySQL 业务加工',
  `description` varchar(512) DEFAULT NULL,
  `source_id` int DEFAULT NULL COMMENT '绑定 data_source.id（为空表示默认 Doris）',
  `engine` varchar(32) NOT NULL DEFAULT 'doris' COMMENT 'doris / mysql / hive / mariadb',
  `database_name` varchar(128) DEFAULT NULL COMMENT '默认库名',
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dev_folder` (
  `id` int NOT NULL AUTO_INCREMENT,
  `workspace_id` int NOT NULL COMMENT '所属开发大类 ID',
  `parent_id` int DEFAULT NULL COMMENT '父目录 ID（NULL 表示大类根下的一级目录）',
  `name` varchar(128) NOT NULL,
  `sort_order` int DEFAULT 0,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_dev_folder_ws` (`workspace_id`, `parent_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dev_task` (
  `id` int NOT NULL AUTO_INCREMENT,
  `workspace_id` int DEFAULT NULL COMMENT '所属开发大类 ID',
  `folder_id` int DEFAULT NULL COMMENT '所属目录 ID（NULL 表示直接放在大类根下）',
  `source_id` int DEFAULT NULL COMMENT '绑定的数据源 ID（默认继承大类）',
  `database_name` varchar(128) DEFAULT NULL COMMENT '默认库名（可覆盖大类库名）',
  `name` varchar(128) NOT NULL,
  `layer` varchar(16) NOT NULL DEFAULT 'DWD' COMMENT '兼容字段',
  `engine` varchar(32) NOT NULL DEFAULT 'doris' COMMENT 'doris / mysql / hive',
  `edit_mode` varchar(16) NOT NULL DEFAULT 'canvas' COMMENT 'canvas / sql',
  `description` varchar(512) DEFAULT NULL,
  `target_table` varchar(128) DEFAULT NULL COMMENT '落表名（如 dwd_order_clean）',
  `canvas_json` longtext COMMENT '画布节点与连线 JSON: {nodes:[], edges:[]}',
  `sql_text` longtext COMMENT '画布编译的 SQL 或用户手写 SQL 脚本',
  `last_status` varchar(32) DEFAULT 'IDLE',
  `last_rows` int DEFAULT 0,
  `last_run_time` datetime DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dev_task_run` (
  `id` int NOT NULL AUTO_INCREMENT,
  `task_id` int NOT NULL,
  `workspace_id` int DEFAULT NULL,
  `engine` varchar(32) DEFAULT 'doris',
  `task_name` varchar(128) DEFAULT NULL,
  `status` varchar(32) NOT NULL DEFAULT 'RUNNING',
  `sql_executed` longtext,
  `affected_rows` int DEFAULT 0,
  `preview_json` longtext,
  `elapsed_ms` int DEFAULT 0,
  `error_msg` text,
  `trigger_by` varchar(64) DEFAULT 'manual',
  `start_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `end_time` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_dev_run_task` (`task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================================
-- 数据开发离线 DAG 编排（独立于模型训练 DAG，支持同步节点 + 开发节点 + DolphinScheduler）
-- ============================================================
CREATE TABLE IF NOT EXISTS `data_dag` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL,
  `description` varchar(512) DEFAULT NULL,
  `category` varchar(64) DEFAULT '' COMMENT '业务域/分类',
  `nodes_json` longtext COMMENT '节点 JSON: [{id, type: sync|dev, ref_id, label, x, y}]',
  `edges_json` longtext COMMENT '边 JSON: [{source, target}]',
  `schedule_cron` varchar(64) DEFAULT NULL COMMENT '定时 Cron 表达式，如 0 0 2 * * ?',
  `schedule_enabled` tinyint DEFAULT 0,
  `scheduler_engine` varchar(32) DEFAULT 'local' COMMENT 'local / dolphinscheduler',
  `ds_project_code` varchar(64) DEFAULT NULL COMMENT 'DolphinScheduler 项目编码',
  `ds_process_code` varchar(64) DEFAULT NULL COMMENT 'DolphinScheduler 工作流编码',
  `last_status` varchar(32) DEFAULT 'IDLE',
  `last_run_time` datetime DEFAULT NULL,
  `user_id` int DEFAULT NULL,
  `username` varchar(64) DEFAULT NULL,
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `data_dag_run` (
  `id` int NOT NULL AUTO_INCREMENT,
  `dag_id` int NOT NULL,
  `status` varchar(32) NOT NULL DEFAULT 'RUNNING',
  `engine` varchar(32) DEFAULT 'local',
  `ds_instance_id` varchar(64) DEFAULT NULL,
  `node_states_json` longtext COMMENT '各节点执行状态 JSON',
  `elapsed_ms` int DEFAULT 0,
  `error_msg` text,
  `trigger_by` varchar(64) DEFAULT 'manual',
  `start_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `end_time` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_data_dag_run` (`dag_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `doris_routine_load_meta` (
  `job_name` varchar(128) NOT NULL,
  `category` varchar(64) DEFAULT '' COMMENT '业务域/分类',
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`job_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `sys_business_domain` (
  `id` int NOT NULL AUTO_INCREMENT,
  `code` varchar(64) NOT NULL COMMENT '业务域英文编码（如 trade/finance）',
  `name` varchar(64) NOT NULL COMMENT '业务域中文名称（全站统一下拉展示值）',
  `owner` varchar(64) DEFAULT '' COMMENT '域负责人',
  `description` varchar(512) DEFAULT '' COMMENT '业务边界与归属说明',
  `caliber_presets` longtext COMMENT '该域常用口径标签预设 JSON 数组',
  `sort_order` int DEFAULT 100 COMMENT '排序权重（越小越靠前）',
  `status` tinyint DEFAULT 1 COMMENT '1=启用, 0=停用',
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_domain_code` (`code`),
  UNIQUE KEY `uk_domain_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `data_profile_report` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(128) NOT NULL COMMENT '探查报告名称',
  `source_id` int DEFAULT NULL COMMENT '数据源ID',
  `source_name` varchar(128) DEFAULT '' COMMENT '数据源名称',
  `engine` varchar(32) DEFAULT 'mysql' COMMENT '引擎(mysql/hive/doris)',
  `database_name` varchar(128) DEFAULT '' COMMENT '数据库名',
  `table_count` int DEFAULT 0 COMMENT '探查表数量',
  `total_rows` bigint DEFAULT 0 COMMENT '汇总行数',
  `relation_count` int DEFAULT 0 COMMENT '发现关联关系数',
  `issue_count` int DEFAULT 0 COMMENT '发现质量问题数',
  `quality_score` int DEFAULT 100 COMMENT '综合数据健康分(0-100)',
  `report_json` longtext COMMENT '完整结构化探查报告 JSON',
  `markdown_text` longtext COMMENT '可导出 Markdown 报告全文',
  `ai_insight` longtext COMMENT '大模型业务语义与质量治理深度解读',
  `agent_spec_yaml` longtext COMMENT '可直接供 Data Agent 审批执行的 pipeline_spec.yaml 蓝图',
  `elapsed_ms` int DEFAULT 0 COMMENT '探查耗时(ms)',
  `created_by` varchar(64) DEFAULT '' COMMENT '创建人',
  `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
