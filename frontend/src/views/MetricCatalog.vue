<template>
  <div class="metric-page">
    <div class="page-head">
      <div>
        <h2>指标口径中心（实时 + 离线）</h2>
        <p>对齐 DataWorks / Taier 指标管理与 SQLBot 语义层：统一维护实时 Doris 指标视图（<code>ads_metric_*</code>）与离线 Hive / MySQL 指标视图或物化汇总表、业务术语同义词、SQL 示例与权限策略。</p>
      </div>
      <div class="head-ops">
        <el-button v-if="isAdmin" type="success" :loading="publishingAll" @click="onPublishAll">
          一键发布全部指标
        </el-button>
        <el-button v-if="isAdmin" type="primary" @click="openMetricDialog()">新建指标</el-button>
        <el-button @click="loadAll">刷新</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <article class="stat">
        <span>核心指标总数</span>
        <strong>{{ metrics.length }}</strong>
        <small>实时 {{ realtimeCount }} 个 · 离线 {{ offlineCount }} 个</small>
      </article>
      <article class="stat on">
        <span>已发布指标视图 / 表</span>
        <strong>{{ publishedCount }} / {{ metrics.length }}</strong>
        <small>支持 Doris 实时视图与 Hive / MySQL 离线产出</small>
      </article>
      <article class="stat">
        <span>业务术语同义词</span>
        <strong>{{ terms.length }}</strong>
        <small>自动映射口语/黑话至标准口径</small>
      </article>
      <article class="stat">
        <span>SQL 训练示例</span>
        <strong>{{ examples.length }}</strong>
        <small>Few-shot 注入提升问数准确率</small>
      </article>
    </div>

    <el-card shadow="never">
      <el-tabs v-model="activeTab">
        <!-- Tab 1: 指标目录 -->
        <el-tab-pane label="指标口径目录" name="metrics">
          <div class="tab-bar">
            <el-input v-model="metricKw" placeholder="搜索指标名称 / 编码 / 口径说明" clearable style="width: 260px" />
            <el-radio-group v-model="freshnessFilter" size="small">
              <el-radio-button label="">全部时效</el-radio-button>
              <el-radio-button label="realtime">实时 (Doris)</el-radio-button>
              <el-radio-button label="offline">离线 (Hive/MySQL)</el-radio-button>
            </el-radio-group>
            <el-select
              v-model="domainFilter"
              clearable
              filterable
              size="small"
              placeholder="全部业务域"
              style="width: 150px"
            >
              <el-option v-for="d in domainOptions" :key="d" :label="d" :value="d" />
            </el-select>
          </div>
          <el-table :data="filteredMetrics" stripe border size="small">
            <el-table-column label="指标" min-width="175">
              <template #default="{ row }">
                <div class="metric-title">
                  <strong>{{ row.name }}</strong>
                  <el-tag size="small" type="info" effect="plain">{{ row.code }}</el-tag>
                </div>
                <div class="sub-line">{{ row.domain }} · 单位：{{ row.unit || '-' }} · {{ row.metric_type === 'ratio' ? '复合比率(加权)' : '汇总指标' }}</div>
              </template>
            </el-table-column>
            <el-table-column label="时效 & 引擎" width="150">
              <template #default="{ row }">
                <div style="display:flex;gap:4px;align-items:center;flex-wrap:wrap">
                  <el-tag :type="row.freshness === 'offline' ? 'warning' : 'success'" size="small" effect="dark">
                    {{ row.freshness === 'offline' ? '离线' : '实时' }}
                  </el-tag>
                  <el-tag size="small" effect="plain">{{ (row.engine || 'doris').toUpperCase() }}</el-tag>
                </div>
                <div class="sub-line">
                  {{ row.materialize_type === 'table' ? '物化汇总表' : '逻辑视图' }} · {{ row.schedule_cycle || 'realtime' }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="口径标签" min-width="180">
              <template #default="{ row }">
                <el-tag
                  v-for="t in (row.caliber_tags || [])"
                  :key="t"
                  size="small"
                  effect="light"
                  class="caliber-tag"
                >
                  {{ t }}
                </el-tag>
                <span v-if="!(row.caliber_tags || []).length" class="muted-text">未设置</span>
              </template>
            </el-table-column>
            <el-table-column prop="formula_note" label="标准口径原文（问数必引）" min-width="250" show-overflow-tooltip />
            <el-table-column label="产出对象 & 版本" min-width="200">
              <template #default="{ row }">
                <code class="view-code">{{ row.database_name && row.freshness === 'offline' ? `${row.database_name}.${row.view_name}` : row.view_name }}</code>
                <div class="sub-line">
                  <el-tag :type="row.publish_status === 'published' ? 'success' : 'warning'" size="small">
                    {{ row.publish_status === 'published' ? `已发布 v${row.version}` : '草稿' }}
                  </el-tag>
                  <span v-if="row.last_publish_time" class="pub-time">{{ row.last_publish_time }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="210" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openPreview(row)">预览</el-button>
                <el-button v-if="isAdmin" link type="success" :loading="publishingCode === row.code" @click="onPublish(row)">
                  {{ row.publish_status === 'published' ? '重新发布' : '发布' }}
                </el-button>
                <el-button v-if="isAdmin" link type="primary" @click="openMetricDialog(row)">编辑</el-button>
                <el-button v-if="isAdmin" link type="danger" @click="onDeleteMetric(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- Tab 2: 术语同义词 -->
        <el-tab-pane label="业务术语同义词（SQLBot 对齐）" name="terms">
          <div class="tab-bar">
            <span class="muted">问数时自动匹配同义词并注入标准口径约束，避免“GMV”默认口径歧义。</span>
            <el-button v-if="isAdmin" type="primary" size="small" @click="openTermDialog()">新增术语</el-button>
          </div>
          <el-table :data="terms" stripe border size="small">
            <el-table-column prop="term" label="标准术语" width="130" />
            <el-table-column label="同义词" min-width="240">
              <template #default="{ row }">
                <el-tag v-for="w in splitWords(row.synonyms)" :key="w" size="small" effect="plain" style="margin: 2px 4px 2px 0">
                  {{ w }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="映射指标" width="140">
              <template #default="{ row }">
                <code v-if="row.metric_code" class="view-code">{{ row.metric_code }}</code>
                <span v-else class="muted">维度/过滤值</span>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="口径解释" min-width="260" show-overflow-tooltip />
            <el-table-column v-if="isAdmin" label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openTermDialog(row)">编辑</el-button>
                <el-button link type="danger" @click="onDeleteTerm(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- Tab 3: SQL 示例 -->
        <el-tab-pane label="SQL 示例库（Few-shot）" name="examples">
          <div class="tab-bar">
            <span class="muted">已审核的典型问题与参考 SQL，在 Data Agent 意图解析时按相关性召回。</span>
            <el-button v-if="isAdmin" type="primary" size="small" @click="openExampleDialog()">新增示例</el-button>
          </div>
          <el-table :data="examples" stripe border size="small">
            <el-table-column prop="question" label="典型业务问题" min-width="200" />
            <el-table-column label="指标" width="130">
              <template #default="{ row }"><code class="view-code">{{ row.metric_code }}</code></template>
            </el-table-column>
            <el-table-column label="已审核参考 SQL" min-width="340">
              <template #default="{ row }"><code class="sql-inline">{{ row.sql_text }}</code></template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="180" show-overflow-tooltip />
            <el-table-column v-if="isAdmin" label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openExampleDialog(row)">编辑</el-button>
                <el-button link type="danger" @click="onDeleteExample(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- Tab 4: 权限策略 -->
        <el-tab-pane label="行级与指标权限策略" name="policies">
          <div class="tab-bar">
            <div>
              <el-tag type="primary" effect="plain">
                我的当前策略：{{ myPolicy ? `${myPolicy.scope_name}（门店：${myPolicy.all_stores ? '全部' : (myPolicy.store_ids || []).join(',')}）` : '未授权（禁止问数）' }}
              </el-tag>
            </div>
            <el-button v-if="isAdmin" type="primary" size="small" @click="openPolicyDialog()">新增策略</el-button>
          </div>
          <el-alert
            v-if="!isAdmin"
            type="info"
            :closable="false"
            title="行级权限由服务端按登录账号自动注入 SQL，仅管理员可调整策略。"
            style="margin-bottom: 12px"
          />
          <el-table v-if="isAdmin" :data="policies" stripe border size="small">
            <el-table-column prop="scope_name" label="策略名称" min-width="180" />
            <el-table-column label="生效对象" width="150">
              <template #default="{ row }">
                <el-tag v-if="row.user_id" size="small" type="warning">用户: {{ row.username }}</el-tag>
                <el-tag v-else size="small" type="info">角色: {{ row.role }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="行级门店范围 (store_id)" min-width="160">
              <template #default="{ row }">
                <el-tag v-if="(row.store_ids || []).includes('*')" type="success" size="small">全部门店 (*)</el-tag>
                <span v-else>{{ (row.store_ids || []).map(s => `门店#${s}`).join('、') || '无门店' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="允许查询指标" min-width="220">
              <template #default="{ row }">
                <el-tag v-if="(row.allowed_metrics || []).includes('*')" type="success" size="small">全部已发布指标 (*)</el-tag>
                <template v-else>
                  <el-tag v-for="mc in (row.allowed_metrics || [])" :key="mc" size="small" effect="plain" style="margin: 2px 4px 2px 0">{{ mc }}</el-tag>
                </template>
              </template>
            </el-table-column>
            <el-table-column prop="max_rows" label="LIMIT上限" width="100" />
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openPolicyDialog(row)">编辑</el-button>
                <el-button link type="danger" @click="onDeletePolicy(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- Tab 5: 白名单探索表（Channel B 长尾探索） -->
        <el-tab-pane :label="`白名单探索表 (${whitelistTables.length})`" name="tables">
          <div class="tab-bar">
            <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap">
              <el-button v-if="isAdmin" type="primary" size="small" :loading="syncingTables" @click="onSyncTables">
                从 Doris 同步表结构
              </el-button>
              <el-input v-model="recallQuery" size="small" placeholder="测试混合索引召回（如：各快递公司发货单量）" style="width: 300px" clearable @keyup.enter="onTestRecall" />
              <el-button size="small" :loading="testingRecall" @click="onTestRecall">测试混合召回</el-button>
            </div>
            <el-tag size="small" type="warning" effect="plain">强约束：仅允许查「已启用白名单 + 有表注释」的表，先生成 JSON 再多方言编译</el-tag>
          </div>

          <el-alert v-if="recallResult" type="info" :closable="true" style="margin-bottom: 12px" @close="recallResult = null">
            <template #title>
              混合召回结果（{{ recallResult.retrieval_mode }} · 索引共 {{ recallResult.total_indexed }} 表 / 合格 {{ recallResult.eligible_count }} 表 / 返回 Top-{{ recallResult.candidates?.length || 0 }}）
            </template>
            <div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:4px">
              <el-tag v-for="c in (recallResult.candidates || [])" :key="c.table_name" type="success" size="small">
                {{ c.table_name }} ({{ c.display_name }}) · 混合 {{ c.hybrid_score }} (词 {{ c.keyword_score }} / 向量 {{ c.vector_score }})
              </el-tag>
              <el-tag v-for="f in (recallResult.filtered_out || [])" :key="f.table_name" type="danger" size="small" effect="plain">
                过滤: {{ f.table_name }} - {{ f.reason }}
              </el-tag>
            </div>
          </el-alert>

          <el-table :data="whitelistTables" stripe border size="small">
            <el-table-column label="表名 / 业务名" min-width="190">
              <template #default="{ row }">
                <div><strong>{{ row.display_name || row.table_name }}</strong></div>
                <div class="sub-line"><code>{{ row.table_name }}</code> · {{ row.datasource_type }} · {{ row.domain }}</div>
              </template>
            </el-table-column>
            <el-table-column label="注释门禁" width="110">
              <template #default="{ row }">
                <el-tag :type="row.has_comment ? 'success' : 'danger'" size="small">
                  {{ row.has_comment ? '有注释 · 放行' : '缺注释 · 拦截' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="effective_comment" label="生效表注释（人工优先于原生）" min-width="260" show-overflow-tooltip />
            <el-table-column label="字段 / 隔离列" width="160">
              <template #default="{ row }">
                <div>{{ row.commented_column_count }}/{{ row.enabled_column_count }} 列有注释</div>
                <div class="sub-line">行隔离: <code>{{ row.row_scope_col || '无(仅全门店)' }}</code></div>
              </template>
            </el-table-column>
            <el-table-column label="允许角色" width="120">
              <template #default="{ row }">
                <el-tag v-for="r in (row.allowed_roles || [])" :key="r" size="small" effect="plain" style="margin-right:4px">{{ r }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="白名单" width="85">
              <template #default="{ row }">
                <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '已启用' : '已禁用' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column v-if="isAdmin" label="操作" width="110" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openTableDialog(row)">编辑注释</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
        <el-divider content-position="left">表关系白名单（仅此处登记的关系允许多表 JOIN）</el-divider>
        <div class="tab-bar">
          <span class="sub-line">长尾探索与通道 A 的表召回均只沿这些关系做 1 跳扩展，单次最多关联 4 张表。</span>
          <el-button v-if="isAdmin" type="primary" size="small" @click="openRelationDialog()">新增关联关系</el-button>
        </div>
        <el-table :data="relations" stripe border size="small">
          <el-table-column label="左表.字段" min-width="240">
            <template #default="{ row }"><code>{{ row.left_table }}.{{ row.left_col }}</code></template>
          </el-table-column>
          <el-table-column label="右表.字段" min-width="240">
            <template #default="{ row }"><code>{{ row.right_table }}.{{ row.right_col }}</code></template>
          </el-table-column>
          <el-table-column prop="join_type" label="JOIN" width="90" />
          <el-table-column prop="description" label="业务含义" min-width="260" show-overflow-tooltip />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '启用' : '停用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="isAdmin" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openRelationDialog(row)">编辑</el-button>
              <el-button link type="danger" @click="onDeleteRelation(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tabs>
    </el-card>

    <!-- 表关系编辑弹窗 -->
    <el-dialog v-model="relDlg.visible" :title="relDlg.id ? '编辑表关联关系' : '新增表关联关系'" width="620px" destroy-on-close>
      <el-form :model="relDlg.form" label-width="110px" size="small">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="左表">
              <el-select v-model="relDlg.form.left_table" filterable style="width:100%">
                <el-option v-for="t in whitelistTables" :key="t.table_name" :label="t.table_name" :value="t.table_name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="左表字段">
              <el-input v-model="relDlg.form.left_col" placeholder="如 order_item_id" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="右表">
              <el-select v-model="relDlg.form.right_table" filterable style="width:100%">
                <el-option v-for="t in whitelistTables" :key="t.table_name" :label="t.table_name" :value="t.table_name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="右表字段">
              <el-input v-model="relDlg.form.right_col" placeholder="如 order_item_id" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="JOIN 类型">
              <el-select v-model="relDlg.form.join_type" style="width:100%">
                <el-option label="LEFT JOIN" value="LEFT" />
                <el-option label="INNER JOIN" value="INNER" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="启用">
              <el-switch v-model="relDlg.form.enabled" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="业务含义">
          <el-input v-model="relDlg.form.description" placeholder="如：一笔订单明细可对应多条退款记录" />
        </el-form-item>
        <el-alert type="warning" :closable="false" show-icon title="请确认两侧字段类型一致（如 bigint 对 bigint）；类型不一致的键不要登记，否则会产生错误关联。" />
      </el-form>
      <template #footer>
        <el-button @click="relDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitRelation">保存</el-button>
      </template>
    </el-dialog>

    <!-- 指标预览抽屉（兼容实时 Doris 与离线 Hive/MySQL） -->
    <el-drawer v-model="preview.visible" :title="`${preview.metric?.freshness === 'offline' ? '离线' : '实时'}指标预览 · ${preview.metric?.name || ''}`" size="58%" destroy-on-close>
      <div v-if="preview.loading" class="muted">正在查询指标产出对象...</div>
      <template v-else-if="preview.data">
        <el-alert type="info" :closable="false" style="margin-bottom: 14px">
          <template #title>
            标准口径原文（v{{ preview.metric?.version }} · {{ (preview.metric?.engine || 'doris').toUpperCase() }} · {{ preview.metric?.materialize_type === 'table' ? '物化表' : '视图' }}）
          </template>
          {{ preview.metric?.formula_note }}
        </el-alert>
        <div class="preview-kpis">
          <div class="pk">
            <span>汇总值</span>
            <strong>{{ preview.data.summary?.total_value ?? '-' }} {{ preview.metric?.unit }}</strong>
          </div>
          <div class="pk">
            <span>数据时间跨度</span>
            <strong>{{ preview.data.summary?.min_dt || '-' }} ~ {{ preview.data.summary?.max_dt || '-' }}</strong>
          </div>
          <div class="pk">
            <span>分组行数</span>
            <strong>{{ preview.data.summary?.rows_cnt ?? 0 }}</strong>
          </div>
        </div>
        <template v-if="preview.data.by_channel?.length">
          <h4>按渠道分布</h4>
          <el-table :data="preview.data.by_channel" size="small" border style="margin-bottom: 16px">
            <el-table-column prop="channel" label="渠道" />
            <el-table-column prop="value" :label="`${preview.metric?.name} (${preview.metric?.unit || ''})`" />
          </el-table>
        </template>
        <template v-if="preview.data.sample_rows?.length">
          <h4>样例明细（前 {{ preview.data.sample_rows.length }} 行）</h4>
          <el-table :data="preview.data.sample_rows" size="small" border max-height="240" style="margin-bottom: 16px">
            <el-table-column
              v-for="col in Object.keys(preview.data.sample_rows[0] || {})"
              :key="col"
              :prop="col"
              :label="col"
              min-width="110"
              show-overflow-tooltip
            />
          </el-table>
        </template>
        <h4>指标定义 SQL（{{ preview.metric?.view_name }}）</h4>
        <pre class="sql-dark">{{ preview.metric?.view_sql }}</pre>
      </template>
    </el-drawer>

    <!-- 编辑指标弹窗 -->
    <el-dialog v-model="metricDlg.visible" :title="metricDlg.id ? '编辑指标口径' : '新建指标口径'" width="820px" top="4vh" destroy-on-close>
      <el-form :model="metricDlg.form" label-width="110px" size="small">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="时效类型" required>
              <el-radio-group v-model="metricDlg.form.freshness" @change="onFreshnessChange">
                <el-radio-button value="realtime">实时 (Doris)</el-radio-button>
                <el-radio-button value="offline">离线 (Hive / MySQL)</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="调度周期">
              <el-select v-model="metricDlg.form.schedule_cycle" style="width:100%">
                <el-option v-if="metricDlg.form.freshness === 'realtime'" label="实时 (realtime)" value="realtime" />
                <el-option label="每日 T+1" value="T+1" />
                <el-option label="小时级 (hourly)" value="hourly" />
                <el-option label="按需手动" value="manual" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row v-if="metricDlg.form.freshness === 'offline'" :gutter="12">
          <el-col :span="8">
            <el-form-item label="离线数据源" required>
              <el-select v-model="metricDlg.form.source_id" style="width:100%" placeholder="选择 Hive/MySQL" @change="onMetricSourceChange">
                <el-option v-for="s in offlineSources" :key="s.id" :label="`${s.name} (${s.engine})`" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="目标库名">
              <el-select v-model="metricDlg.form.database_name" filterable allow-create style="width:100%" placeholder="如 ods / ecommerce">
                <el-option v-for="db in metricDbOptions" :key="db" :label="db" :value="db" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="产出形式">
              <el-select v-model="metricDlg.form.materialize_type" style="width:100%">
                <el-option label="逻辑视图 (VIEW)" value="view" />
                <el-option label="物化汇总表 (TABLE)" value="table" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="指标编码" required>
              <el-input v-model="metricDlg.form.code" :disabled="!!metricDlg.id" placeholder="如 gmv_offline_daily" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="中文名称" required>
              <el-input v-model="metricDlg.form.name" placeholder="如 离线日成交额" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="业务域">
              <el-select
                v-model="metricDlg.form.domain"
                filterable
                clearable
                placeholder="请选择业务域"
                style="width: 100%"
              >
                <el-option v-for="d in metricFormDomainOptions" :key="d" :label="d" :value="d" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="指标类型">
              <el-select v-model="metricDlg.form.metric_type" style="width: 100%">
                <el-option label="汇总指标 (SUM)" value="atomic" />
                <el-option label="复合比率 (加权)" value="ratio" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="单位">
              <el-input v-model="metricDlg.form.unit" placeholder="元 / % / 单" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="24">
            <el-form-item label="口径标签">
              <el-select
                v-model="metricDlg.form.caliber_tags"
                multiple
                filterable
                allow-create
                default-first-option
                clearable
                placeholder="可多选，也可输入自定义标签，如 已扣除退款、含税"
                style="width: 100%"
              >
                <el-option v-for="t in caliberOptions" :key="t" :label="t" :value="t" />
              </el-select>
              <div class="form-tip">按业务域给出常用预设（当前：{{ metricDlg.form.domain || '未填业务域' }}），标签用于问数展示与口径提示，不参与 SQL 生成。</div>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="metricDlg.form.freshness === 'offline' ? '产出视图 / 表名' : 'Doris 视图名'">
          <el-input v-model="metricDlg.form.view_name" :placeholder="metricDlg.form.freshness === 'offline' ? 'ads_offline_metric_<code>' : 'ads_metric_<code>'" />
        </el-form-item>
        <el-form-item label="标准口径原文" required>
          <el-input v-model="metricDlg.form.formula_note" type="textarea" :rows="3" placeholder="问数回答与指标文档将引用该口径说明" />
        </el-form-item>
        <el-form-item label="指标 SELECT SQL" required>
          <div class="sql-editor-box">
            <div class="sql-editor-bar">
              <div class="sql-bar-left">
                <span class="sql-engine-pill">{{ sqlEngineLabel }}</span>
                <span v-if="metricDlg.form.database_name" class="sql-db-pill">{{ metricDlg.form.database_name }}</span>
                <span class="sql-lines-pill">{{ sqlLineCount }} 行</span>
              </div>
              <div class="sql-bar-actions">
                <el-button size="small" plain :loading="sqlCheck.loading" @click="onValidateMetricSql">语法校验</el-button>
                <el-button size="small" type="primary" :loading="sqlDryRun.loading" @click="onDryRunMetricSql">试跑 (前10行)</el-button>
                <el-button size="small" text class="sql-copy-btn" @click="onCopyMetricSql">复制</el-button>
              </div>
            </div>
            <div class="sql-editor-body">
              <div class="sql-gutter" aria-hidden="true">
                <div v-for="n in sqlLineCount" :key="n">{{ n }}</div>
              </div>
              <textarea
                v-model="metricDlg.form.view_sql"
                class="sql-textarea"
                spellcheck="false"
                placeholder="请输入只读 SELECT / WITH 查询，建议输出时间列 AS dt 与主指标列 AS metric_value"
                @keydown="onSqlKeydown"
              />
            </div>
          </div>

          <div v-if="sqlCheck.status" :class="['sql-feedback', sqlCheck.status === 'ok' ? 'is-ok' : 'is-err']">
            <div class="fb-head">
              <strong>{{ sqlCheck.status === 'ok' ? '✓ 校验通过' : '✕ 校验未通过' }}</strong>
              <span>{{ sqlCheck.message }}</span>
              <span v-if="sqlCheck.elapsedMs != null" class="fb-time">{{ sqlCheck.elapsedMs }} ms</span>
            </div>
            <ul v-if="sqlCheck.warnings.length" class="fb-warns">
              <li v-for="(w, i) in sqlCheck.warnings" :key="i">规范提示：{{ w }}</li>
            </ul>
          </div>

          <div v-if="sqlDryRun.error" class="sql-feedback is-err">
            <div class="fb-head">
              <strong>✕ 试跑失败</strong>
              <span>{{ sqlDryRun.error }}</span>
            </div>
          </div>

          <div v-if="sqlDryRun.rows.length || sqlDryRun.ran" class="sql-dryrun-box">
            <div class="dryrun-head">
              <span>试跑结果：返回 <b>{{ sqlDryRun.rowCount }}</b> 行 · <b>{{ sqlDryRun.columns.length }}</b> 列（{{ sqlDryRun.elapsedMs }} ms）</span>
              <el-button link size="small" @click="resetSqlPanels">收起</el-button>
            </div>
            <el-table
              v-if="sqlDryRun.columns.length"
              :data="sqlDryRun.rows"
              border
              stripe
              size="small"
              max-height="210"
              style="width: 100%"
            >
              <el-table-column
                v-for="col in sqlDryRun.columns"
                :key="col"
                :prop="col"
                :label="col"
                min-width="110"
                show-overflow-tooltip
              />
            </el-table>
            <div v-else class="dryrun-empty">查询成功，但返回 0 行数据。</div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="metricDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitMetric">保存</el-button>
      </template>
    </el-dialog>

    <!-- 术语弹窗 -->
    <el-dialog v-model="termDlg.visible" :title="termDlg.id ? '编辑术语' : '新增术语'" width="520px" destroy-on-close>
      <el-form :model="termDlg.form" label-width="96px" size="small">
        <el-form-item label="标准术语" required><el-input v-model="termDlg.form.term" /></el-form-item>
        <el-form-item label="同义词"><el-input v-model="termDlg.form.synonyms" placeholder="英文逗号分隔，如 成交额,销售额" /></el-form-item>
        <el-form-item label="映射指标">
          <el-select v-model="termDlg.form.metric_code" clearable style="width: 100%" placeholder="可选，留空表示维度/过滤值">
            <el-option v-for="m in metrics" :key="m.code" :label="`${m.name} (${m.code})`" :value="m.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="口径解释"><el-input v-model="termDlg.form.description" type="textarea" :rows="3" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="termDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitTerm">保存</el-button>
      </template>
    </el-dialog>

    <!-- SQL 示例弹窗 -->
    <el-dialog v-model="exampleDlg.visible" :title="exampleDlg.id ? '编辑 SQL 示例' : '新增 SQL 示例'" width="620px" destroy-on-close>
      <el-form :model="exampleDlg.form" label-width="96px" size="small">
        <el-form-item label="典型问题" required><el-input v-model="exampleDlg.form.question" /></el-form-item>
        <el-form-item label="指标编码" required>
          <el-select v-model="exampleDlg.form.metric_code" style="width: 100%">
            <el-option v-for="m in metrics" :key="m.code" :label="`${m.name} (${m.code})`" :value="m.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="参考 SQL" required><el-input v-model="exampleDlg.form.sql_text" type="textarea" :rows="4" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="exampleDlg.form.description" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="exampleDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitExample">保存</el-button>
      </template>
    </el-dialog>

    <!-- 权限策略弹窗 -->
    <el-dialog v-model="policyDlg.visible" :title="policyDlg.id ? '编辑权限策略' : '新增权限策略'" width="560px" destroy-on-close>
      <el-form :model="policyDlg.form" label-width="110px" size="small">
        <el-form-item label="策略名称" required><el-input v-model="policyDlg.form.scope_name" /></el-form-item>
        <el-form-item label="绑定用户">
          <el-select v-model="policyDlg.form.user_id" clearable style="width: 100%" placeholder="留空则按角色生效">
            <el-option v-for="u in users" :key="u.id" :label="`${u.username} (${u.nickname || u.role})`" :value="u.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="绑定角色">
          <el-select v-model="policyDlg.form.role" clearable style="width: 100%">
            <el-option label="admin" value="admin" />
            <el-option label="analyst" value="analyst" />
            <el-option label="user" value="user" />
          </el-select>
        </el-form-item>
        <el-form-item label="门店范围">
          <el-input v-model="policyDlg.form.store_ids_str" placeholder="填 * 表示全部门店，或逗号分隔如 1,2" />
        </el-form-item>
        <el-form-item label="允许指标">
          <el-input v-model="policyDlg.form.allowed_metrics_str" placeholder="填 * 表示全部指标，或逗号分隔如 gmv_net,order_cnt" />
        </el-form-item>
        <el-form-item label="LIMIT 上限">
          <el-input-number v-model="policyDlg.form.max_rows" :min="10" :max="5000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="policyDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitPolicy">保存</el-button>
      </template>
    </el-dialog>

    <!-- 编辑白名单探索表弹窗 -->
    <el-dialog v-model="tableDlg.visible" title="编辑白名单探索表与注释" width="760px" destroy-on-close>
      <el-form :model="tableDlg.form" label-width="110px" size="small">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="物理表名">
              <el-input v-model="tableDlg.form.table_name" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="业务中文名">
              <el-input v-model="tableDlg.form.display_name" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="SQL 方言">
              <el-select v-model="tableDlg.form.datasource_type" style="width:100%">
                <el-option v-for="d in supportedDialects" :key="d" :label="d" :value="d" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="行权限隔离列">
              <el-input v-model="tableDlg.form.row_scope_col" placeholder="如 store_id，留空仅全门店" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="默认时间列">
              <el-input v-model="tableDlg.form.time_col" placeholder="如 order_time" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="允许角色">
              <el-input v-model="tableDlg.form.allowed_roles_str" placeholder="逗号分隔，如 admin,analyst" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="白名单开关">
              <el-switch v-model="tableDlg.form.enabled" active-text="允许长尾探索" inactive-text="禁用" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="人工表注释">
          <el-input v-model="tableDlg.form.custom_comment" type="textarea" :rows="2" placeholder="无注释的表会被注释门禁拦截" />
        </el-form-item>
        <el-form-item label="字段注释清单">
          <el-table :data="tableDlg.form.columns" size="small" border max-height="240" style="width:100%">
            <el-table-column prop="name" label="字段名" width="140" />
            <el-table-column prop="type" label="类型" width="90" />
            <el-table-column label="业务注释" min-width="220">
              <template #default="{ row }">
                <el-input v-model="row.custom_comment" size="small" placeholder="补充中文业务含义" />
              </template>
            </el-table-column>
            <el-table-column label="启用" width="70">
              <template #default="{ row }">
                <el-switch v-model="row.enabled" size="small" />
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="tableDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitTable">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useDomainOptions } from '@/utils/domainStore'
import { useUserStore } from '@/stores/user'
import {
  listMetrics, saveMetric, deleteMetric, publishMetric, publishAllMetrics, previewMetric,
  validateMetricSql, dryRunMetricSql,
  listMetricTerms, saveMetricTerm, deleteMetricTerm,
  listMetricExamples, saveMetricExample, deleteMetricExample,
  listAskPolicies, saveAskPolicy, deleteAskPolicy,
  listWhitelistTables, syncWhitelistTables, saveWhitelistTable, testRetrieveTables,
  listTableRelations, saveTableRelation, deleteTableRelation,
  listDataSources, listDevDatabases,
} from '@/api'

const userStore = useUserStore()
const isAdmin = computed(() => userStore.user?.role === 'admin')

const activeTab = ref('metrics')
const metrics = ref([])
const terms = ref([])
const examples = ref([])
const policies = ref([])
const users = ref([])
const myPolicy = ref(null)
const whitelistTables = ref([])
const relations = ref([])
const relDlg = reactive({
  visible: false,
  id: null,
  form: { left_table: '', left_col: '', right_table: '', right_col: '', join_type: 'LEFT', description: '', enabled: true },
})
const supportedDialects = ref(['doris', 'mysql', 'postgres', 'clickhouse', 'duckdb'])
const syncingTables = ref(false)
const recallQuery = ref('')
const testingRecall = ref(false)
const recallResult = ref(null)
const tableDlg = reactive({
  visible: false,
  id: null,
  form: {
    table_name: '', display_name: '', datasource_type: 'doris', database_name: 'dw_ecommerce',
    domain: '电商交易', table_comment: '', custom_comment: '', row_scope_col: '', time_col: '',
    allowed_roles_str: 'admin', enabled: true, columns: [],
  },
})

const { domainList, domainNames, ensureDomains, mergeWithExisting } = useDomainOptions()
const metricKw = ref('')
const freshnessFilter = ref('')
const domainFilter = ref('')
const domainOptions = computed(() => mergeWithExisting(metrics.value.map(m => m.domain)))
const metricFormDomainOptions = computed(() => {
  const cur = (metricDlg.form.domain || '').trim()
  return cur && !domainNames.value.includes(cur) ? [cur, ...domainNames.value] : domainNames.value
})
const publishingAll = ref(false)
const publishingCode = ref('')
const allDataSources = ref([])
const metricDbOptions = ref([])

const offlineSources = computed(() =>
  allDataSources.value.filter(s => ['hive', 'mysql', 'mariadb'].includes((s.engine || '').toLowerCase()))
)
const realtimeCount = computed(() => metrics.value.filter(m => (m.freshness || 'realtime') !== 'offline').length)
const offlineCount = computed(() => metrics.value.filter(m => m.freshness === 'offline').length)
const publishedCount = computed(() => metrics.value.filter(m => m.publish_status === 'published').length)
const filteredMetrics = computed(() => {
  const kw = metricKw.value.trim().toLowerCase()
  return metrics.value.filter(m => {
    const f = m.freshness || 'realtime'
    if (freshnessFilter.value && f !== freshnessFilter.value) return false
    if (domainFilter.value && m.domain !== domainFilter.value) return false
    if (!kw) return true
    return (m.name || '').toLowerCase().includes(kw) || (m.code || '').toLowerCase().includes(kw) || (m.formula_note || '').toLowerCase().includes(kw)
  })
})

const splitWords = (s) => (s || '').split(',').map(x => x.trim()).filter(Boolean)
// 口径标签预设：优先从系统管理「业务域管理」配置的 caliber_presets 读取，同时合并其它域常用项
const caliberOptions = computed(() => {
  const domain = (metricDlg.form.domain || '').trim()
  const matched = domainList.value.find(d => d.name === domain)
  const preset = matched?.caliber_presets || []
  const others = domainList.value
    .filter(d => d.name !== domain)
    .flatMap(d => d.caliber_presets || [])
  return [...new Set([...preset, ...others, ...(metricDlg.form.caliber_tags || [])])]
})

const loadAll = async () => {
  ensureDomains()
  const [mRes, tRes, eRes, pRes, wlRes, dsRes] = await Promise.all([
    listMetrics(),
    listMetricTerms(),
    listMetricExamples(),
    listAskPolicies(),
    listWhitelistTables(),
    listDataSources().catch(() => ({ data: [] })),
  ])
  const relRes = await listTableRelations().catch(() => ({ data: [] }))
  relations.value = relRes.data || []
  metrics.value = mRes.data || []
  terms.value = tRes.data || []
  examples.value = eRes.data || []
  policies.value = pRes.data?.items || []
  users.value = pRes.data?.users || []
  myPolicy.value = pRes.data?.my_policy || null
  whitelistTables.value = wlRes.data?.items || []
  allDataSources.value = dsRes.data || []
  if (wlRes.data?.dialects?.length) supportedDialects.value = wlRes.data.dialects
}

const onSyncTables = async () => {
  syncingTables.value = true
  try {
    const res = await syncWhitelistTables()
    ElMessage.success(res.message || '同步完成')
    await loadAll()
  } finally {
    syncingTables.value = false
  }
}

const onTestRecall = async () => {
  if (!recallQuery.value.trim()) return ElMessage.warning('请输入测试问题')
  testingRecall.value = true
  try {
    const res = await testRetrieveTables({ question: recallQuery.value.trim(), top_k: 3 })
    recallResult.value = res.data
  } finally {
    testingRecall.value = false
  }
}

const openTableDialog = (row) => {
  tableDlg.id = row.id
  tableDlg.form = {
    table_name: row.table_name,
    display_name: row.display_name || row.table_name,
    datasource_type: row.datasource_type || 'doris',
    database_name: row.database_name || 'dw_ecommerce',
    domain: row.domain || '电商交易',
    table_comment: row.table_comment || '',
    custom_comment: row.custom_comment || '',
    row_scope_col: row.row_scope_col || '',
    time_col: row.time_col || '',
    allowed_roles_str: (row.allowed_roles || ['admin']).join(','),
    enabled: !!row.enabled,
    columns: (row.columns || []).map(c => ({ ...c })),
  }
  tableDlg.visible = true
}

const submitTable = async () => {
  const f = tableDlg.form
  await saveWhitelistTable({
    ...f,
    allowed_roles: f.allowed_roles_str.split(',').map(x => x.trim()).filter(Boolean),
  }, tableDlg.id)
  ElMessage.success('已保存白名单探索表配置')
  tableDlg.visible = false
  await loadAll()
}

const onPublish = async (row) => {
  publishingCode.value = row.code
  try {
    const res = await publishMetric(row.code)
    ElMessage.success(res.message || `已发布 ${row.view_name}`)
    await loadAll()
  } finally {
    publishingCode.value = ''
  }
}

const onPublishAll = async () => {
  publishingAll.value = true
  try {
    const res = await publishAllMetrics()
    ElMessage.success(res.message || '批量发布完成')
    await loadAll()
  } finally {
    publishingAll.value = false
  }
}

// 实时预览
const preview = reactive({ visible: false, loading: false, metric: null, data: null })
const openPreview = async (row) => {
  preview.visible = true
  preview.loading = true
  preview.metric = row
  preview.data = null
  try {
    const res = await previewMetric(row.code)
    preview.data = res.data
  } catch (e) {
    const where = row.freshness === 'offline' ? `${(row.engine || 'hive').toUpperCase()} 的 ${row.database_name || ''}.${row.view_name}` : `Doris 视图 ${row.view_name}`
    const hint = row.publish_status === 'published' ? '' : '（该指标尚未发布，请先点击「发布」）'
    ElMessage.error({ message: `预览失败：${where} 不存在或查询出错${hint}。${e?.message ? ' ' + e.message : ''}`, duration: 6000 })
  } finally {
    preview.loading = false
  }
}

// 指标弹窗
const metricDlg = reactive({ visible: false, id: null, form: {} })
const loadMetricDbs = async (sourceId) => {
  if (!sourceId) { metricDbOptions.value = []; return }
  try {
    const res = await listDevDatabases({ source_id: sourceId })
    metricDbOptions.value = res.data || []
  } catch {
    metricDbOptions.value = []
  }
}
const onFreshnessChange = (val) => {
  if (val === 'offline') {
    metricDlg.form.schedule_cycle = 'T+1'
    metricDlg.form.materialize_type = metricDlg.form.materialize_type || 'table'
    if (!metricDlg.form.source_id && offlineSources.value.length) {
      metricDlg.form.source_id = offlineSources.value[0].id
      onMetricSourceChange(metricDlg.form.source_id)
    }
    if (!metricDlg.id && (!metricDlg.form.view_name || metricDlg.form.view_name === 'ads_metric_')) {
      metricDlg.form.view_name = 'ads_offline_metric_'
    }
  } else {
    metricDlg.form.engine = 'doris'
    metricDlg.form.source_id = null
    metricDlg.form.database_name = 'dw_ecommerce'
    metricDlg.form.materialize_type = 'view'
    metricDlg.form.schedule_cycle = 'realtime'
    if (!metricDlg.id && (!metricDlg.form.view_name || metricDlg.form.view_name === 'ads_offline_metric_')) {
      metricDlg.form.view_name = 'ads_metric_'
    }
  }
}
const onMetricSourceChange = async (sid) => {
  const s = offlineSources.value.find(x => x.id === sid)
  if (s) {
    metricDlg.form.engine = (s.engine || 'hive').toLowerCase()
    metricDlg.form.database_name = s.database_name || (metricDlg.form.engine === 'hive' ? 'ods' : '')
    await loadMetricDbs(sid)
  }
}
const openMetricDialog = async (row = null) => {
  resetSqlPanels()
  metricDlg.id = row?.id || null
  metricDlg.form = row
    ? {
        ...row,
        freshness: row.freshness || 'realtime',
        engine: row.engine || 'doris',
        materialize_type: row.materialize_type || 'view',
        schedule_cycle: row.schedule_cycle || 'realtime',
      }
    : {
        code: '', name: '', domain: '电商交易', metric_type: 'atomic', unit: '元',
        caliber_tags: ['已扣除退款'], view_name: 'ads_metric_',
        freshness: 'realtime', engine: 'doris', source_id: null, database_name: 'dw_ecommerce',
        materialize_type: 'view', schedule_cycle: 'realtime',
        formula_note: '',
        view_sql: 'SELECT DATE(pay_time) AS dt, store_id, category_id, channel, SUM(pay_amount) AS metric_value FROM dwd_order_item_rt GROUP BY DATE(pay_time), store_id, category_id, channel',
      }
  if (metricDlg.form.source_id) await loadMetricDbs(metricDlg.form.source_id)
  metricDlg.visible = true
}
const submitMetric = async () => {
  await saveMetric(metricDlg.form, metricDlg.id)
  ElMessage.success('已保存指标')
  metricDlg.visible = false
  await loadAll()
}

const sqlCheck = reactive({ loading: false, status: '', message: '', elapsedMs: null, warnings: [] })
const sqlDryRun = reactive({ loading: false, ran: false, error: '', columns: [], rows: [], rowCount: 0, elapsedMs: 0 })
const resetSqlPanels = () => {
  sqlCheck.status = ''
  sqlCheck.message = ''
  sqlCheck.elapsedMs = null
  sqlCheck.warnings = []
  sqlDryRun.ran = false
  sqlDryRun.error = ''
  sqlDryRun.columns = []
  sqlDryRun.rows = []
  sqlDryRun.rowCount = 0
  sqlDryRun.elapsedMs = 0
}
const sqlEngineLabel = computed(() => {
  if (metricDlg.form.freshness === 'offline') {
    return `${(metricDlg.form.engine || 'hive').toUpperCase()} SQL`
  }
  return 'DORIS SQL'
})
const sqlLineCount = computed(() => Math.max(6, ((metricDlg.form.view_sql || '').split('\n').length)))
const buildSqlPayload = () => ({
  freshness: metricDlg.form.freshness || 'realtime',
  engine: metricDlg.form.engine || 'doris',
  source_id: metricDlg.form.source_id || null,
  database_name: metricDlg.form.database_name || '',
  metric_type: metricDlg.form.metric_type || 'atomic',
  view_sql: metricDlg.form.view_sql || '',
  limit: 10,
})
const onValidateMetricSql = async () => {
  sqlCheck.loading = true
  sqlCheck.status = ''
  sqlCheck.warnings = []
  try {
    const res = await validateMetricSql(buildSqlPayload())
    const d = res?.data || {}
    sqlCheck.status = 'ok'
    sqlCheck.message = d.message || '语法校验通过'
    sqlCheck.elapsedMs = d.elapsed_ms ?? null
    sqlCheck.warnings = d.warnings || []
  } catch (e) {
    sqlCheck.status = 'err'
    sqlCheck.message = e?.message || '语法校验失败'
    sqlCheck.elapsedMs = null
  } finally {
    sqlCheck.loading = false
  }
}
const onDryRunMetricSql = async () => {
  sqlDryRun.loading = true
  sqlDryRun.error = ''
  try {
    const res = await dryRunMetricSql(buildSqlPayload())
    const d = res?.data || {}
    sqlDryRun.ran = true
    sqlDryRun.columns = d.columns || []
    sqlDryRun.rows = d.rows || []
    sqlDryRun.rowCount = d.row_count ?? sqlDryRun.rows.length
    sqlDryRun.elapsedMs = d.elapsed_ms ?? 0
    if (d.warnings?.length && !sqlCheck.status) {
      sqlCheck.status = 'ok'
      sqlCheck.message = `${(d.engine || '').toUpperCase()} 试跑通过`
      sqlCheck.elapsedMs = d.elapsed_ms ?? null
      sqlCheck.warnings = d.warnings
    }
  } catch (e) {
    sqlDryRun.ran = false
    sqlDryRun.rows = []
    sqlDryRun.columns = []
    sqlDryRun.error = e?.message || '试跑失败'
  } finally {
    sqlDryRun.loading = false
  }
}
const onCopyMetricSql = async () => {
  try {
    await navigator.clipboard.writeText(metricDlg.form.view_sql || '')
    ElMessage.success('已复制 SQL')
  } catch {
    ElMessage.warning('复制失败，请手动选中复制')
  }
}
const onSqlKeydown = (e) => {
  if (e.key === 'Tab') {
    e.preventDefault()
    const el = e.target
    const s = el.selectionStart
    const end = el.selectionEnd
    const val = metricDlg.form.view_sql || ''
    metricDlg.form.view_sql = val.slice(0, s) + '  ' + val.slice(end)
    requestAnimationFrame(() => {
      el.selectionStart = el.selectionEnd = s + 2
    })
  }
}
const onDeleteMetric = async (row) => {
  await ElMessageBox.confirm(`确认删除指标「${row.name}」？`, '提示', { type: 'warning' })
  await deleteMetric(row.id)
  ElMessage.success('已删除')
  await loadAll()
}

// 术语弹窗
const termDlg = reactive({ visible: false, id: null, form: {} })
const openTermDialog = (row = null) => {
  termDlg.id = row?.id || null
  termDlg.form = row ? { ...row } : { term: '', synonyms: '', metric_code: '', description: '' }
  termDlg.visible = true
}
const submitTerm = async () => {
  await saveMetricTerm(termDlg.form, termDlg.id)
  ElMessage.success('已保存术语')
  termDlg.visible = false
  await loadAll()
}
const onDeleteTerm = async (row) => {
  await ElMessageBox.confirm(`确认删除术语「${row.term}」？`, '提示', { type: 'warning' })
  await deleteMetricTerm(row.id)
  await loadAll()
}

// SQL 示例弹窗
const exampleDlg = reactive({ visible: false, id: null, form: {} })
const openExampleDialog = (row = null) => {
  exampleDlg.id = row?.id || null
  exampleDlg.form = row ? { ...row } : { question: '', metric_code: 'gmv_net', sql_text: '', description: '' }
  exampleDlg.visible = true
}
const submitExample = async () => {
  await saveMetricExample(exampleDlg.form, exampleDlg.id)
  ElMessage.success('已保存示例')
  exampleDlg.visible = false
  await loadAll()
}
const onDeleteExample = async (row) => {
  await ElMessageBox.confirm('确认删除该 SQL 示例？', '提示', { type: 'warning' })
  await deleteMetricExample(row.id)
  await loadAll()
}

// 权限策略弹窗
const policyDlg = reactive({ visible: false, id: null, form: {} })
const openPolicyDialog = (row = null) => {
  policyDlg.id = row?.id || null
  policyDlg.form = row
    ? {
        scope_name: row.scope_name,
        user_id: row.user_id,
        role: row.role,
        store_ids_str: (row.store_ids || []).join(','),
        allowed_metrics_str: (row.allowed_metrics || []).join(','),
        max_rows: row.max_rows || 1000,
      }
    : { scope_name: '', user_id: null, role: 'analyst', store_ids_str: '1,2', allowed_metrics_str: '*', max_rows: 1000 }
  policyDlg.visible = true
}
const submitPolicy = async () => {
  await saveAskPolicy({
    scope_name: policyDlg.form.scope_name,
    user_id: policyDlg.form.user_id || null,
    role: policyDlg.form.role || null,
    store_ids: policyDlg.form.store_ids_str,
    allowed_metrics: policyDlg.form.allowed_metrics_str,
    max_rows: policyDlg.form.max_rows,
  }, policyDlg.id)
  ElMessage.success('已保存权限策略')
  policyDlg.visible = false
  await loadAll()
}
const onDeletePolicy = async (row) => {
  await ElMessageBox.confirm(`确认删除策略「${row.scope_name}」？`, '提示', { type: 'warning' })
  await deleteAskPolicy(row.id)
  await loadAll()
}

const openRelationDialog = (row) => {
  relDlg.id = row?.id || null
  relDlg.form = row
    ? { left_table: row.left_table, left_col: row.left_col, right_table: row.right_table, right_col: row.right_col,
        join_type: row.join_type || 'LEFT', description: row.description || '', enabled: !!row.enabled }
    : { left_table: '', left_col: '', right_table: '', right_col: '', join_type: 'LEFT', description: '', enabled: true }
  relDlg.visible = true
}

const submitRelation = async () => {
  const f = relDlg.form
  if (!f.left_table || !f.left_col || !f.right_table || !f.right_col) return ElMessage.warning('请完整填写两侧表与字段')
  try {
    await saveTableRelation({ ...f }, relDlg.id)
    ElMessage.success('已保存表关联关系')
    relDlg.visible = false
    await loadAll()
  } catch (e) {
    // 错误提示由 request 拦截器统一处理
  }
}

const onDeleteRelation = async (row) => {
  await ElMessageBox.confirm(`确认删除关联 ${row.left_table}.${row.left_col} = ${row.right_table}.${row.right_col}？`, '删除确认', { type: 'warning' })
  await deleteTableRelation(row.id)
  ElMessage.success('已删除')
  await loadAll()
}

onMounted(loadAll)
</script>

<style scoped>
.metric-page { display: flex; flex-direction: column; gap: 16px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 6px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); max-width: 780px; line-height: 1.6; }
.head-ops { display: flex; gap: 8px; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.stat { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
.stat.on { border-color: #86efac; background: linear-gradient(135deg, #f0fdf4, #ffffff); }
.stat span { font-size: 12px; color: var(--muted); }
.stat strong { font-size: 22px; color: var(--text); }
.stat small { font-size: 12px; color: #64748b; }
.tab-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; flex-wrap: wrap; }
.metric-title { display: flex; align-items: center; gap: 6px; }
.sub-line { font-size: 12px; color: var(--muted); margin-top: 4px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.view-code { background: #eff6ff; color: #1d4ed8; padding: 2px 6px; border-radius: 4px; font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.sql-inline { font-size: 12px; color: #334155; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }
.sql-dark { background: #0f172a; color: #e2e8f0; padding: 12px 14px; border-radius: 8px; font-size: 12px; line-height: 1.6; overflow: auto; white-space: pre-wrap; }
.preview-kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }
.pk { background: #f8fafc; border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 4px; }
.pk span { font-size: 12px; color: var(--muted); }
.pk strong { font-size: 18px; color: #0f172a; }
.muted { font-size: 13px; color: var(--muted); }
.pub-time { font-size: 11px; color: #94a3b8; }
.caliber-tag { margin: 2px 4px 2px 0; }
.muted-text { font-size: 12px; color: #94a3b8; }
.form-tip { margin-top: 4px; font-size: 12px; line-height: 1.5; color: var(--muted); }

/* 深色指标 SQL 编辑器 */
.sql-editor-box { width: 100%; border: 1px solid #1e293b; border-radius: 10px; overflow: hidden; background: #0f172a; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.12); }
.sql-editor-bar { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 12px; background: #1e293b; border-bottom: 1px solid #334155; }
.sql-bar-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sql-engine-pill { font-size: 11px; font-weight: 600; color: #38bdf8; background: rgba(56, 189, 248, 0.14); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 4px; padding: 1px 7px; letter-spacing: 0.3px; }
.sql-db-pill { font-size: 11px; color: #cbd5e1; background: rgba(148, 163, 184, 0.16); border-radius: 4px; padding: 1px 7px; font-family: ui-monospace, Consolas, monospace; }
.sql-lines-pill { font-size: 11px; color: #94a3b8; }
.sql-bar-actions { display: flex; align-items: center; gap: 6px; }
.sql-copy-btn { color: #cbd5e1 !important; }
.sql-copy-btn:hover { color: #fff !important; }
.sql-editor-body { display: flex; align-items: stretch; max-height: 240px; overflow: auto; }
.sql-gutter { flex: 0 0 38px; padding: 10px 8px 10px 0; text-align: right; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; line-height: 1.65; color: #64748b; background: #0b1220; border-right: 1px solid #1e293b; user-select: none; }
.sql-textarea { flex: 1; min-height: 132px; padding: 10px 12px; border: none; outline: none; resize: vertical; background: #0f172a; color: #e2e8f0; caret-color: #38bdf8; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12.5px; line-height: 1.65; white-space: pre; overflow-x: auto; }
.sql-textarea::placeholder { color: #64748b; }

.sql-feedback { width: 100%; margin-top: 8px; padding: 8px 12px; border-radius: 8px; font-size: 12px; line-height: 1.5; }
.sql-feedback.is-ok { background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; }
.sql-feedback.is-err { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.fb-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fb-time { margin-left: auto; font-size: 11px; opacity: 0.75; }
.fb-warns { margin: 4px 0 0 18px; padding: 0; color: #92400e; }

.sql-dryrun-box { width: 100%; margin-top: 8px; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #fff; }
.dryrun-head { display: flex; align-items: center; justify-content: space-between; padding: 6px 10px; background: #f8fafc; border-bottom: 1px solid var(--line); font-size: 12px; color: #334155; }
.dryrun-empty { padding: 14px; text-align: center; font-size: 12px; color: #94a3b8; }
</style>
