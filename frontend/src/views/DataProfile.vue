<template>
  <div class="profile-page">
    <!-- ========== 列表视图 ========== -->
    <template v-if="viewMode === 'list'">
      <div class="page-head">
        <div>
          <h2>数据探查中心</h2>
          <p>对源库多表执行表级画像、字段统计、关联发现与质量诊断，生成结构化探查报告与 Agent 建模蓝图。</p>
        </div>
        <div class="head-ops">
          <el-button size="small" @click="loadReports">刷新</el-button>
          <el-button type="primary" size="small" @click="openCreateDlg">新建探查任务</el-button>
        </div>
      </div>

      <div class="kpi-row">
        <div class="kpi-card">
          <span>探查任务总数</span>
          <strong>{{ reports.length }}</strong>
        </div>
        <div class="kpi-card">
          <span>平均健康分</span>
          <strong :class="scoreClass(avgScore)">{{ avgScore }} <small>/ 100</small></strong>
        </div>
        <div class="kpi-card">
          <span>累计探查表数</span>
          <strong>{{ totalTables }} <small>张</small></strong>
        </div>
        <div class="kpi-card">
          <span>累计发现问题</span>
          <strong :class="totalIssues > 0 ? 'warn' : 'ok'">{{ totalIssues }} <small>项</small></strong>
        </div>
        <div class="kpi-card">
          <span>已生成 Agent 蓝图</span>
          <strong class="accent">{{ blueprintCount }} <small>份</small></strong>
        </div>
      </div>

      <el-card shadow="never" class="list-card">
        <div class="filter-bar">
          <el-select v-model="filterEngine" size="small" clearable placeholder="按引擎筛选" style="width: 130px">
            <el-option label="全部引擎" value="" />
            <el-option label="MySQL" value="mysql" />
            <el-option label="Hive" value="hive" />
            <el-option label="Doris" value="doris" />
          </el-select>
          <el-select v-model="filterDb" size="small" clearable filterable placeholder="按数据库筛选" style="width: 160px">
            <el-option label="全部数据库" value="" />
            <el-option v-for="d in dbOptions" :key="d" :label="d" :value="d" />
          </el-select>
          <el-input
            v-model="filterKeyword"
            size="small"
            clearable
            placeholder="搜索任务名称 / 数据源 / 数据库"
            style="width: 260px"
          />
          <span class="muted" style="margin-left: auto">共 {{ filteredReports.length }} / {{ reports.length }} 个任务</span>
        </div>

        <el-table :data="filteredReports" stripe border size="small" v-loading="loadingList">
          <el-table-column label="任务名称" min-width="220">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row.id)">
                <strong>{{ row.name }}</strong>
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="数据源" min-width="150">
            <template #default="{ row }">
              <div class="src-cell">
                <span>{{ row.source_name || '—' }}</span>
                <el-tag size="small" effect="plain">{{ (row.engine || '').toUpperCase() }}</el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="数据库" width="130">
            <template #default="{ row }">
              <code>{{ row.database_name }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="table_count" label="探查表数" width="90" align="center" />
          <el-table-column label="汇总行数" width="110" align="right">
            <template #default="{ row }">{{ formatNum(row.total_rows) }}</template>
          </el-table-column>
          <el-table-column prop="relation_count" label="关联数" width="80" align="center" />
          <el-table-column label="健康分" width="100" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="scoreTagType(row.quality_score)" effect="dark">
                {{ row.quality_score }} 分
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="质量问题" width="95" align="center">
            <template #default="{ row }">
              <span :class="row.issue_count > 0 ? 'txt-warn' : 'txt-ok'">{{ row.issue_count }}</span>
            </template>
          </el-table-column>
          <el-table-column label="Agent 蓝图" width="100" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.has_blueprint" size="small" type="success" effect="plain">已生成</el-tag>
              <span v-else class="muted">未生成</span>
            </template>
          </el-table-column>
          <el-table-column prop="created_by" label="创建人" width="90" />
          <el-table-column prop="create_time" label="创建时间" width="165" />
          <el-table-column label="操作" width="170" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetail(row.id)">查看报告</el-button>
              <el-button link type="danger" size="small" @click="onDeleteReport(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <!-- ========== 详情视图 ========== -->
    <template v-else-if="viewMode === 'detail' && activeReport">
      <div class="page-head">
        <div>
          <div class="detail-nav">
            <el-button link type="primary" @click="backToList">← 返回任务列表</el-button>
          </div>
          <h2>{{ activeReport.name }}</h2>
          <p>
            数据源：{{ rpt.source_name }} ({{ (rpt.engine || '').toUpperCase() }}) ·
            库：<code>{{ rpt.database_name }}</code> ·
            耗时 {{ rpt.elapsed_ms }} ms ·
            创建人 {{ activeReport.created_by || '—' }}
          </p>
        </div>
        <div class="head-ops">
          <el-button size="small" type="success" :loading="aiAnalyzing" @click="runAiAnalyze">
            {{ activeReport.ai_insight ? '重新 AI 解读' : 'AI 深度解读 & 生成 Agent 蓝图' }}
          </el-button>
          <el-button v-if="activeReport.agent_spec_yaml" size="small" type="primary" @click="downloadSpecYaml">
            导出 pipeline_spec.yaml
          </el-button>
          <el-button size="small" @click="copyMarkdown">复制 Markdown</el-button>
          <el-button size="small" @click="downloadMarkdown">导出 .md</el-button>
          <el-button size="small" plain @click="downloadJson">导出 .json</el-button>
        </div>
      </div>

      <div class="kpi-row">
        <div class="kpi-card">
          <span>综合数据健康分</span>
          <strong :class="scoreClass(rpt.quality_score)">{{ rpt.quality_score }} <small>/ 100</small></strong>
        </div>
        <div class="kpi-card">
          <span>探查表数量</span>
          <strong>{{ rpt.table_count }} <small>张</small></strong>
        </div>
        <div class="kpi-card">
          <span>汇总记录行数</span>
          <strong>{{ formatNum(rpt.total_rows) }}</strong>
        </div>
        <div class="kpi-card">
          <span>发现表间关联</span>
          <strong class="accent">{{ rpt.relation_count }} <small>条</small></strong>
        </div>
        <div class="kpi-card">
          <span>质量问题诊断</span>
          <strong :class="rpt.issue_count > 0 ? 'warn' : 'ok'">{{ rpt.issue_count }} <small>项</small></strong>
        </div>
      </div>

      <el-card shadow="never" class="report-card">
        <el-tabs v-model="activeTab">
          <el-tab-pane :label="`表级画像与字段统计 (${(rpt.tables || []).length})`" name="tables">
            <el-table :data="rpt.tables || []" border stripe size="small" row-key="table_name">
              <el-table-column type="expand">
                <template #default="{ row }">
                  <div class="expand-box">
                    <div class="expand-title">字段级统计画像（{{ row.table_name }}）</div>
                    <el-table :data="row.columns || []" border size="small">
                      <el-table-column label="字段名" min-width="145">
                        <template #default="{ row: c }">
                          <span class="mono-col">{{ c.name }}</span>
                          <el-tag v-if="c.is_pk" size="small" type="warning" effect="plain" style="margin-left: 4px">PK</el-tag>
                        </template>
                      </el-table-column>
                      <el-table-column prop="type" label="类型" width="115" show-overflow-tooltip />
                      <el-table-column prop="comment" label="注释" min-width="135" show-overflow-tooltip />
                      <el-table-column label="空值率" width="110">
                        <template #default="{ row: c }">
                          <span :class="{ 'txt-err': c.null_rate >= 30, 'txt-warn': c.null_rate > 0 && c.null_rate < 30 }">
                            {{ c.null_rate }}% ({{ c.null_count }})
                          </span>
                        </template>
                      </el-table-column>
                      <el-table-column label="唯一值 / 基数" width="120">
                        <template #default="{ row: c }">
                          {{ c.distinct_count }} ({{ c.distinct_ratio }}%)
                        </template>
                      </el-table-column>
                      <el-table-column label="统计摘要（极值 / 均值 / 负值）" min-width="210">
                        <template #default="{ row: c }">
                          <template v-if="c.kind === 'numeric'">
                            <span>min={{ c.min }} · max={{ c.max }} · avg={{ c.avg }}</span>
                            <el-tag v-if="c.neg_count > 0" size="small" type="danger" style="margin-left: 4px">
                              负值 {{ c.neg_count }}
                            </el-tag>
                          </template>
                          <template v-else-if="c.kind === 'time'">
                            <span>{{ c.min || '-' }} ~ {{ c.max || '-' }}</span>
                          </template>
                          <template v-else-if="c.kind === 'string'">
                            <span>长度 {{ c.min_len ?? '-' }} ~ {{ c.max_len ?? '-' }}</span>
                          </template>
                          <span v-else class="muted">—</span>
                        </template>
                      </el-table-column>
                      <el-table-column label="Top 值分布（低基数）" min-width="200">
                        <template #default="{ row: c }">
                          <template v-if="(c.top_values || []).length">
                            <el-tag
                              v-for="tv in c.top_values"
                              :key="tv.value"
                              size="small"
                              effect="light"
                              class="val-tag"
                            >
                              {{ tv.value }} ({{ tv.ratio }}%)
                            </el-tag>
                          </template>
                          <span v-else class="muted">—</span>
                        </template>
                      </el-table-column>
                    </el-table>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="表名" min-width="175">
                <template #default="{ row }">
                  <strong class="mono-col">{{ row.table_name }}</strong>
                </template>
              </el-table-column>
              <el-table-column prop="comment" label="业务注释" min-width="140" show-overflow-tooltip />
              <el-table-column prop="row_count" label="精确行数" width="90" align="right" />
              <el-table-column prop="col_count" label="列数" width="62" align="center" />
              <el-table-column label="主键" width="115">
                <template #default="{ row }">
                  <code>{{ (row.primary_keys || []).join(', ') || '无' }}</code>
                </template>
              </el-table-column>
              <el-table-column label="建议分层" width="92" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="layerTagType(row.recommended_layer)" effect="dark">
                    {{ row.recommended_layer }} 层
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="layer_reason" label="分层判断依据" min-width="220" show-overflow-tooltip />
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`表间关联关系 (${(rpt.relations || []).length})`" name="relations">
            <el-table :data="rpt.relations || []" border stripe size="small">
              <el-table-column label="源表.关联列" min-width="210">
                <template #default="{ row }">
                  <code>{{ row.source_table }}.{{ row.source_col }}</code>
                </template>
              </el-table-column>
              <el-table-column label="目标表.主键列" min-width="210">
                <template #default="{ row }">
                  <code>{{ row.target_table }}.{{ row.target_col }}</code>
                </template>
              </el-table-column>
              <el-table-column label="发现方式" width="115" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.relation_type === 'explicit_fk' ? 'success' : 'info'">
                    {{ row.relation_type === 'explicit_fk' ? '显式外键' : '隐式推断' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="外键匹配率" width="120" align="right">
                <template #default="{ row }">
                  <span :class="{ 'txt-err': row.orphan_count > 0, 'txt-ok': row.orphan_count === 0 }">
                    {{ row.match_rate != null ? `${row.match_rate}%` : '—' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="孤儿记录数" width="115" align="right">
                <template #default="{ row }">
                  <el-tag v-if="row.orphan_count > 0" size="small" type="danger" effect="dark">
                    {{ row.orphan_count }} 条孤儿
                  </el-tag>
                  <span v-else class="txt-ok">0</span>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`质量问题诊断 (${(rpt.issues || []).length})`" name="issues">
            <div class="dq-toolbar">
              <div class="dq-dims">
                <el-check-tag :checked="!issueDimFilter" @change="issueDimFilter = ''">
                  全部 {{ (rpt.issues || []).length }}
                </el-check-tag>
                <el-check-tag
                  v-for="d in dqDimensions"
                  :key="d"
                  :checked="issueDimFilter === d"
                  @change="(on) => { issueDimFilter = on ? d : '' }"
                >
                  {{ d }} {{ (rpt.issue_dimension_summary || {})[d] || 0 }}
                </el-check-tag>
              </div>
              <el-popover placement="bottom-end" :width="440" trigger="click">
                <template #reference>
                  <el-button size="small" text type="primary">
                    规则目录 ({{ (rpt.quality_rule_catalog || []).length }})
                  </el-button>
                </template>
                <div class="rule-catalog">
                  <p class="muted">对标 DAMA / Great Expectations 六大维度自动规则；准确性仅启发式越界，无法证明业务事实正确。</p>
                  <el-table :data="rpt.quality_rule_catalog || []" size="small" max-height="320" border>
                    <el-table-column prop="rule_id" label="规则 ID" width="150" />
                    <el-table-column prop="dimension" label="维度" width="72" />
                    <el-table-column prop="category" label="类型" width="100" />
                    <el-table-column prop="desc" label="说明" min-width="140" />
                  </el-table>
                </div>
              </el-popover>
            </div>
            <el-empty v-if="!filteredIssues.length" description="当前筛选下未发现质量问题" />
            <el-table v-else :data="filteredIssues" border stripe size="small">
              <el-table-column label="级别" width="85" align="center">
                <template #default="{ row }">
                  <el-tag
                    size="small"
                    :type="row.severity === 'error' ? 'danger' : (row.severity === 'warning' ? 'warning' : 'info')"
                    effect="dark"
                  >
                    {{ row.severity === 'error' ? '严重' : (row.severity === 'warning' ? '警告' : '提示') }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="质量维度" width="90" align="center">
                <template #default="{ row }">
                  <el-tag size="small" effect="plain">{{ row.dimension || '—' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="category" label="问题类型" width="120" />
              <el-table-column label="命中对象" min-width="200">
                <template #default="{ row }"><code>{{ row.target }}</code></template>
              </el-table-column>
              <el-table-column prop="message" label="诊断说明与治理建议" min-width="280" />
              <el-table-column prop="rule_id" label="规则" width="140" show-overflow-tooltip />
            </el-table>
          </el-tab-pane>

          <el-tab-pane label="数仓建模建议 (ODS→DWD/DIM→DWS)" name="modeling">
            <div class="modeling-meta">
              <div class="layer-legend">
                <span v-for="L in LAYER_META" :key="L.code" class="legend-chip">
                  <el-tag size="small" :type="L.tag" effect="dark">{{ L.code }}</el-tag>
                  {{ L.name }} · {{ L.subtitle }}
                </span>
              </div>
              <div class="modeling-flags">
                <el-tag size="small" effect="plain">来源 {{ modelingSource }}</el-tag>
                <el-tag v-if="rpt.modeling_advice?.llm_name" size="small" effect="plain">
                  模型 {{ rpt.modeling_advice.llm_name }}
                </el-tag>
                <el-tag size="small" :type="modelingCompleteness.ok ? 'success' : 'warning'" effect="plain">
                  完整性 {{ modelingCompleteness.ok ? '通过' : '有缺口' }}
                </el-tag>
                <el-select
                  v-model="cfg.llm_config_id"
                  size="small"
                  filterable
                  placeholder="增强用模型"
                  style="width: 180px"
                >
                  <el-option
                    v-for="m in llmOptions"
                    :key="m.id"
                    :label="m.name || m.model_name"
                    :value="m.id"
                  />
                </el-select>
                <el-button
                  size="small"
                  type="primary"
                  plain
                  :loading="aiAnalyzing"
                  @click="runAiAnalyze"
                >用大模型增强建模计划</el-button>
              </div>
            </div>
            <p class="flow-hint">链路：业务源 → ODS →（DWD 事实明细 / DIM 维表）→ DWS（日 + 维键 + 核心度量）。下层只消费上层，不直连业务库。点击条目查看字段同步与汇总详情。</p>

            <div class="layer-grid">
              <div v-for="layer in modelingLayers" :key="layer.code" class="layer-card" :class="`layer-${layer.code.toLowerCase()}`">
                <div class="layer-hd">
                  <div class="layer-title">
                    <el-tag size="small" :type="layerTagType(layer.code)" effect="dark">{{ layer.code }}</el-tag>
                    <strong>{{ layer.name }}</strong>
                    <span class="layer-sub">← {{ layer.upstream || LAYER_META.find(x => x.code === layer.code)?.upstream }}</span>
                  </div>
                  <span class="layer-count">{{ (layer.items || []).length }} 项</span>
                </div>
                <p class="layer-desc">{{ layer.desc }}</p>

                <div v-if="!(layer.items || []).length" class="layer-empty">本层暂无规划项</div>

                <div
                  v-for="it in layer.items"
                  :key="it.id || it.target_table"
                  class="advice-item clickable"
                  @click="openModelDetail(layer.code, it)"
                >
                  <div class="advice-main">
                    <code>{{ it.upstream || it.source_table || it.source_dwd }}</code>
                    <span class="arrow">→</span>
                    <code>{{ it.target_table }}</code>
                  </div>
                  <div class="muted" v-if="layer.code === 'ODS'">
                    {{ it.comment || '贴源' }} · {{ it.sync_mode || 'overwrite' }} · {{ it.field_count || (it.fields || []).length || 0 }} 字段
                  </div>
                  <div class="muted" v-else-if="layer.code === 'DWD'">
                    时间 {{ (it.time_cols || []).join(', ') || '-' }} · 度量 {{ (it.measure_cols || []).slice(0, 3).join(', ') || '-' }}
                    · 维键 {{ (it.dim_keys || []).join(', ') || '-' }}
                  </div>
                  <div class="muted" v-else-if="layer.code === 'DIM'">
                    PK {{ (it.pk || []).join(',') || '-' }} · 被引用 {{ it.referenced_by || 0 }} · {{ it.field_count || (it.fields || []).length || 0 }} 字段
                  </div>
                  <div class="muted" v-else-if="layer.code === 'DWS'">
                    粒度 {{ grainLabel(it) }} · 核心度量 {{ coreMeasureSummary(it) }}
                  </div>
                  <div class="muted ellipsis">{{ cardActionText(layer.code, it) }}</div>
                  <div class="advice-foot">查看详情</div>
                </div>
              </div>
            </div>

            <el-drawer
              v-model="modelDetail.visible"
              :title="modelDetailTitle"
              size="560px"
              destroy-on-close
            >
              <template v-if="modelDetail.item">
                <div class="detail-block">
                  <div class="detail-row"><span>上游</span><code>{{ modelDetail.item.upstream || modelDetail.item.source_table || modelDetail.item.source_dwd }}</code></div>
                  <div class="detail-row"><span>目标</span><code>{{ modelDetail.item.target_table }}</code></div>
                  <div class="detail-row" v-if="modelDetail.item.business_domain"><span>业务域</span>{{ modelDetail.item.business_domain }}</div>
                  <div class="detail-row"><span>说明</span>{{ modelDetail.item.action }}</div>
                </div>

                <template v-if="modelDetail.layer === 'DWS'">
                  <h4>汇总粒度</h4>
                  <div class="detail-block">
                    <div class="detail-row">
                      <span>时间</span>
                      <code>{{ (modelDetail.item.grain?.time?.field) || 'dt' }}</code>
                      → {{ modelDetail.item.grain?.time?.grain || 'day' }} AS {{ modelDetail.item.grain?.time?.alias || 'dt' }}
                    </div>
                  </div>
                  <h4>维度来源</h4>
                  <el-table :data="dwsDimensions(modelDetail.item)" size="small" border>
                    <el-table-column prop="alias" label="维度别名" width="120" />
                    <el-table-column label="来源" width="80">
                      <template #default="{ row }">
                        <el-tag size="small" :type="row.source === 'dim' ? 'success' : 'primary'" effect="plain">
                          {{ row.source === 'dim' ? 'DIM' : 'DWD' }}
                        </el-tag>
                      </template>
                    </el-table-column>
                    <el-table-column prop="field" label="字段" min-width="120" show-overflow-tooltip />
                    <el-table-column label="说明" min-width="160" show-overflow-tooltip>
                      <template #default="{ row }">{{ row.note || (row.via_dim ? `JOIN ${row.via_dim}` : '事实表维键') }}</template>
                    </el-table-column>
                  </el-table>
                  <h4>核心度量（价值判断）</h4>
                  <el-table :data="dwsCoreMeasures(modelDetail.item)" size="small" border>
                    <el-table-column prop="alias" label="别名" width="120" />
                    <el-table-column label="聚合" width="110">
                      <template #default="{ row }">{{ row.func }}({{ row.field }})</template>
                    </el-table-column>
                    <el-table-column label="优先级" width="80">
                      <template #default="{ row }">
                        <el-tag size="small" :type="row.priority === 'high' ? 'danger' : (row.priority === 'low' ? 'info' : 'warning')" effect="plain">
                          {{ row.priority || 'medium' }}
                        </el-tag>
                      </template>
                    </el-table-column>
                    <el-table-column prop="value_reason" label="为何有价值" min-width="180" show-overflow-tooltip />
                  </el-table>
                </template>

                <template v-else>
                  <h4 v-if="(modelDetail.item.clean_rules || []).length">清洗规则</h4>
                  <ul v-if="(modelDetail.item.clean_rules || []).length" class="clean-list">
                    <li v-for="(r, idx) in modelDetail.item.clean_rules" :key="idx">{{ r }}</li>
                  </ul>
                  <template v-if="(modelDetail.item.code_tables || []).length">
                    <h4>统一码表映射（{{ modelDetail.item.code_tables.length }}）</h4>
                    <el-table :data="modelDetail.item.code_tables" size="small" border class="mb-12">
                      <el-table-column prop="source_field" label="源字段" width="110" />
                      <el-table-column prop="dict_table" label="码表" min-width="160">
                        <template #default="{ row }"><code>{{ row.dict_table }}</code></template>
                      </el-table-column>
                      <el-table-column label="作用域" width="88">
                        <template #default="{ row }">
                          <el-tag size="small" :type="row.share_scope === 'global' ? 'success' : 'info'" effect="plain">
                            {{ row.share_scope === 'global' ? '全局共享' : '表级隔离' }}
                          </el-tag>
                        </template>
                      </el-table-column>
                      <el-table-column prop="code_field" label="码字段" width="110" />
                      <el-table-column label="取值样例" min-width="120" show-overflow-tooltip>
                        <template #default="{ row }">
                          {{ (row.natural_values || []).slice(0, 5).map(v => v.name).join(' / ') || '—' }}
                        </template>
                      </el-table-column>
                      <el-table-column prop="action" label="设计动作" min-width="160" show-overflow-tooltip />
                    </el-table>
                  </template>
                  <h4>字段同步建议（{{ (modelDetail.item.fields || []).length }}）</h4>
                  <el-empty v-if="!(modelDetail.item.fields || []).length" description="暂无字段明细，请重新跑探查或点击大模型增强" />
                  <el-table v-else :data="modelDetail.item.fields" size="small" border max-height="420">
                    <el-table-column prop="name" label="字段" width="110" />
                    <el-table-column prop="role" label="角色" width="72" />
                    <el-table-column prop="type" label="类型" width="100" show-overflow-tooltip />
                    <el-table-column label="同步" width="100">
                      <template #default="{ row }">
                        <el-tag size="small" :type="syncTagType(row.sync)" effect="plain">{{ row.sync || 'keep' }}</el-tag>
                      </template>
                    </el-table-column>
                    <el-table-column label="码表" width="140" show-overflow-tooltip>
                      <template #default="{ row }">
                        <code v-if="row.code_table">{{ row.code_table }}</code>
                        <span v-else class="muted">—</span>
                      </template>
                    </el-table-column>
                    <el-table-column prop="sync_advice" label="建议" min-width="180" show-overflow-tooltip />
                  </el-table>
                </template>

                <h4>计划 JSON</h4>
                <pre class="plan-json">{{ JSON.stringify(modelDetail.item, null, 2) }}</pre>
              </template>
            </el-drawer>
          </el-tab-pane>

          <el-tab-pane label="AI 深度解读 & Agent 蓝图" name="ai">
            <div v-if="!activeReport.ai_insight && !activeReport.agent_spec_yaml" class="ai-empty-box">
              <p>基于已完成的确定性统计画像，调用系统默认大模型自动完成：</p>
              <ul>
                <li>按系统已启用「业务域」进行表级归域</li>
                <li>结合业务语义指出深层质量风险与 DWD 清洗规则</li>
                <li>输出建模 enrichment JSON（字段同步 / DWS 维来源 / 核心度量价值），并生成 <code>pipeline_spec.yaml</code></li>
              </ul>
              <el-button type="primary" :loading="aiAnalyzing" @click="runAiAnalyze">立即生成 AI 深度解读与 Agent 蓝图</el-button>
            </div>
            <div v-else class="ai-grid">
              <div class="ai-card">
                <div class="ai-card-hd">
                  <strong>大模型业务语义与治理建议</strong>
                  <el-button link type="primary" size="small" :loading="aiAnalyzing" @click="runAiAnalyze">重新生成</el-button>
                </div>
                <pre class="ai-md">{{ activeReport.ai_insight }}</pre>
              </div>
              <div class="ai-card">
                <div class="ai-card-hd">
                  <strong>Agent 建模蓝图（pipeline_spec.yaml）</strong>
                  <div>
                    <el-button link type="primary" size="small" @click="copySpecYaml">复制 YAML</el-button>
                    <el-button link type="primary" size="small" @click="downloadSpecYaml">下载 .yaml</el-button>
                  </div>
                </div>
                <pre class="md-preview">{{ activeReport.agent_spec_yaml }}</pre>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane label="Markdown 报告原文" name="markdown">
            <pre class="md-preview">{{ activeReport.markdown_text }}</pre>
          </el-tab-pane>
        </el-tabs>
      </el-card>
    </template>

    <!-- ========== 新建探查任务弹窗 ========== -->
    <el-dialog v-model="createDlg.visible" title="新建探查任务" width="560px" destroy-on-close>
      <el-form label-width="96px" size="small">
        <el-form-item label="数据源" required>
          <el-select v-model="cfg.sourceKey" filterable placeholder="选择数据源" style="width: 100%" @change="onSourceChange">
            <el-option label="Doris 实时数仓（内置）" value="doris:0" />
            <el-option
              v-for="s in profileSources"
              :key="s.id"
              :label="`${s.name} (${(s.engine || '').toUpperCase()})`"
              :value="`${(s.engine || 'mysql').toLowerCase()}:${s.id}`"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="数据库" required>
          <el-select
            v-model="cfg.database_name"
            filterable
            :loading="loadingDbs"
            placeholder="选择数据库"
            style="width: 100%"
            @change="onDbChange"
          >
            <el-option v-for="d in dbList" :key="d" :label="d" :value="d" />
          </el-select>
        </el-form-item>
        <el-form-item required>
          <template #label>
            <span>选择数据表</span>
          </template>
          <div style="width: 100%">
            <div class="tbl-label-row" style="margin-bottom: 6px">
              <span class="muted">已选 {{ cfg.tables.length }}/{{ tableList.length }}</span>
              <div>
                <el-button link type="primary" size="small" @click="selectAllTables">全选</el-button>
                <el-button link size="small" @click="cfg.tables = []">清空</el-button>
              </div>
            </div>
            <el-select
              v-model="cfg.tables"
              multiple
              filterable
              collapse-tags
              collapse-tags-tooltip
              :max-collapse-tags="4"
              :loading="loadingTables"
              placeholder="勾选要探查的表（支持多表联合发现关联）"
              style="width: 100%"
            >
              <el-option v-for="t in tableList" :key="t.name" :label="t.name" :value="t.name">
                <div class="tbl-opt">
                  <span>{{ t.name }}</span>
                  <span class="tbl-opt-sub">{{ t.comment || `${t.est_rows} 行` }}</span>
                </div>
              </el-option>
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="任务名称">
          <el-input v-model="cfg.name" placeholder="留空自动生成，如 retail_erp 库探查报告" />
        </el-form-item>
        <el-form-item label="AI 增强">
          <el-checkbox v-model="cfg.with_ai">探查后自动调用大模型生成业务解读与建模计划</el-checkbox>
        </el-form-item>
        <el-form-item v-if="cfg.with_ai" label="选用模型" required>
          <el-select
            v-model="cfg.llm_config_id"
            filterable
            clearable
            placeholder="选择系统管理中已配置的模型"
            style="width: 100%"
          >
            <el-option
              v-for="m in llmOptions"
              :key="m.id"
              :label="`${m.name || m.model_name}${m.is_default ? '（默认）' : ''}`"
              :value="m.id"
            >
              <div class="tbl-opt">
                <span>{{ m.name || m.model_name }}</span>
                <span class="tbl-opt-sub">{{ m.model_name }}{{ m.is_local_llm ? ' · 本地' : '' }}</span>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDlg.visible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="running"
          :disabled="!cfg.database_name || !cfg.tables.length"
          @click="startProfile"
        >
          {{ running ? '正在深度探查...' : '开始探查并生成报告' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listDataSources,
  listProfileDatabases,
  listProfileTables,
  runDataProfile,
  listProfileReports,
  getProfileReport,
  deleteProfileReport,
  aiAnalyzeProfileReport,
  listLLM,
} from '@/api'

const viewMode = ref('list') // list | detail
const loadingList = ref(false)
const allSources = ref([])
const dbList = ref([])
const tableList = ref([])
const loadingDbs = ref(false)
const loadingTables = ref(false)
const running = ref(false)
const aiAnalyzing = ref(false)
const reports = ref([])
const activeReport = ref(null)
const activeTab = ref('tables')

const filterEngine = ref('')
const filterDb = ref('')
const filterKeyword = ref('')
const issueDimFilter = ref('')

const createDlg = reactive({ visible: false })
const llmOptions = ref([])
const cfg = reactive({
  sourceKey: '',
  database_name: '',
  tables: [],
  name: '',
  with_ai: false,
  llm_config_id: null,
})

const profileSources = computed(() =>
  allSources.value.filter(s => ['mysql', 'mariadb', 'hive'].includes((s.engine || '').toLowerCase()))
)
const rpt = computed(() => activeReport.value?.report || {})
const dqDimensions = computed(() =>
  rpt.value.quality_dimensions?.length
    ? rpt.value.quality_dimensions
    : ['完整性', '唯一性', '有效性', '一致性', '时效性', '准确性']
)
const filteredIssues = computed(() => {
  const list = rpt.value.issues || []
  if (!issueDimFilter.value) return list
  return list.filter(i => i.dimension === issueDimFilter.value)
})

const LAYER_META = [
  { code: 'ODS', name: '贴源层', subtitle: '业务源 → ODS', tag: 'info', upstream: 'source' },
  { code: 'DWD', name: '明细层', subtitle: 'ODS → DWD', tag: 'primary', upstream: 'ODS' },
  { code: 'DIM', name: '维度层', subtitle: 'ODS → DIM', tag: 'success', upstream: 'ODS' },
  { code: 'DWS', name: '汇总层', subtitle: 'DWD(+DIM) → 日+维键', tag: '', upstream: 'DWD+DIM' },
]

const layerTagType = (code) => ({
  ODS: 'info',
  DWD: 'primary',
  DIM: 'success',
  DWS: '',
}[code] || 'info')

const modelDetail = reactive({ visible: false, layer: '', item: null })

const modelingSource = computed(() => rpt.value?.modeling_advice?.source || 'rule')
const modelingCompleteness = computed(() => rpt.value?.modeling_advice?.completeness || { ok: true })

const modelDetailTitle = computed(() => {
  const it = modelDetail.item
  if (!it) return '建模详情'
  return `${modelDetail.layer} · ${it.target_table || it.id || '详情'}`
})

const grainLabel = (it) => {
  const g = it?.grain
  if (g && typeof g === 'object' && !Array.isArray(g)) return g.label || [g.time?.alias || 'dt', ...(g.dimensions || []).filter(d => d.source === 'dwd').map(d => d.alias)].join(' + ')
  if (Array.isArray(it?.grain_keys) && it.grain_keys.length) return it.grain_keys.join(' + ')
  if (Array.isArray(g)) return g.join(' + ')
  return 'dt'
}

const coreMeasureSummary = (it) => {
  const cms = it?.core_measures || []
  if (cms.length && typeof cms[0] === 'object') {
    return cms.slice(0, 3).map(m => `${m.func}(${m.field})`).join(', ') || '-'
  }
  return (it?.measures || []).slice(0, 3).join(', ') || '-'
}

const dwsDimensions = (it) => {
  const g = it?.grain
  if (g && typeof g === 'object' && Array.isArray(g.dimensions)) return g.dimensions
  const keys = it?.grain_keys || (Array.isArray(g) ? g.slice(1) : []) || []
  return keys.filter(k => k && k !== 'dt').map(k => ({
    alias: k, source: 'dwd', field: k, note: '来自 DWD 维键',
  }))
}

const dwsCoreMeasures = (it) => {
  const cms = it?.core_measures || []
  if (cms.length && typeof cms[0] === 'object') return cms
  return (it?.measures || []).map(m => ({
    alias: m, func: 'SUM', field: m, priority: 'medium', value_reason: '规则基线度量',
  }))
}

const openModelDetail = (layer, item) => {
  modelDetail.layer = layer
  modelDetail.item = item
  modelDetail.visible = true
}

const cardActionText = (layerCode, it) => {
  const raw = it?.action || ''
  // 列表不展开码表映射明细，避免刷屏；详情里仍可看
  if (layerCode === 'DIM' || layerCode === 'DWD') {
    return raw.replace(/；其中\d+个枚举字段映射统一码表（[^）]+）/g, '')
      .replace(/；其中 \d+ 个枚举字段映射统一码表（[^）]+）/g, '')
      .replace(/；枚举字段映射码表：.+$/g, '')
      .trim()
  }
  return raw
}

const syncTagType = (sync) => ({
  keep: 'info',
  clean: 'warning',
  map_code: 'success',
  optional: '',
  reject: 'danger',
}[sync] || 'info')

/** 统一为 ODS/DWD/DIM/DWS 四层；旧报告无 v2 时现场推导（无 ADS） */
const modelingLayers = computed(() => {
  const ma = rpt.value?.modeling_advice || {}
  if (Array.isArray(ma.layers) && ma.layers.length) {
    return ma.layers.filter(L => L.code !== 'ADS').map(L => ({
      ...LAYER_META.find(m => m.code === L.code),
      ...L,
    }))
  }

  const tables = rpt.value?.tables || []
  const dims = ma.dim_tables || []
  const grains = ma.suggested_dws_grains || []
  const facts = ma.fact_tables || grains.map(g => ({
    table: g.source_fact,
    time_cols: (g.grain || []).filter((_, i) => i === 0),
    measure_cols: g.measures || [],
    dim_keys: (g.grain || []).slice(1),
  }))

  const ods = tables.map(t => ({
    id: `ods_${t.table_name}`,
    source_table: t.table_name,
    upstream: t.table_name,
    target_table: `ods.ods_${t.table_name}`,
    comment: t.comment || '',
    sync_mode: 'overwrite',
    fields: (t.columns || []).map(c => ({
      name: c.name, type: c.type, role: c.is_pk ? 'pk' : 'attr', sync: 'keep', sync_advice: '原样同步',
    })),
    field_count: (t.columns || []).length,
    action: '贴源同步：保持与业务库同构，不做业务清洗，供下游 DIM/DWD 消费',
  }))
  const dwd = facts.map(f => ({
    id: `dwd_${f.table}`,
    source_table: f.table,
    upstream: `ods.ods_${f.table}`,
    target_table: `dwd.dwd_${f.table}_detail`,
    time_cols: f.time_cols || [],
    measure_cols: f.measure_cols || [],
    dim_keys: f.dim_keys || [],
    fields: [],
    action: '从 ODS 明细清洗：统一状态码、空值兜底、关联补齐维表键',
  }))
  const dim = dims.map(d => ({
    id: `dim_${d.table}`,
    source_table: d.table,
    upstream: `ods.ods_${d.table}`,
    target_table: `dim.dim_${d.table}`,
    comment: d.comment || '',
    pk: d.pk || [],
    referenced_by: d.referenced_by || 0,
    fields: [],
    action: '从 ODS 沉淀公共维表，供 DWD/DWS 关联复用',
  }))
  const dws = grains.map(g => ({
    id: `dws_${g.source_fact}_1d`,
    source_fact: g.source_fact,
    upstream: `dwd.dwd_${g.source_fact}_detail`,
    source_dwd: `dwd.dwd_${g.source_fact}_detail`,
    target_table: g.suggested_dws?.includes('.') ? g.suggested_dws : `dws.${g.suggested_dws}`,
    grain_keys: g.grain || [],
    grain: { time: { field: (g.grain || ['dt'])[0], grain: 'day', alias: 'dt' }, dimensions: (g.grain || []).slice(1).map(k => ({ alias: k, source: 'dwd', field: k })), label: (g.grain || []).join(' + ') },
    core_measures: (g.measures || []).map(m => ({ alias: m, func: 'SUM', field: m, priority: 'medium', value_reason: '规则基线' })),
    measures: g.measures || [],
    action: '从 DWD 按日 + 维键轻度汇总；核心度量供看板/问数消费',
  }))

  return LAYER_META.map((m) => ({
    ...m,
    desc: {
      ODS: '与业务库同构同步，尽量不做业务清洗，作为数仓入口与审计底账。',
      DWD: '从 ODS 做标准化清洗与维表关联，保留可追溯明细粒度。',
      DIM: '从 ODS 沉淀公共主数据维表，供 DWD/DWS 关联复用。',
      DWS: '从 DWD 按日 + 维键轻度上卷；维属性可来自 DIM；核心度量按价值挑选。',
    }[m.code],
    items: { ODS: ods, DWD: dwd, DIM: dim, DWS: dws }[m.code] || [],
  }))
})

const dbOptions = computed(() => {
  const s = new Set()
  reports.value.forEach(r => { if (r.database_name) s.add(r.database_name) })
  return [...s]
})
const filteredReports = computed(() => {
  const kw = filterKeyword.value.trim().toLowerCase()
  return reports.value.filter(r => {
    if (filterEngine.value && (r.engine || '').toLowerCase() !== filterEngine.value) return false
    if (filterDb.value && r.database_name !== filterDb.value) return false
    if (!kw) return true
    return `${r.name || ''} ${r.source_name || ''} ${r.database_name || ''}`.toLowerCase().includes(kw)
  })
})
const avgScore = computed(() => {
  if (!reports.value.length) return 0
  return Math.round(reports.value.reduce((a, r) => a + (r.quality_score || 0), 0) / reports.value.length)
})
const totalTables = computed(() => reports.value.reduce((a, r) => a + (r.table_count || 0), 0))
const totalIssues = computed(() => reports.value.reduce((a, r) => a + (r.issue_count || 0), 0))
const blueprintCount = computed(() => reports.value.filter(r => r.has_blueprint).length)

const parseSourceKey = () => {
  const [eng, sidStr] = (cfg.sourceKey || 'doris:0').split(':')
  const sid = Number(sidStr || 0)
  return { engine: eng === 'mariadb' ? 'mysql' : eng, source_id: sid || null }
}

const onSourceChange = async () => {
  cfg.database_name = ''
  cfg.tables = []
  dbList.value = []
  tableList.value = []
  if (!cfg.sourceKey) return
  loadingDbs.value = true
  try {
    const res = await listProfileDatabases(parseSourceKey())
    dbList.value = res?.data || []
    if (dbList.value.includes('retail_erp')) {
      cfg.database_name = 'retail_erp'
      await onDbChange()
    } else if (dbList.value.length === 1) {
      cfg.database_name = dbList.value[0]
      await onDbChange()
    }
  } finally {
    loadingDbs.value = false
  }
}

const onDbChange = async () => {
  cfg.tables = []
  tableList.value = []
  if (!cfg.database_name) return
  loadingTables.value = true
  try {
    const res = await listProfileTables({ ...parseSourceKey(), database_name: cfg.database_name })
    tableList.value = res?.data || []
    cfg.tables = tableList.value.slice(0, 20).map(t => t.name)
  } finally {
    loadingTables.value = false
  }
}

const selectAllTables = () => {
  cfg.tables = tableList.value.slice(0, 30).map(t => t.name)
}

const loadLlmOptions = async () => {
  try {
    const res = await listLLM({ page_size: 100 })
    const items = Array.isArray(res?.data) ? res.data : (res?.data?.items || [])
    llmOptions.value = (items || []).filter(m => Number(m.status ?? 1) === 1)
    if (!cfg.llm_config_id) {
      const def = llmOptions.value.find(m => Number(m.is_default) === 1) || llmOptions.value[0]
      if (def) cfg.llm_config_id = def.id
    }
  } catch {
    llmOptions.value = []
  }
}

const openCreateDlg = async () => {
  createDlg.visible = true
  await loadLlmOptions()
  if (!cfg.sourceKey && profileSources.value.length) {
    const prodMysql = profileSources.value.find(s => (s.engine || '').toLowerCase() === 'mysql' && s.host !== '127.0.0.1')
      || profileSources.value[0]
    cfg.sourceKey = `${(prodMysql.engine || 'mysql').toLowerCase()}:${prodMysql.id}`
    await onSourceChange()
  }
}

const startProfile = async () => {
  if (cfg.with_ai && !cfg.llm_config_id) {
    ElMessage.warning('请选择系统管理中已配置的大模型')
    return
  }
  running.value = true
  try {
    const res = await runDataProfile({
      ...parseSourceKey(),
      database_name: cfg.database_name,
      tables: cfg.tables,
      name: cfg.name,
      with_ai: cfg.with_ai,
      llm_config_id: cfg.with_ai ? cfg.llm_config_id : null,
    })
    ElMessage.success(res?.message || '探查完成')
    createDlg.visible = false
    await loadReports()
    if (res?.data?.id) {
      await openDetail(res.data.id)
      if (cfg.with_ai) activeTab.value = 'ai'
    }
  } finally {
    running.value = false
  }
}

const loadReports = async () => {
  loadingList.value = true
  try {
    const res = await listProfileReports()
    const rows = res?.data || []
    // 列表接口不一定返回 has_blueprint，用 agent_spec_yaml / ai_insight 标记
    reports.value = rows.map(r => ({
      ...r,
      has_blueprint: !!(r.has_blueprint || r.agent_spec_yaml || r.ai_insight),
    }))
  } finally {
    loadingList.value = false
  }
}

const openDetail = async (id) => {
  const res = await getProfileReport(id)
  activeReport.value = res?.data || null
  activeTab.value = 'tables'
  issueDimFilter.value = ''
  viewMode.value = 'detail'
}

const backToList = () => {
  viewMode.value = 'list'
  activeReport.value = null
}

const onDeleteReport = async (r) => {
  await ElMessageBox.confirm(`确认删除探查任务「${r.name}」？`, '删除确认', { type: 'warning' })
  await deleteProfileReport(r.id)
  if (activeReport.value?.id === r.id) {
    activeReport.value = null
    viewMode.value = 'list'
  }
  ElMessage.success('已删除')
  await loadReports()
}

const scoreTagType = (s) => (s >= 85 ? 'success' : s >= 65 ? 'warning' : 'danger')
const scoreClass = (s) => (s >= 85 ? 'ok' : s >= 65 ? 'warn' : 'err')
const formatNum = (n) => Number(n || 0).toLocaleString()

const copyMarkdown = async () => {
  try {
    await navigator.clipboard.writeText(activeReport.value?.markdown_text || '')
    ElMessage.success('已复制 Markdown 报告')
  } catch {
    ElMessage.warning('复制失败，请切换到原文标签手动复制')
  }
}

const _triggerDownload = (content, filename, mime) => {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

const downloadMarkdown = () => {
  if (!activeReport.value) return
  _triggerDownload(
    activeReport.value.markdown_text || '',
    `profile_${rpt.value.database_name || activeReport.value.id}.md`,
    'text/markdown;charset=utf-8'
  )
}

const downloadJson = () => {
  if (!activeReport.value) return
  _triggerDownload(
    JSON.stringify(rpt.value, null, 2),
    `profile_${rpt.value.database_name || activeReport.value.id}.json`,
    'application/json;charset=utf-8'
  )
}

const pickLlmForAnalyze = async () => {
  await loadLlmOptions()
  if (!llmOptions.value.length) {
    ElMessage.warning('系统管理中暂无可用模型，请先配置 LLM')
    return null
  }
  // 优先沿用报告内记录 / 新建任务所选 / 默认模型
  const prefer = rpt.value?.modeling_advice?.llm_config_id || cfg.llm_config_id
  if (prefer && llmOptions.value.some(m => m.id === prefer)) return prefer
  const def = llmOptions.value.find(m => Number(m.is_default) === 1) || llmOptions.value[0]
  return def?.id || null
}

const runAiAnalyze = async () => {
  if (!activeReport.value?.id) return
  const llmId = await pickLlmForAnalyze()
  if (!llmId) return
  aiAnalyzing.value = true
  try {
    const res = await aiAnalyzeProfileReport(activeReport.value.id, { llm_config_id: llmId })
    activeReport.value = res?.data || activeReport.value
    activeTab.value = 'ai'
    ElMessage.success(res?.message || 'AI 深度解读已生成')
    await loadReports()
  } finally {
    aiAnalyzing.value = false
  }
}

const copySpecYaml = async () => {
  try {
    await navigator.clipboard.writeText(activeReport.value?.agent_spec_yaml || '')
    ElMessage.success('已复制 pipeline_spec.yaml')
  } catch {
    ElMessage.warning('复制失败，请手动选中复制')
  }
}

const downloadSpecYaml = () => {
  if (!activeReport.value?.agent_spec_yaml) return
  _triggerDownload(
    activeReport.value.agent_spec_yaml,
    `pipeline_spec_${rpt.value.database_name || activeReport.value.id}.yaml`,
    'text/yaml;charset=utf-8'
  )
}

onMounted(async () => {
  const [srcRes] = await Promise.all([
    listDataSources({ page_size: 100 }),
    loadReports(),
    loadLlmOptions(),
  ])
  allSources.value = Array.isArray(srcRes?.data) ? srcRes.data : (srcRes?.data?.items || [])
})
</script>

<style scoped>
.profile-page { display: flex; flex-direction: column; gap: 14px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.5; }
.head-ops { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.detail-nav { margin-bottom: 2px; }

.kpi-row { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; }
.kpi-card { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 4px; }
.kpi-card span { font-size: 12px; color: var(--muted); }
.kpi-card strong { font-size: 22px; color: #0f172a; }
.kpi-card strong small { font-size: 12px; font-weight: 400; color: #64748b; }
.kpi-card strong.ok { color: #16a34a; }
.kpi-card strong.warn { color: #d97706; }
.kpi-card strong.err { color: #dc2626; }
.kpi-card strong.accent { color: #2563eb; }

.list-card { min-width: 0; }
.filter-bar { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
.src-cell { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.muted { font-size: 12px; color: #94a3b8; }
.dq-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; flex-wrap: wrap; }
.dq-dims { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.rule-catalog .muted { margin: 0 0 8px; line-height: 1.5; }
.modeling-meta { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; align-items: flex-start; margin-bottom: 8px; }
.modeling-flags { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.flow-hint { margin: 0 0 12px; font-size: 12px; color: #64748b; line-height: 1.5; }
.advice-item.clickable { cursor: pointer; transition: border-color .15s, background .15s; }
.advice-item.clickable:hover { border-color: #93c5fd; background: #f8fbff; }
.advice-main { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
.advice-main .arrow { color: #94a3b8; }
.advice-foot { margin-top: 6px; font-size: 12px; color: #2563eb; }
.ellipsis { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.detail-block { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; margin-bottom: 14px; }
.detail-row { display: grid; grid-template-columns: 64px 1fr; gap: 8px; font-size: 13px; margin-bottom: 6px; }
.detail-row span { color: #64748b; }
.clean-list { margin: 0 0 12px; padding-left: 18px; font-size: 13px; color: #334155; }
.mb-12 { margin-bottom: 12px; }
.plan-json { background: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 8px; font-size: 11px; max-height: 240px; overflow: auto; }
.mono-col { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
.txt-err { color: #dc2626; font-weight: 600; }
.txt-warn { color: #d97706; font-weight: 600; }
.txt-ok { color: #16a34a; font-weight: 600; }

.tbl-label-row { display: flex; justify-content: space-between; align-items: center; width: 100%; }
.tbl-opt { display: flex; justify-content: space-between; gap: 8px; width: 100%; }
.tbl-opt-sub { font-size: 11px; color: #94a3b8; max-width: 140px; overflow: hidden; text-overflow: ellipsis; }

.expand-box { padding: 10px 14px; background: #f8fafc; }
.expand-title { font-size: 12.5px; font-weight: 600; color: #334155; margin-bottom: 8px; }
.val-tag { margin: 2px 4px 2px 0; }

.layer-legend { display: flex; flex-wrap: wrap; gap: 10px 16px; margin-bottom: 12px; font-size: 12px; color: #475569; }
.legend-chip { display: inline-flex; align-items: center; gap: 6px; }
.layer-grid { display: grid; grid-template-columns: 1fr; gap: 12px; }
.layer-card { border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; background: #fff; }
.layer-card.layer-ods { border-left: 4px solid #64748b; }
.layer-card.layer-dwd { border-left: 4px solid #2563eb; }
.layer-card.layer-dim { border-left: 4px solid #16a34a; }
.layer-card.layer-dws { border-left: 4px solid #0ea5e9; }
.layer-card.layer-ads { border-left: 4px solid #d97706; }
.layer-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 4px; }
.layer-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.layer-title strong { font-size: 14px; color: #0f172a; }
.layer-sub { font-size: 12px; color: #64748b; }
.layer-count { font-size: 12px; color: #94a3b8; background: #f1f5f9; padding: 2px 8px; border-radius: 999px; }
.layer-desc { margin: 0 0 10px; font-size: 12.5px; color: #64748b; line-height: 1.5; }
.layer-empty { padding: 12px; text-align: center; font-size: 12px; color: #94a3b8; background: #f8fafc; border-radius: 6px; }
.advice-item { padding: 8px 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; margin-bottom: 8px; font-size: 12.5px; display: flex; flex-direction: column; gap: 2px; }
.advice-item:last-child { margin-bottom: 0; }

.md-preview { background: #0f172a; color: #e2e8f0; padding: 14px 16px; border-radius: 8px; font-size: 12px; line-height: 1.65; overflow: auto; max-height: 460px; white-space: pre-wrap; font-family: ui-monospace, Consolas, monospace; }
.ai-empty-box { padding: 24px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; font-size: 13px; color: #334155; }
.ai-empty-box ul { margin: 8px 0 14px 18px; line-height: 1.8; }
.ai-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.ai-card { border: 1px solid var(--line); border-radius: 8px; padding: 12px; background: #fff; display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.ai-card-hd { display: flex; justify-content: space-between; align-items: center; font-size: 13px; color: #0f172a; }
.ai-md { margin: 0; padding: 12px; background: #f8fafc; border-radius: 6px; font-size: 12.5px; line-height: 1.7; white-space: pre-wrap; font-family: inherit; max-height: 460px; overflow: auto; color: #1e293b; }
</style>
