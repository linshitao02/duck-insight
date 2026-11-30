<template>
  <div class="ddag-page">
    <div class="page-head">
      <div>
        <h2>数据开发 DAG 编排（同步 + 开发联合调度）</h2>
        <p>独立于模型训练 DAG。从左侧拖入「离线同步任务 (DataX)」和各开发大类的「数据开发任务」连线编排，支持滚轮缩放与左键拖拽画布、本地拓扑执行及一键推送 DolphinScheduler。</p>
      </div>
      <div class="head-ops">
        <el-tag :type="status.dolphinscheduler?.ok ? 'success' : 'warning'" effect="light">
          DolphinScheduler: {{ status.dolphinscheduler?.ok ? '在线' : '未就绪' }}
        </el-tag>
        <el-button v-if="status.dolphinscheduler?.url" size="small" tag="a" :href="status.dolphinscheduler.url" target="_blank">
          打开 DolphinScheduler UI
        </el-button>
        <el-button type="primary" size="small" @click="newDag">+ 新建数据开发 DAG</el-button>
      </div>
    </div>

    <div class="ddag-shell">
      <!-- 左侧：DAG 列表 + 可拖拽任务库 -->
      <aside class="left-col">
        <div class="box">
          <div class="box-title">数据开发 DAG 列表（{{ dags.length }}）</div>
          <div v-if="!dags.length" class="muted">暂无 DAG，点击右上角新建</div>
          <div class="dag-list">
            <div v-for="d in dags" :key="d.id" class="dag-item" :class="{ active: current.id === d.id }" @click="selectDag(d)">
              <div class="di-name">{{ d.name }}</div>
              <div class="di-sub">
                <span>{{ (d.nodes || []).length }} 节点 · {{ d.scheduler_engine === 'dolphinscheduler' ? 'DS' : '本地' }}</span>
                <el-tag size="small" :type="statusTag(d.last_status)">{{ d.last_status || 'IDLE' }}</el-tag>
              </div>
            </div>
          </div>
        </div>

        <div class="box" style="flex:1;overflow:auto">
          <div class="box-title">拖拽任务入画布</div>
          <div class="cat-sub">离线同步任务（DataX）</div>
          <div v-if="!catalog.sync_tasks.length" class="muted">请先在「离线数据同步」创建任务</div>
          <div
            v-for="t in catalog.sync_tasks"
            :key="'s-' + t.ref_id"
            class="cat-item sync"
            draggable="true"
            @dragstart="onDragTask($event, t)"
          >
            <strong>{{ t.label }}</strong>
            <div class="cat-meta">{{ t.sub }}</div>
          </div>

          <div class="cat-sub" style="margin-top:10px">数据开发任务（按开发大类 / 引擎）</div>
          <div v-if="!catalog.dev_tasks.length" class="muted">请先在「数据开发任务」创建任务</div>
          <div
            v-for="t in catalog.dev_tasks"
            :key="'d-' + t.ref_id"
            class="cat-item dev"
            draggable="true"
            @dragstart="onDragTask($event, t)"
          >
            <strong>{{ t.label }}</strong>
            <div class="cat-meta">{{ t.sub }}</div>
          </div>
        </div>
      </aside>

      <!-- 右侧画布 + 运行态 -->
      <section class="right-col">
        <div class="toolbar">
          <el-input v-model="current.name" size="small" placeholder="DAG 名称（如：电商每日 T+1 入仓与加工）" style="width:240px" />
          <el-input v-model="current.schedule_cron" size="small" placeholder="Cron 如 0 0 2 * * ?" style="width:160px" />
          <el-switch v-model="current.schedule_enabled" active-text="定时" size="small" />
          <div style="flex:1" />
          <el-button size="small" type="primary" @click="onSave">保存编排</el-button>
          <el-button v-if="current.id" size="small" type="success" :loading="running" @click="onRun">立即执行</el-button>
          <el-button v-if="current.id" size="small" type="warning" :loading="pushing" @click="onPushDs">推送 DolphinScheduler</el-button>
          <el-button v-if="current.id" size="small" type="danger" plain @click="onDelete">删除</el-button>
        </div>

        <div v-if="current.ds_process_code" class="ds-bar">
          已同步至 DolphinScheduler：项目 <code>{{ current.ds_project_code }}</code> / 工作流 <code>{{ current.ds_process_code }}</code>
        </div>

        <!-- 拖拽画布（支持滚轮缩放 + 左键拖拽平移） -->
        <div
          ref="stageRef"
          class="dag-stage"
          :class="{ 'drag-over': isDragOver, panning: isPanning }"
          @dragover.prevent="isDragOver = true"
          @dragleave="isDragOver = false"
          @drop="onDropTask"
          @wheel.prevent="onStageWheel"
          @mousedown="onStageMouseDown"
          @mousemove="onStageMove"
          @mouseup="onStageMouseUp"
          @mouseleave="onStageMouseUp"
        >
          <div class="zoom-bar" @mousedown.stop>
            <button class="z-btn" @click="adjustZoom(-0.15)">−</button>
            <span class="z-pct">{{ Math.round(viewport.scale * 100) }}%</span>
            <button class="z-btn" @click="adjustZoom(0.15)">+</button>
            <button class="z-btn" @click="resetViewport">重置</button>
          </div>

          <div v-if="!current.nodes.length" class="stage-empty">
            按住左键从左侧拖拽「离线同步任务」或「数据开发任务」到此处松开；滚轮缩放画布，空白处按住左键平移。
          </div>

          <div
            class="dag-viewport"
            :style="{ transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.scale})` }"
          >
            <svg class="edge-svg" width="3200" height="2400">
              <defs>
                <marker id="ddag-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
                  <path d="M0,0 L0,6 L8,3 z" fill="#475569" />
                </marker>
              </defs>
              <g v-for="(e, idx) in current.edges" :key="idx" @click.stop="current.edges.splice(idx, 1)" style="cursor:pointer">
                <line
                  :x1="centerOf(e.source).x"
                  :y1="centerOf(e.source).y"
                  :x2="centerOf(e.target).x"
                  :y2="centerOf(e.target).y"
                  stroke="#475569"
                  stroke-width="2"
                  marker-end="url(#ddag-arrow)"
                />
              </g>
            </svg>

            <div
              v-for="n in current.nodes"
              :key="n.id"
              class="dag-node"
              :class="[n.type, { linking: linkFrom === n.id }]"
              :style="{ left: n.x + 'px', top: n.y + 'px' }"
              @mousedown.stop="startMove($event, n)"
              @click.stop="onNodeClick(n)"
            >
              <div class="dn-head">
                <el-tag size="small" :type="n.type === 'sync' ? 'primary' : 'success'">
                  {{ n.type === 'sync' ? '离线同步' : '数据开发' }}
                </el-tag>
                <div class="dn-ops">
                  <button class="dn-btn" @click.stop="linkFrom = linkFrom === n.id ? null : n.id">连线</button>
                  <button class="dn-btn danger" @click.stop="removeNode(n.id)">×</button>
                </div>
              </div>
              <div class="dn-title">{{ n.label }}</div>
              <div class="dn-sub">任务 #{{ n.ref_id }}</div>
            </div>
          </div>
        </div>

        <!-- 最近执行节点追踪 -->
        <div class="runs-panel">
          <div class="box-title">最近执行历史（点击查看各节点状态）</div>
          <el-table :data="runs" stripe border size="small" max-height="180">
            <el-table-column prop="id" label="Run" width="60" />
            <el-table-column label="状态" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="节点执行链" min-width="320">
              <template #default="{ row }">
                <div class="state-chips">
                  <el-tag v-for="s in (row.node_states || [])" :key="s.node_id" size="small" :type="statusTag(s.status)" effect="plain">
                    {{ s.label }} ({{ s.status }}<template v-if="s.rows != null"> · {{ s.rows }}行</template>)
                  </el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="elapsed_ms" label="耗时(ms)" width="90" />
            <el-table-column prop="start_time" label="开始时间" width="160" />
          </el-table>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getDataDagStatus, getDataDagCatalog, listDataDags, saveDataDag,
  deleteDataDag, runDataDag, pushDataDagToDs, listDataDagRuns,
} from '@/api'

const status = reactive({ dolphinscheduler: {} })
const catalog = reactive({ sync_tasks: [], dev_tasks: [] })
const dags = ref([])
const runs = ref([])
const running = ref(false)
const pushing = ref(false)
const stageRef = ref(null)
const linkFrom = ref(null)
const movingNode = ref(null)
const isDragOver = ref(false)
let moveOffset = { x: 0, y: 0 }
const viewport = reactive({ x: 0, y: 0, scale: 1 })
const isPanning = ref(false)
let panStart = { mx: 0, my: 0, vx: 0, vy: 0 }

const adjustZoom = (delta) => {
  viewport.scale = Math.min(2, Math.max(0.4, +(viewport.scale + delta).toFixed(2)))
}
const resetViewport = () => { viewport.x = 0; viewport.y = 0; viewport.scale = 1 }
const onStageWheel = (e) => {
  const rect = stageRef.value?.getBoundingClientRect()
  if (!rect) return
  const oldS = viewport.scale
  const newS = Math.min(2, Math.max(0.4, +(oldS * (e.deltaY < 0 ? 1.1 : 0.9)).toFixed(3)))
  const mx = e.clientX - rect.left
  const my = e.clientY - rect.top
  viewport.x = mx - ((mx - viewport.x) / oldS) * newS
  viewport.y = my - ((my - viewport.y) / oldS) * newS
  viewport.scale = newS
}
const onStageMouseDown = (e) => {
  if (e.button !== 0) return
  isPanning.value = true
  panStart = { mx: e.clientX, my: e.clientY, vx: viewport.x, vy: viewport.y }
}
const onStageMouseUp = () => {
  movingNode.value = null
  isPanning.value = false
}

const current = reactive({
  id: null, name: '', description: '', schedule_cron: '', schedule_enabled: false,
  scheduler_engine: 'local', ds_project_code: '', ds_process_code: '',
  nodes: [], edges: [],
})

const statusTag = (s) => ({ SUCCESS: 'success', RUNNING: 'warning', FAILED: 'danger', SKIPPED: 'info' }[s] || 'info')

const loadAll = async () => {
  const [stRes, catRes, dagRes] = await Promise.all([
    getDataDagStatus().catch(() => ({ data: {} })),
    getDataDagCatalog().catch(() => ({ data: { sync_tasks: [], dev_tasks: [] } })),
    listDataDags().catch(() => ({ data: [] })),
  ])
  Object.assign(status, stRes.data || {})
  Object.assign(catalog, catRes.data || {})
  dags.value = dagRes.data || []
}

const loadRuns = async (dagId) => {
  const res = await listDataDagRuns(dagId ? { dag_id: dagId, limit: 20 } : { limit: 20 })
  runs.value = res.data || []
}

const selectDag = async (d) => {
  Object.assign(current, {
    id: d.id, name: d.name, description: d.description || '',
    schedule_cron: d.schedule_cron || '', schedule_enabled: !!d.schedule_enabled,
    scheduler_engine: d.scheduler_engine || 'local',
    ds_project_code: d.ds_project_code || '', ds_process_code: d.ds_process_code || '',
    nodes: JSON.parse(JSON.stringify(d.nodes || [])),
    edges: JSON.parse(JSON.stringify(d.edges || [])),
  })
  await loadRuns(d.id)
}

const newDag = () => {
  Object.assign(current, {
    id: null, name: '', description: '', schedule_cron: '0 0 2 * * ?', schedule_enabled: false,
    scheduler_engine: 'local', ds_project_code: '', ds_process_code: '',
    nodes: [], edges: [],
  })
  runs.value = []
}

const addTaskNode = (t, x, y) => {
  const id = `${t.type}_${t.ref_id}_${Date.now() % 10000}`
  const prev = current.nodes[current.nodes.length - 1]
  current.nodes.push({ id, type: t.type, ref_id: t.ref_id, label: t.label, x: Math.max(16, Math.round(x)), y: Math.max(16, Math.round(y)) })
  if (prev) current.edges.push({ source: prev.id, target: id })
}

const onDragTask = (e, t) => {
  e.dataTransfer.setData('application/json', JSON.stringify(t))
}

const onDropTask = (e) => {
  isDragOver.value = false
  const raw = e.dataTransfer.getData('application/json')
  if (!raw || !stageRef.value) return
  const t = JSON.parse(raw)
  const rect = stageRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  addTaskNode(t, wx - 80, wy - 30)
}

const startMove = (e, n) => {
  if (e.button !== 0) return
  const rect = stageRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  movingNode.value = n
  moveOffset = { x: wx - n.x, y: wy - n.y }
}

const onStageMove = (e) => {
  if (movingNode.value) {
    const rect = stageRef.value.getBoundingClientRect()
    const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
    const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
    movingNode.value.x = Math.max(8, Math.round(wx - moveOffset.x))
    movingNode.value.y = Math.max(8, Math.round(wy - moveOffset.y))
    return
  }
  if (isPanning.value) {
    viewport.x = panStart.vx + (e.clientX - panStart.mx)
    viewport.y = panStart.vy + (e.clientY - panStart.my)
  }
}

const onNodeClick = (n) => {
  if (linkFrom.value && linkFrom.value !== n.id) {
    if (!current.edges.some(e => e.source === linkFrom.value && e.target === n.id)) {
      current.edges.push({ source: linkFrom.value, target: n.id })
    }
    linkFrom.value = null
  }
}

const removeNode = (id) => {
  current.nodes = current.nodes.filter(n => n.id !== id)
  current.edges = current.edges.filter(e => e.source !== id && e.target !== id)
}

const centerOf = (id) => {
  const n = current.nodes.find(x => x.id === id)
  return n ? { x: n.x + 86, y: n.y + 34 } : { x: 0, y: 0 }
}

const onSave = async () => {
  const res = await saveDataDag({ ...current }, current.id)
  await loadAll()
  await selectDag(res.data)
  ElMessage.success('已保存数据开发 DAG')
}

const onRun = async () => {
  if (!current.id) return
  running.value = true
  try {
    const res = await runDataDag(current.id)
    if (res.data?.status === 'SUCCESS') {
      ElMessage.success(`DAG 执行成功，耗时 ${res.data.elapsed_ms} ms`)
    } else {
      ElMessage.error(res.data?.error_msg || 'DAG 执行失败')
    }
    await loadAll()
    await loadRuns(current.id)
  } finally {
    running.value = false
  }
}

const onPushDs = async () => {
  if (!current.id) return
  pushing.value = true
  try {
    const res = await pushDataDagToDs(current.id)
    current.ds_project_code = res.data?.project_code || ''
    current.ds_process_code = res.data?.process_code || ''
    ElMessage.success(`已推送并上线至 DolphinScheduler (工作流 ${current.ds_process_code})`)
    await loadAll()
  } finally {
    pushing.value = false
  }
}

const onDelete = async () => {
  if (!current.id) return
  await ElMessageBox.confirm(`确认删除数据开发 DAG「${current.name}」？`, '删除确认', { type: 'warning' })
  await deleteDataDag(current.id)
  newDag()
  ElMessage.success('已删除')
  await loadAll()
}

onMounted(async () => {
  await loadAll()
  if (dags.value.length) await selectDag(dags.value[0])
})
</script>

<style scoped>
.ddag-page { display: flex; flex-direction: column; gap: 12px; height: calc(100vh - 96px); }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); }
.head-ops { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ddag-shell { flex: 1; min-height: 0; display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 12px; }
.left-col { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.box { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px; }
.box-title { font-size: 13px; font-weight: 700; margin-bottom: 8px; }
.dag-list { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow: auto; }
.dag-item { padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; background: #fff; }
.dag-item.active { border-color: #1d6fd8; background: #eff6ff; }
.di-name { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.di-sub { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--muted); }
.cat-sub { font-size: 11px; font-weight: 700; color: #64748b; margin-bottom: 6px; }
.cat-item { padding: 7px 9px; margin-bottom: 6px; border: 1px solid #e2e8f0; border-left: 3px solid #2563eb; border-radius: 7px; background: #fff; cursor: grab; font-size: 12px; }
.cat-item.dev { border-left-color: #059669; }
.cat-meta { font-size: 11px; color: #64748b; margin-top: 2px; }
.right-col { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ds-bar { font-size: 12px; padding: 6px 10px; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 6px; color: #065f46; }
.dag-stage { flex: 1; position: relative; border: 1px dashed #cbd5e1; border-radius: 8px; background: radial-gradient(#e2e8f0 1px, transparent 1px) 0 0 / 18px 18px #fff; min-height: 260px; overflow: hidden; cursor: grab; user-select: none; transition: border-color 0.15s, background-color 0.15s; }
.dag-stage.panning { cursor: grabbing; }
.dag-stage.drag-over { border-color: #1d6fd8; background-color: #eff6ff; }
.zoom-bar { position: absolute; top: 8px; right: 10px; z-index: 20; display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.92); border: 1px solid #cbd5e1; border-radius: 6px; padding: 3px 6px; }
.z-btn { border: none; background: #f1f5f9; color: #334155; font-size: 12px; padding: 2px 7px; border-radius: 4px; cursor: pointer; }
.z-btn:hover { background: #e2e8f0; }
.z-pct { font-size: 12px; color: #334155; min-width: 40px; text-align: center; }
.dag-viewport { position: absolute; top: 0; left: 0; width: 3200px; height: 2400px; transform-origin: 0 0; }
.stage-empty { position: absolute; inset: 0; display: grid; place-items: center; color: #94a3b8; font-size: 13px; pointer-events: none; padding: 20px; text-align: center; }
.edge-svg { position: absolute; top: 0; left: 0; pointer-events: none; }
.edge-svg g { pointer-events: stroke; }
.dag-node { position: absolute; width: 172px; background: #fff; border: 1px solid #cbd5e1; border-top: 3px solid #2563eb; border-radius: 8px; padding: 8px 10px; cursor: move; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06); user-select: none; }
.dag-node.dev { border-top-color: #059669; }
.dag-node.linking { border-color: #f59e0b; box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.25); }
.dn-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.dn-ops { display: flex; gap: 4px; }
.dn-btn { border: none; background: #f1f5f9; color: #475569; font-size: 10px; padding: 1px 6px; border-radius: 4px; cursor: pointer; }
.dn-btn.danger:hover { background: #fee2e2; color: #dc2626; }
.dn-title { font-size: 13px; font-weight: 600; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dn-sub { font-size: 11px; color: #64748b; margin-top: 2px; }
.runs-panel { flex: none; }
.state-chips { display: flex; flex-wrap: wrap; gap: 4px; }
.muted { font-size: 12px; color: var(--muted); }
</style>
