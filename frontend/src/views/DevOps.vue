<template>
  <div class="ops-page">
    <div class="ops-head">
      <div>
        <h2>数据开发运维中心</h2>
        <p class="sub">
          对齐 Taier 离线运维中心：统一监控数据开发任务（MySQL / Hive / Doris）、离线同步（DataX）与 DAG 编排执行实例，支持日志诊断、SQL 回溯与一键重跑。
        </p>
      </div>
      <div class="ops-actions">
        <div class="auto-refresh">
          <span class="ar-label">自动刷新(15s)</span>
          <el-switch v-model="autoRefresh" size="small" />
        </div>
        <el-button size="small" :loading="loading" @click="loadAll">刷新</el-button>
        <el-button size="small" type="primary" @click="router.push('/dev/tasks')">去数据开发</el-button>
      </div>
    </div>

    <!-- 运维大盘统计卡（点击联动状态筛选） -->
    <div class="stat-grid">
      <div
        v-for="card in statCards"
        :key="card.key"
        class="stat-card"
        :class="[card.tone, { active: statusFilter === card.statusVal }]"
        @click="onCardClick(card)"
      >
        <div class="stat-label">{{ card.label }}</div>
        <div class="stat-val">{{ card.value }}</div>
        <div class="stat-sub">{{ card.sub }}</div>
      </div>
    </div>

    <el-card shadow="never">
      <el-tabs v-model="activeTab" @tab-change="onTabChange">
        <!-- Tab 1: 任务实例监控（对齐 Taier operation/task） -->
        <el-tab-pane label="任务实例监控" name="instances">
          <div class="filter-bar">
            <el-input
              v-model="keyword"
              size="small"
              placeholder="搜索任务名 / 大类 / 引擎 / 错误信息"
              clearable
              style="width:240px"
              @keyup.enter="loadInstances"
            />
            <el-select v-model="typeFilter" size="small" clearable placeholder="全部任务类型" style="width:140px" @change="loadInstances">
              <el-option label="数据开发" value="dev" />
              <el-option label="离线同步" value="sync" />
              <el-option label="DAG 编排" value="dag" />
            </el-select>
            <el-select v-model="wsFilter" size="small" clearable placeholder="全部开发大类" style="width:160px" @change="loadInstances">
              <el-option v-for="w in overview.workspaces || []" :key="w.id" :label="w.name" :value="w.id" />
            </el-select>
            <el-select v-model="statusFilter" size="small" clearable placeholder="全部状态" style="width:120px" @change="loadInstances">
              <el-option label="成功 (SUCCESS)" value="SUCCESS" />
              <el-option label="失败 (FAILED)" value="FAILED" />
              <el-option label="运行中 (RUNNING)" value="RUNNING" />
            </el-select>
            <el-button size="small" type="primary" @click="loadInstances">查询</el-button>
          </div>

          <el-table :data="instances" stripe border size="small" v-loading="loading">
            <el-table-column label="实例 ID" width="90">
              <template #default="{ row }"><code>#{{ row.run_id }}</code></template>
            </el-table-column>
            <el-table-column label="任务类型" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="typeTag(row.instance_type)" effect="plain">{{ row.type_label }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="task_name" label="任务名称" min-width="180" show-overflow-tooltip />
            <el-table-column prop="workspace_name" label="所属大类 / 域" width="140" show-overflow-tooltip />
            <el-table-column label="执行引擎" width="110">
              <template #default="{ row }">
                <el-tag size="small" effect="light">{{ row.engine }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="行数/节点" width="85">
              <template #default="{ row }">{{ row.affected_rows }}</template>
            </el-table-column>
            <el-table-column prop="elapsed_ms" label="耗时(ms)" width="90" />
            <el-table-column prop="trigger_by" label="触发方式" width="115" show-overflow-tooltip />
            <el-table-column prop="start_time" label="开始时间" width="160" />
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openDetail(row)">日志/详情</el-button>
                <el-button
                  link
                  type="success"
                  size="small"
                  :loading="rerunningUid === row.uid"
                  @click="onRerun(row.instance_type, row.task_id, row.uid)"
                >
                  重跑
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- Tab 2: 离线任务管理（对齐 Taier operation/schedule） -->
        <el-tab-pane label="离线任务清单" name="tasks">
          <div class="filter-bar">
            <el-input
              v-model="taskKw"
              size="small"
              placeholder="搜索任务名 / 目标表 / 路径"
              clearable
              style="width:240px"
              @keyup.enter="loadManagedTasks"
            />
            <el-select v-model="taskTypeFilter" size="small" clearable placeholder="全部任务类型" style="width:140px" @change="loadManagedTasks">
              <el-option label="数据开发" value="dev" />
              <el-option label="离线同步" value="sync" />
              <el-option label="DAG 编排" value="dag" />
            </el-select>
            <el-button size="small" type="primary" @click="loadManagedTasks">查询</el-button>
          </div>

          <el-table :data="managedTasks" stripe border size="small">
            <el-table-column label="类型" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="typeTag(row.task_type)" effect="plain">{{ row.type_label }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="任务名称" min-width="190" show-overflow-tooltip />
            <el-table-column prop="workspace_name" label="所属大类 / 域" width="150" show-overflow-tooltip />
            <el-table-column prop="engine" label="引擎" width="110" />
            <el-table-column prop="target" label="目标表 / 路径" min-width="170" show-overflow-tooltip />
            <el-table-column prop="schedule" label="调度策略" width="130" />
            <el-table-column label="最近状态" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.last_status)">{{ row.last_status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="last_rows" label="最近行数" width="85" />
            <el-table-column prop="last_run_time" label="最近运行时间" width="160" />
            <el-table-column label="操作" width="110" fixed="right">
              <template #default="{ row }">
                <el-button
                  link
                  type="success"
                  size="small"
                  :loading="rerunningUid === row.uid"
                  @click="onRerun(row.task_type, row.task_id, row.uid)"
                >
                  立即执行
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <!-- 详情抽屉：SQL / DataX JSON / 错误日志 / DAG 节点链 / 结果预览 -->
    <el-drawer v-model="detailVisible" :title="detailRow ? `实例 #${detailRow.run_id} · ${detailRow.task_name}` : '实例详情'" size="52%">
      <template v-if="detailRow">
        <el-descriptions :column="2" border size="small" style="margin-bottom:12px">
          <el-descriptions-item label="任务类型">{{ detailRow.type_label }}</el-descriptions-item>
          <el-descriptions-item label="执行引擎">{{ detailRow.engine }}</el-descriptions-item>
          <el-descriptions-item label="所属大类">{{ detailRow.workspace_name }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag size="small" :type="statusTag(detailRow.status)">{{ detailRow.status }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="开始时间">{{ detailRow.start_time || '-' }}</el-descriptions-item>
          <el-descriptions-item label="耗时">{{ detailRow.elapsed_ms }} ms</el-descriptions-item>
          <el-descriptions-item label="影响行数 / 节点">{{ detailRow.affected_rows }}</el-descriptions-item>
          <el-descriptions-item label="触发方式">{{ detailRow.trigger_by }}</el-descriptions-item>
        </el-descriptions>

        <el-alert v-if="detailRow.error_msg" :title="detailRow.error_msg" type="error" :closable="false" style="margin-bottom:12px" />

        <div v-if="detailRow.node_states?.length" class="sec-block">
          <div class="blk-title">DAG 节点执行链路</div>
          <div class="node-chain">
            <el-tag v-for="s in detailRow.node_states" :key="s.node_id" :type="statusTag(s.status)" style="margin:3px">
              {{ s.label }} · {{ s.status }}<template v-if="s.rows != null"> ({{ s.rows }}行)</template>
            </el-tag>
          </div>
        </div>

        <div v-if="detailRow.code_content" class="sec-block">
          <div class="blk-title">{{ detailRow.instance_type === 'sync' ? 'DataX Job JSON' : '执行 SQL 脚本' }}</div>
          <pre class="code-pre">{{ detailRow.code_content }}</pre>
        </div>

        <div v-if="detailRow.log_text" class="sec-block">
          <div class="blk-title">运行日志</div>
          <pre class="code-pre">{{ detailRow.log_text }}</pre>
        </div>

        <div v-if="detailRow.preview?.length" class="sec-block">
          <div class="blk-title">输出样例预览（前 {{ detailRow.preview.length }} 行）</div>
          <el-table :data="detailRow.preview" size="small" border max-height="260">
            <el-table-column v-for="c in Object.keys(detailRow.preview[0] || {})" :key="c" :prop="c" :label="c" min-width="110" show-overflow-tooltip />
          </el-table>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getDevOpsOverview, listDevOpsInstances, listDevOpsTasks, rerunDevOpsTask } from '@/api'

const router = useRouter()
const loading = ref(false)
const autoRefresh = ref(false)
let timer = null

const overview = reactive({ total: 0, success: 0, failed: 0, running: 0, today: 0, success_rate: 100, by_type: {}, workspaces: [] })
const activeTab = ref('instances')
const instances = ref([])
const managedTasks = ref([])

const keyword = ref('')
const typeFilter = ref('')
const wsFilter = ref(null)
const statusFilter = ref('')

const taskKw = ref('')
const taskTypeFilter = ref('')
const rerunningUid = ref('')

const detailVisible = ref(false)
const detailRow = ref(null)

const statusTag = (s) => ({ SUCCESS: 'success', RUNNING: 'warning', FAILED: 'danger' }[s] || 'info')
const typeTag = (t) => ({ dev: 'success', sync: 'primary', dag: 'warning' }[t] || 'info')

const statCards = computed(() => [
  { key: 'all', statusVal: '', label: '全部实例', value: overview.total, sub: `开发 ${overview.by_type?.dev || 0} · 同步 ${overview.by_type?.sync || 0} · DAG ${overview.by_type?.dag || 0}`, tone: 'neutral' },
  { key: 'succ', statusVal: 'SUCCESS', label: '执行成功', value: overview.success, sub: `成功率 ${overview.success_rate}%`, tone: 'ok' },
  { key: 'fail', statusVal: 'FAILED', label: '执行失败', value: overview.failed, sub: '点击快速定位失败实例', tone: 'err' },
  { key: 'run', statusVal: 'RUNNING', label: '运行中', value: overview.running, sub: '实时追踪中', tone: 'warn' },
  { key: 'today', statusVal: '', label: '今日执行', value: overview.today, sub: '含手动与调度触发', tone: 'info' },
])

const onCardClick = (card) => {
  statusFilter.value = card.statusVal
  activeTab.value = 'instances'
  loadInstances()
}

const loadOverview = async () => {
  const res = await getDevOpsOverview()
  Object.assign(overview, res.data || {})
}

const loadInstances = async () => {
  loading.value = true
  try {
    const res = await listDevOpsInstances({
      instance_type: typeFilter.value || undefined,
      status: statusFilter.value || undefined,
      workspace_id: wsFilter.value || undefined,
      keyword: keyword.value || undefined,
      limit: 100,
    })
    instances.value = res.data || []
  } finally {
    loading.value = false
  }
}

const loadManagedTasks = async () => {
  const res = await listDevOpsTasks({
    task_type: taskTypeFilter.value || undefined,
    keyword: taskKw.value || undefined,
  })
  managedTasks.value = res.data || []
}

const loadAll = async () => {
  await Promise.all([loadOverview(), loadInstances(), loadManagedTasks()])
}

const onTabChange = (tab) => {
  if (tab === 'tasks') loadManagedTasks()
  else loadInstances()
}

const openDetail = (row) => {
  detailRow.value = row
  detailVisible.value = true
}

const onRerun = async (taskType, taskId, uid) => {
  rerunningUid.value = uid
  try {
    const res = await rerunDevOpsTask({ task_type: taskType, task_id: taskId })
    if (res.data?.status === 'SUCCESS') {
      ElMessage.success('重跑执行成功')
    } else {
      ElMessage.error(res.data?.error_msg || '重跑执行失败')
    }
    await loadAll()
  } finally {
    rerunningUid.value = ''
  }
}

watch(autoRefresh, (val) => {
  if (timer) { clearInterval(timer); timer = null }
  if (val) timer = setInterval(loadAll, 15000)
})

onMounted(loadAll)
onUnmounted(() => { if (timer) clearInterval(timer) })
</script>

<style scoped>
.ops-page { display: flex; flex-direction: column; gap: 14px; }
.ops-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.ops-head h2 { margin: 0 0 4px; font-size: 20px; }
.sub { margin: 0; color: #64748b; font-size: 13px; }
.ops-actions { display: flex; align-items: center; gap: 10px; }
.auto-refresh { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #475569; }

.stat-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; }
.stat-card {
  background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 14px;
  cursor: pointer; transition: all .15s;
}
.stat-card:hover { border-color: #93c5fd; transform: translateY(-1px); }
.stat-card.active { border-color: #2563eb; background: #eff6ff; }
.stat-card.ok .stat-val { color: #16a34a; }
.stat-card.err .stat-val { color: #dc2626; }
.stat-card.warn .stat-val { color: #d97706; }
.stat-card.info .stat-val { color: #2563eb; }
.stat-label { font-size: 12px; color: #64748b; }
.stat-val { font-size: 24px; font-weight: 700; margin: 4px 0 2px; color: #0f172a; }
.stat-sub { font-size: 11px; color: #94a3b8; }

.filter-bar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
.sec-block { margin-bottom: 14px; }
.blk-title { font-weight: 600; font-size: 13px; color: #334155; margin-bottom: 6px; }
.code-pre { background: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 6px; font-size: 12px; overflow: auto; max-height: 280px; margin: 0; white-space: pre-wrap; word-break: break-all; }
</style>
