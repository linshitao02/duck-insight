<template>
  <div class="ask-page">
    <div class="page-head">
      <div>
        <h2>智能问数 · Data Agent</h2>
        <p>自然语言问数，经语义术语约束、Doris 指标视图白名单、sqlglot AST 守卫与行级门店权限过滤后，返回图表、标准口径说明与可展开 SQL。</p>
      </div>
      <div class="head-ops">
        <el-tag :type="ctx.policy ? 'success' : 'danger'" effect="light">
          {{ policyBadge }}
        </el-tag>
        <el-button size="small" @click="openAudit">问数审计日志</el-button>
        <el-button size="small" @click="resetSession">新会话</el-button>
      </div>
    </div>

    <div class="ask-shell">
      <!-- 左侧：多会话列表 + 示例问题 & 可问指标速查 -->
      <aside class="ask-side">
        <div class="side-block">
          <div class="side-title-row">
            <span class="side-title" style="margin-bottom:0">历史会话（{{ sessions.length }}）</span>
            <el-button link type="primary" size="small" @click="onNewSession">+ 新建</el-button>
          </div>
          <div v-if="!sessions.length" class="muted">暂无历史会话，提问后自动保存</div>
          <div v-else class="session-list">
            <div
              v-for="s in sessions"
              :key="s.session_id"
              class="session-item"
              :class="{ active: s.session_id === sessionId }"
              @click="selectSession(s.session_id)"
            >
              <div class="session-title" :title="s.title">{{ s.title || '新会话' }}</div>
              <div class="session-meta">
                <span>{{ s.message_count || 0 }} 条</span>
                <button class="sess-del" title="删除会话" @click.stop="onDeleteSession(s)">×</button>
              </div>
            </div>
          </div>
        </div>
      </aside>

      <!-- 右侧：主对话区 -->
      <section class="ask-main">
        <div ref="scrollRef" class="msg-list">
          <div v-if="!turns.length" class="empty-hero">
            <h3>向 Data Agent 提问电商实时经营数据</h3>
            <p>所有查询仅走 Apache Doris 指标视图（<code>ads_metric_*</code>），严禁直连业务库，自动注入当前用户的门店行权限。</p>
            <div class="hero-pills">
              <el-button v-for="q in heroQuestions" :key="q" round size="small" @click="sendQuestion(q)">{{ q }}</el-button>
            </div>
          </div>

          <div v-for="(turn, idx) in turns" :key="idx" class="turn">
            <!-- 用户提问 -->
            <div class="user-bubble">
              <span class="u-avatar">{{ userInitial }}</span>
              <div class="u-text">{{ turn.question }}</div>
            </div>

            <!-- Agent 回答 -->
            <div class="agent-card" :class="{ blocked: turn.result?.blocked }">
              <div v-if="turn.loading" class="loading-row">
                <el-icon class="is-loading"><Loading /></el-icon>
                <span>正在执行语义解析、sqlglot 安全校验与 Doris 只读查询...</span>
              </div>

              <!-- 权限 / 语义 / SQL 守卫拦截卡片 -->
              <template v-else-if="turn.result?.blocked">
                <div class="blocked-head">
                  <el-tag type="danger" effect="dark">已拦截 · 审计 #{{ turn.result.record_id }}</el-tag>
                  <strong>{{ turn.result.block_reason }}</strong>
                </div>
                <div v-if="turn.result.available_metrics?.length" class="avail-box">
                  <span>当前账号可问指标：</span>
                  <el-tag
                    v-for="m in turn.result.available_metrics"
                    :key="m.code"
                    size="small"
                    effect="plain"
                    class="click-tag"
                    @click="sendQuestion(`各渠道${m.name}对比`)"
                  >
                    {{ m.name }} ({{ m.code }})
                  </el-tag>
                </div>
              </template>

              <!-- 正常查询结果 -->
              <template v-else-if="turn.result">
                <!-- 1. 语义与安全追踪条 -->
                <div class="trace-bar">
                  <el-tag v-if="turn.result.is_standard_metric !== false" size="small" type="primary" effect="dark">
                    通道 A · 标准指标：{{ turn.result.metric?.name }} (v{{ turn.result.metric?.version }})
                  </el-tag>
                  <el-tag v-else size="small" type="warning" effect="dark">
                    通道 B · 非标准口径探索：{{ turn.result.explore_table?.display_name || turn.result.explore_table?.table_name }}
                  </el-tag>
                  <el-tag size="small" type="success" effect="plain">
                    {{ turn.result.is_standard_metric !== false ? `视图：${turn.result.metric?.view_name}` : `白名单表：${turn.result.explore_table?.table_name} (${turn.result.dialect || 'doris'})` }}
                  </el-tag>
                  <el-tag size="small" type="warning" effect="plain">
                    行权限：{{ turn.result.policy?.injected_filter }}
                  </el-tag>
                  <el-tag size="small" type="info" effect="plain">
                    AST 守卫通过 · {{ turn.result.row_count }} 行 · {{ turn.result.elapsed_ms }}ms
                  </el-tag>
                </div>

                <!-- 2. 数据解读 -->
                <div class="summary-text">{{ turn.result.summary }}</div>

                <!-- 3. 标准口径说明卡 或 白名单探索追踪卡 -->
                <div v-if="turn.result.is_standard_metric !== false && turn.result.metric" class="note-card">
                  <div class="note-head">
                    <strong>口径说明（{{ turn.result.metric?.name }}）</strong>
                    <el-tag
                      v-for="tag in (turn.result.metric?.caliber_tags || [])"
                      :key="tag"
                      size="small"
                      type="info"
                      class="caliber-tag-ask"
                    >
                      {{ tag }}
                    </el-tag>
                  </div>
                  <p>{{ turn.result.metric?.note }}</p>
                </div>
                <div v-else-if="turn.result.explore_table" class="note-card explore-note">
                  <div class="note-head">
                    <strong>非标准口径 · 白名单有注释表探索（{{ turn.result.explore_table.table_name }}）</strong>
                    <el-tag size="small" type="warning">
                      混合召回 Top-{{ turn.result.table_retrieval?.top_k || 3 }} / 共 {{ turn.result.table_retrieval?.total_indexed || 0 }} 表 · 方言：{{ turn.result.dialect || 'doris' }}
                    </el-tag>
                  </div>
                  <p>{{ turn.result.explore_table.comment }}</p>
                  <div v-if="turn.result.table_retrieval?.recalled_tables?.length" class="recall-chips">
                    <span>混合召回候选：</span>
                    <el-tag
                      v-for="rt in turn.result.table_retrieval.recalled_tables"
                      :key="rt.table_name"
                      size="small"
                      :type="rt.table_name === turn.result.explore_table.table_name ? 'success' : 'info'"
                      effect="plain"
                    >
                      {{ rt.table_name }} (混合 {{ rt.hybrid_score }} = 词 {{ rt.keyword_score }} + 向量 {{ rt.vector_score }})
                    </el-tag>
                  </div>
                  <div v-if="turn.result.joins?.length" class="recall-chips join-chips">
                    <span>多表 JOIN（白名单关系）：</span>
                    <el-tag v-for="(j, idx) in turn.result.joins" :key="idx" size="small" type="warning" effect="plain">
                      {{ j.type }} JOIN {{ j.table }} ON {{ j.on }}
                    </el-tag>
                  </div>
                  <div v-if="turn.result.tables_used?.length > 1" class="recall-chips">
                    <span>涉及表：</span>
                    <el-tag v-for="t in turn.result.tables_used" :key="t" size="small" effect="plain">{{ t }}</el-tag>
                  </div>
                </div>

                <!-- 4. 图表与数据表切换区 -->
                <div class="viz-box">
                  <div class="viz-head">
                    <span>{{ turn.result.chart?.title }}</span>
                    <div class="viz-tools">
                      <el-radio-group v-if="turn.result.chart?.type !== 'kpi'" v-model="turn.chartType" size="small" @change="renderTurnChart(idx)">
                        <el-radio-button label="bar">柱状图</el-radio-button>
                        <el-radio-button label="line">折线图</el-radio-button>
                        <el-radio-button label="pie">饼图</el-radio-button>
                        <el-radio-button label="table">数据表</el-radio-button>
                      </el-radio-group>
                    </div>
                  </div>

                  <!-- KPI 单值大卡 -->
                  <div v-if="turn.result.chart?.type === 'kpi'" class="kpi-hero">
                    <span class="kpi-label">{{ turn.result.metric?.name || turn.result.chart?.title }}</span>
                    <strong class="kpi-val">
                      {{ formatNum(turn.result.rows?.[0]?.[turn.result.chart?.y || 'metric_value'], turn.result.metric?.unit) }}
                    </strong>
                    <small>{{ turn.result.policy?.injected_filter }}</small>
                  </div>

                  <!-- 明细表 -->
                  <el-table v-else-if="turn.chartType === 'table'" :data="turn.result.rows || []" size="small" border max-height="280">
                    <el-table-column v-for="col in turn.result.columns" :key="col" :prop="col" :label="colLabel(col, turn.result.metric)" />
                  </el-table>

                  <!-- ECharts 图表 -->
                  <div v-else :ref="el => setChartEl(idx, el)" class="chart-canvas" />
                </div>

                <!-- 5. 可展开受控 SQL 与 Query Plan JSON（默认折叠） -->
                <div class="sql-box">
                  <div class="sql-toggle" @click="turn.showSql = !turn.showSql">
                    <span>{{ turn.showSql ? '▼ 收起受控 SQL（已通过 sqlglot AST 白名单与行权限改写）' : '▶ 展开查看受控执行 SQL' }}</span>
                    <div>
                      <el-button v-if="turn.result.query_plan" link type="warning" size="small" @click.stop="turn.showPlan = !turn.showPlan">
                        {{ turn.showPlan ? '收起 Query Plan JSON' : '查看 Query Plan JSON' }}
                      </el-button>
                      <el-button link type="primary" size="small" @click.stop="copySql(turn.result.sql)">复制 SQL</el-button>
                    </div>
                  </div>
                  <pre v-if="turn.showPlan && turn.result.query_plan" class="sql-code plan-code">{{ JSON.stringify(turn.result.query_plan, null, 2) }}</pre>
                  <pre v-if="turn.showSql" class="sql-code">{{ turn.result.sql }}</pre>
                </div>

                <!-- 6. 推荐追问 -->
                <div v-if="turn.result.followups?.length" class="followups">
                  <span class="f-label">推荐追问：</span>
                  <el-button v-for="fq in turn.result.followups" :key="fq" size="small" plain round @click="sendQuestion(fq)">
                    {{ fq }}
                  </el-button>
                </div>
              </template>
            </div>
          </div>
        </div>

        <!-- 底部输入框 -->
        <div class="composer">
          <el-input
            v-model="inputText"
            placeholder="输入中文业务问题，例如：各渠道净 GMV 对比 / 各渠道退款率是多少 / 查询门店 3 的净 GMV"
            clearable
            size="large"
            @keyup.enter="sendQuestion()"
          />
          <el-button type="primary" size="large" :loading="sending" @click="sendQuestion()">提问</el-button>
        </div>
      </section>
    </div>

    <!-- 问数审计日志抽屉 -->
    <el-drawer v-model="audit.visible" title="Data Agent 问数审计日志（ask_record）" size="68%" destroy-on-close>
      <div class="audit-bar">
        <el-switch v-if="isAdmin" v-model="audit.allUsers" active-text="查看全部用户（含越权拦截）" @change="loadAudit" />
        <el-button size="small" @click="loadAudit">刷新</el-button>
      </div>
      <el-table :data="audit.rows" size="small" border stripe max-height="620">
        <el-table-column prop="id" label="#" width="60" />
        <el-table-column prop="username" label="用户" width="95" />
        <el-table-column prop="user_role" label="角色" width="80" />
        <el-table-column prop="question" label="问题" min-width="180" show-overflow-tooltip />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.blocked ? 'danger' : 'success'" size="small">{{ row.blocked ? '已拦截' : '通过' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="metric_code" label="指标" width="110" />
        <el-table-column label="最终 SQL / 拦截原因" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">{{ row.blocked ? row.block_reason : row.final_sql }}</template>
        </el-table-column>
        <el-table-column prop="elapsed_ms" label="耗时ms" width="80" />
        <el-table-column prop="create_time" label="时间" width="160" />
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import * as echarts from 'echarts'
import { useUserStore } from '@/stores/user'
import {
  getAskContext, askDataAgent, listAskHistory,
  listAskSessions, createAskSession, getAskSession, deleteAskSession,
} from '@/api'

const userStore = useUserStore()
const isAdmin = computed(() => userStore.user?.role === 'admin')
const userInitial = computed(() => (userStore.user?.nickname || userStore.user?.username || 'U').slice(0, 1))

const ctx = reactive({ user: null, policy: null, metrics: [], examples: [] })
const policyBadge = computed(() => {
  if (!ctx.policy) return '未授权问数'
  const stores = ctx.policy.all_stores ? '全部门店' : `仅门店 ${(ctx.policy.store_ids || []).join(',')}`
  return `${ctx.policy.scope_name} · ${stores}`
})

const heroQuestions = ['各渠道净 GMV 对比', '各渠道退款率是多少', '最近 30 天每日净 GMV 趋势', '各门店支付订单数排行']

const LAST_SESSION_KEY = 'duck_ask_last_session_id'
const sessions = ref([])
const sessionId = ref('')
const inputText = ref('')
const sending = ref(false)
const turns = ref([])
const scrollRef = ref(null)

const chartEls = new Map()
const chartInstances = new Map()

const setChartEl = (idx, el) => {
  if (el) chartEls.set(idx, el)
}

const colLabel = (col, metric) => {
  if (col === 'dt') return '日期'
  if (col === 'channel') return '渠道'
  if (col === 'store_id') return '门店 ID'
  if (col === 'category_id') return '品类 ID'
  if (col === 'metric_value') return `${metric?.name || '指标值'} (${metric?.unit || ''})`
  return col
}

const formatNum = (val, unit) => {
  if (val === null || val === undefined) return '-'
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  if (unit === '%') return `${n.toFixed(2)}%`
  if (unit === '单' || unit === '件') return `${Math.round(n).toLocaleString()} ${unit}`
  return `${n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${unit || ''}`.trim()
}

const renderTurnChart = async (idx) => {
  await nextTick()
  const turn = turns.value[idx]
  if (!turn?.result || turn.result.blocked || turn.chartType === 'table' || turn.result.chart?.type === 'kpi') return
  const el = chartEls.get(idx)
  if (!el) return
  let inst = chartInstances.get(idx)
  if (inst) inst.dispose()
  inst = echarts.init(el)
  chartInstances.set(idx, inst)

  const rows = turn.result.rows || []
  const xCol = turn.result.chart?.x || 'channel'
  const yCol = turn.result.chart?.y || 'metric_value'
  const unit = turn.result.metric?.unit || ''
  const xLabels = rows.map(r => {
    if (xCol === 'store_id' && r.store_label) return r.store_label
    if (xCol === 'category_id' && r.category_label) return r.category_label
    return String(r[xCol] ?? '')
  })
  const yVals = rows.map(r => Number(r[yCol] ?? 0))

  let option
  if (turn.chartType === 'pie') {
    option = {
      tooltip: { trigger: 'item', formatter: `{b}: {c} ${unit} ({d}%)` },
      legend: { bottom: 0 },
      series: [{
        type: 'pie',
        radius: ['38%', '68%'],
        data: xLabels.map((name, i) => ({ name, value: yVals[i] })),
      }],
    }
  } else {
    option = {
      tooltip: { trigger: 'axis' },
      grid: { left: 56, right: 24, top: 24, bottom: 40 },
      xAxis: { type: 'category', data: xLabels, axisLabel: { rotate: xLabels.length > 8 ? 30 : 0 } },
      yAxis: { type: 'value', name: unit },
      series: [{
        name: turn.result.metric?.name || '指标',
        type: turn.chartType === 'line' ? 'line' : 'bar',
        smooth: turn.chartType === 'line',
        barMaxWidth: 42,
        itemStyle: { color: '#1d6fd8', borderRadius: turn.chartType === 'bar' ? [6, 6, 0, 0] : 0 },
        areaStyle: turn.chartType === 'line' ? { color: 'rgba(29,111,216,0.12)' } : undefined,
        data: yVals,
      }],
    }
  }
  inst.setOption(option)
}

const sendQuestion = async (preset = '') => {
  const q = (preset || inputText.value || '').trim()
  if (!q || sending.value) return
  if (!preset) inputText.value = ''
  sending.value = true
  const turn = reactive({ question: q, loading: true, result: null, showSql: false, chartType: 'bar' })
  turns.value.push(turn)
  const idx = turns.value.length - 1
  await nextTick()
  if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight

  try {
    const res = await askDataAgent({ question: q, session_id: sessionId.value || undefined })
    turn.result = res.data
    if (res.data?.session_id) {
      sessionId.value = res.data.session_id
      localStorage.setItem(LAST_SESSION_KEY, sessionId.value)
    }
    turn.chartType = res.data?.chart?.type || 'bar'
    turn.loading = false
    if (!res.data?.blocked && res.data?.chart?.type !== 'kpi') {
      await renderTurnChart(idx)
    }
    await loadSessions()
  } catch (e) {
    turn.loading = false
    turn.result = { blocked: true, block_reason: e?.message || '问数请求失败', available_metrics: [] }
  } finally {
    sending.value = false
    await nextTick()
    if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
  }
}

const copySql = async (sql) => {
  try {
    await navigator.clipboard.writeText(sql || '')
    ElMessage.success('已复制受控 SQL')
  } catch {
    ElMessage.info('请手动选中复制')
  }
}

const disposeAllCharts = () => {
  for (const inst of chartInstances.values()) inst.dispose()
  chartInstances.clear()
}

const loadSessions = async () => {
  try {
    const res = await listAskSessions({ limit: 50 })
    sessions.value = res.data || []
  } catch {
    sessions.value = []
  }
}

const selectSession = async (sid) => {
  if (!sid) return
  disposeAllCharts()
  sessionId.value = sid
  localStorage.setItem(LAST_SESSION_KEY, sid)
  try {
    const res = await getAskSession(sid)
    const rawTurns = res.data?.turns || []
    turns.value = rawTurns.map(t => reactive({
      question: t.question,
      loading: false,
      result: t.result,
      showSql: false,
      showPlan: false,
      chartType: t.result?.chart?.type || 'bar',
    }))
    await nextTick()
    for (let i = 0; i < turns.value.length; i++) {
      const r = turns.value[i].result
      if (r && !r.blocked && r.chart?.type !== 'kpi' && (r.rows || []).length) {
        await renderTurnChart(i)
      }
    }
    if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
  } catch (e) {
    ElMessage.error(e?.message || '加载会话失败')
  }
}

const onNewSession = async () => {
  disposeAllCharts()
  const res = await createAskSession({ title: '新会话' })
  const sid = res.data?.session_id || ''
  sessionId.value = sid
  turns.value = []
  if (sid) localStorage.setItem(LAST_SESSION_KEY, sid)
  await loadSessions()
}

const onDeleteSession = async (s) => {
  await deleteAskSession(s.session_id)
  if (sessionId.value === s.session_id) {
    disposeAllCharts()
    sessionId.value = ''
    turns.value = []
    localStorage.removeItem(LAST_SESSION_KEY)
  }
  await loadSessions()
  if (!sessionId.value && sessions.value.length) {
    await selectSession(sessions.value[0].session_id)
  }
}

const resetSession = () => onNewSession()

const audit = reactive({ visible: false, allUsers: false, rows: [] })
const loadAudit = async () => {
  const res = await listAskHistory({ limit: 80, all: audit.allUsers ? 1 : 0 })
  audit.rows = res.data || []
}
const openAudit = async () => {
  audit.visible = true
  await loadAudit()
}

onMounted(async () => {
  const [ctxRes] = await Promise.all([getAskContext(), loadSessions()])
  Object.assign(ctx, ctxRes.data || {})
  const saved = localStorage.getItem(LAST_SESSION_KEY)
  const target = sessions.value.find(s => s.session_id === saved) || sessions.value[0]
  if (target) {
    await selectSession(target.session_id)
  }
})

onBeforeUnmount(() => {
  for (const inst of chartInstances.values()) inst.dispose()
  chartInstances.clear()
})
</script>

<style scoped>
.ask-page { display: flex; flex-direction: column; gap: 12px; height: calc(100vh - 106px); }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); }
.head-ops { display: flex; align-items: center; gap: 8px; }
.ask-shell { flex: 1; min-height: 0; display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 14px; }
@media (max-width: 1120px) {
  .ask-shell { grid-template-columns: 1fr; }
  .ask-side { max-height: 180px; }
}
.ask-side { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 14px; overflow: auto; display: flex; flex-direction: column; gap: 16px; }
.side-title { font-size: 12px; font-weight: 700; color: #475569; margin-bottom: 8px; }
.side-title-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.session-list { display: flex; flex-direction: column; gap: 4px; max-height: 220px; overflow: auto; }
.session-item { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 7px 9px; border-radius: 8px; border: 1px solid transparent; cursor: pointer; font-size: 12px; color: #334155; background: #f8fafc; }
.session-item:hover { border-color: #cbd5e1; background: #f1f5f9; }
.session-item.active { border-color: #3b82f6; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.session-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.session-meta { display: flex; align-items: center; gap: 4px; font-size: 11px; color: #94a3b8; flex-shrink: 0; }
.sess-del { border: none; background: transparent; color: #94a3b8; cursor: pointer; font-size: 14px; line-height: 1; padding: 0 2px; }
.sess-del:hover { color: #ef4444; }
.ask-main { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.msg-list { flex: 1; overflow: auto; padding: 18px 20px; display: flex; flex-direction: column; gap: 18px; }
.empty-hero { margin: auto; text-align: center; max-width: 560px; padding: 28px 12px; }
.empty-hero h3 { margin: 0 0 8px; font-size: 18px; }
.empty-hero p { margin: 0 0 16px; color: var(--muted); font-size: 13px; line-height: 1.6; }
.hero-pills { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }

.turn { display: flex; flex-direction: column; gap: 10px; }
.user-bubble { display: flex; align-items: center; gap: 10px; justify-content: flex-end; }
.u-avatar { width: 28px; height: 28px; border-radius: 50%; background: #1d6fd8; color: #fff; display: grid; place-items: center; font-size: 12px; font-weight: 700; order: 2; }
.u-text { background: #1d6fd8; color: #fff; padding: 10px 14px; border-radius: 12px 12px 2px 12px; font-size: 14px; max-width: 75%; }

.agent-card { border: 1px solid var(--line); background: #fff; border-radius: 12px; padding: 14px 16px; display: flex; flex-direction: column; gap: 12px; }
.agent-card.blocked { border-color: #fca5a5; background: #fef2f2; }
.loading-row { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 13px; }
.blocked-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; color: #991b1b; }
.avail-box { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; color: #475569; }
.click-tag { cursor: pointer; }

.trace-bar { display: flex; gap: 6px; flex-wrap: wrap; }
.summary-text { font-size: 14px; line-height: 1.7; color: #0f172a; font-weight: 500; }
.note-card { background: #f8fafc; border-left: 3px solid #1d6fd8; border-radius: 6px; padding: 10px 12px; }
.note-card.explore-note { background: #fffbeb; border-left-color: #d97706; }
.recall-chips { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 8px; font-size: 12px; color: #78350f; }
.note-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; font-size: 13px; flex-wrap: wrap; }
.caliber-tag-ask { margin: 0; }
.note-card p { margin: 0; font-size: 12px; color: #475569; line-height: 1.6; }

.viz-box { border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; background: #fff; }
.viz-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 13px; font-weight: 600; }
.chart-canvas { width: 100%; height: 270px; }
.kpi-hero { padding: 18px 12px; text-align: center; display: flex; flex-direction: column; gap: 4px; }
.kpi-label { font-size: 13px; color: var(--muted); }
.kpi-val { font-size: 32px; color: #1d6fd8; letter-spacing: -0.02em; }

.sql-box { border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; }
.sql-toggle { background: #f8fafc; padding: 8px 12px; font-size: 12px; color: #334155; cursor: pointer; display: flex; justify-content: space-between; align-items: center; }
.sql-code { margin: 0; background: #0f172a; color: #e2e8f0; padding: 12px; font-size: 12px; line-height: 1.6; overflow: auto; white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.sql-code.plan-code { background: #1e293b; border-bottom: 1px solid #334155; color: #fde68a; }

.followups { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.f-label { font-size: 12px; color: var(--muted); }
.composer { display: flex; gap: 10px; padding: 12px 16px; border-top: 1px solid var(--line); background: #f8fafc; }
.audit-bar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.muted { font-size: 12px; color: var(--muted); }
</style>
