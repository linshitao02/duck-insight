<template>
  <div class="dw-page">
    <div class="head">
      <div>
        <h2>数仓工厂 · Data Agent</h2>
        <p class="sub">
          Spec-Driven + LangGraph（经 MCP）：探查蓝图 → 表结构抽取 → 人工门禁 → 建库 → ODS 离线同步 → JSON→SQL → 数据开发执行。
          点击卡片进入作业详情。
        </p>
      </div>
      <div class="actions">
        <el-tag size="small" :type="engineInfo.has_langgraph ? 'success' : 'info'" effect="plain">
          引擎：{{ engineInfo.has_langgraph ? 'LangGraph' : '确定性回退' }}
        </el-tag>
        <el-button size="small" @click="loadJobs">刷新</el-button>
        <el-button size="small" type="primary" @click="openCreate">从探查报告创建</el-button>
      </div>
    </div>

    <div class="filter-bar">
      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="搜索作业名 / 目标库 / 创建人"
        style="width:260px"
      />
      <el-select v-model="engineFilter" size="small" clearable placeholder="全部引擎" style="width:120px">
        <el-option label="Hive" value="hive" />
        <el-option label="MySQL" value="mysql" />
        <el-option label="Doris" value="doris" />
      </el-select>
      <span class="filter-count">共 {{ filteredJobs.length }} / {{ jobs.length }} 个作业</span>
    </div>

    <div v-loading="loading">
      <div v-if="!filteredJobs.length" class="ws-empty">
        <div class="ws-empty-title">{{ jobs.length ? '未找到匹配作业' : '暂无 Data Agent 作业' }}</div>
        <div class="ws-empty-sub">
          {{ jobs.length ? '请调整筛选条件。' : '从探查报告创建作业后，将在此以卡片展示并进入详情。' }}
        </div>
        <el-button v-if="!jobs.length" type="primary" size="small" @click="openCreate">从探查报告创建</el-button>
      </div>

      <div v-else class="ws-grid">
        <div
          v-for="job in filteredJobs"
          :key="job.id"
          class="ws-card"
          @click="openJob(job)"
        >
          <div class="ws-card-head">
            <el-tag size="small" :type="engineTag(job.target_engine)" effect="dark">
              {{ (job.target_engine || 'SQL').toUpperCase() }}
            </el-tag>
            <strong class="ws-card-title" :title="job.name">{{ job.name }}</strong>
            <el-tag size="small" :type="statusType(job.status)" effect="plain">{{ job.status }}</el-tag>
          </div>

          <div class="ws-card-desc">
            阶段 {{ job.current_phase || '—' }} · 探查报告 #{{ job.profile_report_id || '—' }}
            <template v-if="job.error_message"> · {{ job.error_message }}</template>
          </div>

          <div class="ws-card-meta">
            <span>业务域：{{ job.category || '—' }}</span>
            <span>目标库：{{ job.target_database || '—' }}</span>
            <span>创建人：{{ job.created_by || '—' }} · 更新 {{ job.update_time || '—' }}</span>
          </div>

          <div class="ws-card-foot">
            <span class="ws-stat">作业 #{{ job.id }}</span>
            <el-button type="primary" link size="small" @click.stop="openJob(job)">进入详情 →</el-button>
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="createVisible" title="从探查报告创建 Data Agent 作业" width="560px">
      <el-form label-width="110px" size="small">
        <el-form-item label="探查报告" required>
          <el-select v-model="form.profile_report_id" filterable style="width:100%" placeholder="选择已完成的探查报告">
            <el-option
              v-for="r in reports"
              :key="r.id"
              :label="`#${r.id} ${r.name || r.source_name || ''}（${r.table_count || 0}表）`"
              :value="r.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="作业名称">
          <el-input v-model="form.name" placeholder="可选，默认按源库命名" />
        </el-form-item>
        <el-form-item label="目标数据源" required>
          <el-select
            v-model="form.target_source_id"
            filterable
            style="width:100%"
            placeholder="选择数仓落库的具体 Hive / Doris / MySQL 源"
            @change="onTargetSourceChange"
          >
            <el-option
              v-for="s in warehouseSources"
              :key="s.id"
              :label="sourceLabel(s)"
              :value="s.id"
            />
          </el-select>
          <div class="hint" style="margin-left:0;margin-top:4px">
            引擎类型由所选数据源决定；多 Hive 时必须显式指定，避免接到错误集群。
          </div>
        </el-form-item>
        <el-form-item label="目标库">
          <el-input v-model="form.target_database" />
        </el-form-item>
        <el-form-item label="业务域" required>
          <el-select
            v-model="form.category"
            filterable
            allow-create
            default-first-option
            style="width:100%"
            placeholder="选择系统业务域（同步任务 / DAG 分类）"
          >
            <el-option v-for="n in domainNames" :key="n" :label="n" :value="n" />
          </el-select>
          <div class="hint" style="margin-left:0;margin-top:4px">
            与离线同步、开发 DAG 的「业务域/分类」一致；可在「系统管理 → 业务域管理」维护。
          </div>
        </el-form-item>
        <el-form-item label="自动批准">
          <el-switch v-model="form.auto_approve" />
          <span class="hint">开启后跳过人工门禁（仅建议联调）</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="previewOnly" :loading="previewing">预览蓝图</el-button>
        <el-button size="small" @click="createVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="creating" @click="doCreate">创建并进入详情</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="previewVisible" title="蓝图预览" size="50%">
      <pre class="code">{{ pretty(previewData) }}</pre>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  createDwAgentJob,
  getDwAgentEngine,
  listDataSources,
  listDwAgentJobs,
  listProfileReports,
  previewDwAgentBlueprint,
  runDwAgentJob,
} from '@/api'
import { useDomainOptions } from '@/utils/domainStore'

const router = useRouter()
const { domainNames, ensureDomains } = useDomainOptions()
const jobs = ref([])
const reports = ref([])
const warehouseSources = ref([])
const loading = ref(false)
const createVisible = ref(false)
const creating = ref(false)
const previewing = ref(false)
const previewVisible = ref(false)
const previewData = ref(null)
const keyword = ref('')
const engineFilter = ref('')
const engineInfo = reactive({ has_langgraph: false, phases: [] })

const WAREHOUSE_ENGINES = new Set(['hive', 'doris', 'mysql', 'mariadb'])

const form = reactive({
  profile_report_id: null,
  name: '',
  target_source_id: null,
  target_engine: 'hive',
  target_database: 'dw_offline',
  category: '',
  auto_approve: false,
})

const filteredJobs = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return (jobs.value || []).filter(j => {
    if (engineFilter.value && String(j.target_engine || '').toLowerCase() !== engineFilter.value) return false
    if (!kw) return true
    const blob = `${j.name || ''} ${j.target_database || ''} ${j.created_by || ''} #${j.id}`.toLowerCase()
    return blob.includes(kw)
  })
})

function pretty(v) {
  try { return JSON.stringify(v ?? {}, null, 2) } catch { return String(v) }
}

function statusType(s) {
  const m = {
    succeeded: 'success',
    failed: 'danger',
    pending_approval: 'warning',
    running: '',
    approved: 'success',
    created: 'info',
  }
  return m[s] || 'info'
}

function engineTag(eng) {
  const e = String(eng || '').toLowerCase()
  if (e === 'hive') return 'warning'
  if (e === 'mysql' || e === 'mariadb') return ''
  if (e === 'doris') return 'success'
  return 'info'
}

function sourceLabel(s) {
  const eng = String(s?.engine || '').toUpperCase()
  const host = s?.host ? ` @ ${s.host}` : ''
  return `#${s.id} ${s.name || '未命名'}（${eng}${host}）`
}

function onTargetSourceChange(id) {
  const s = warehouseSources.value.find(x => x.id === id)
  if (s?.engine) {
    let eng = String(s.engine).toLowerCase()
    if (eng === 'mariadb') eng = 'mysql'
    form.target_engine = eng
  }
}

function openJob(row) {
  if (!row?.id) return
  router.push(`/dw-factory/${row.id}`)
}

async function loadEngine() {
  try {
    const res = await getDwAgentEngine()
    Object.assign(engineInfo, res?.data || {})
  } catch { /* ignore */ }
}

async function loadJobs() {
  loading.value = true
  try {
    const res = await listDwAgentJobs()
    jobs.value = res?.data || []
  } finally {
    loading.value = false
  }
}

async function loadWarehouseSources() {
  try {
    const res = await listDataSources({ page: 1, page_size: 200 })
    const rows = Array.isArray(res?.data) ? res.data : (res?.data?.items || [])
    warehouseSources.value = (rows || []).filter(s => {
      const eng = String(s?.engine || '').toLowerCase()
      return WAREHOUSE_ENGINES.has(eng)
    })
    // 仅一个 Hive 时默认选中，减少多余点击
    if (!form.target_source_id) {
      const hives = warehouseSources.value.filter(s => String(s.engine || '').toLowerCase() === 'hive')
      const pick = hives.length === 1 ? hives[0] : (warehouseSources.value.length === 1 ? warehouseSources.value[0] : null)
      if (pick) {
        form.target_source_id = pick.id
        onTargetSourceChange(pick.id)
      }
    }
  } catch {
    warehouseSources.value = []
  }
}

async function openCreate() {
  const [repRes] = await Promise.all([
    listProfileReports(),
    loadWarehouseSources(),
    ensureDomains(),
  ])
  reports.value = repRes?.data || []
  createVisible.value = true
}

async function previewOnly() {
  if (!form.profile_report_id) return ElMessage.warning('请选择探查报告')
  if (!form.target_source_id) return ElMessage.warning('请选择目标数据源')
  if (!(form.category || '').trim()) return ElMessage.warning('请选择业务域')
  previewing.value = true
  try {
    const res = await previewDwAgentBlueprint({
      profile_report_id: form.profile_report_id,
      target_source_id: form.target_source_id,
      target_engine: form.target_engine,
      target_database: form.target_database,
      category: (form.category || '').trim(),
    })
    previewData.value = res?.data || null
    previewVisible.value = true
  } catch (e) {
    ElMessage.error(e?.message || '预览失败')
  } finally {
    previewing.value = false
  }
}

async function doCreate() {
  if (!form.profile_report_id) return ElMessage.warning('请选择探查报告')
  if (!form.target_source_id) return ElMessage.warning('请选择目标数据源')
  if (!(form.category || '').trim()) return ElMessage.warning('请选择业务域')
  creating.value = true
  try {
    const created = await createDwAgentJob({
      profile_report_id: form.profile_report_id,
      name: form.name,
      target_source_id: form.target_source_id,
      target_engine: form.target_engine,
      target_database: form.target_database,
      category: (form.category || '').trim(),
      auto_approve: form.auto_approve,
    })
    const job = created?.data || created
    createVisible.value = false
    await runDwAgentJob(job.id)
    ElMessage.success('作业已创建并运行至门禁（或已完成）')
    router.push(`/dw-factory/${job.id}`)
  } catch (e) {
    ElMessage.error(e?.message || '创建失败')
  } finally {
    creating.value = false
  }
}

onMounted(async () => {
  await loadEngine()
  await loadJobs()
})
</script>

<style scoped>
.dw-page { padding: 4px 2px 24px; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; }
.head h2 { margin: 0 0 6px; font-size: 20px; color: #0f172a; }
.sub { margin: 0; color: #64748b; font-size: 13px; max-width: 720px; line-height: 1.5; }
.actions { display: flex; gap: 8px; align-items: center; flex-shrink: 0; flex-wrap: wrap; }
.filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
.filter-count { font-size: 12px; color: #64748b; margin-left: auto; }
.ws-empty {
  background: #fff; border: 1px dashed #cbd5e1; border-radius: 12px; padding: 56px 24px;
  text-align: center; display: flex; flex-direction: column; align-items: center; gap: 10px;
}
.ws-empty-title { font-size: 16px; font-weight: 600; color: #0f172a; }
.ws-empty-sub { font-size: 13px; color: #64748b; max-width: 460px; }
.ws-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 14px;
}
.ws-card {
  background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px;
  cursor: pointer; transition: all .18s ease; display: flex; flex-direction: column; gap: 10px;
}
.ws-card:hover {
  border-color: #3b82f6; box-shadow: 0 6px 18px rgba(37, 99, 235, 0.08); transform: translateY(-1px);
}
.ws-card-head { display: flex; align-items: center; gap: 8px; }
.ws-card-title { flex: 1; font-size: 15px; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ws-card-desc {
  font-size: 12px; color: #64748b; line-height: 1.5; min-height: 36px;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.ws-card-meta {
  display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #475569;
  background: #f8fafc; border-radius: 8px; padding: 8px 10px;
}
.ws-card-foot {
  display: flex; justify-content: space-between; align-items: center;
  padding-top: 8px; border-top: 1px solid #f1f5f9;
}
.ws-stat { font-size: 12px; color: #64748b; }
.code {
  background: #0b1220; color: #e2e8f0; padding: 12px; border-radius: 8px;
  font-size: 12px; overflow: auto; max-height: 80vh; margin: 0;
}
.hint { margin-left: 8px; color: #94a3b8; font-size: 12px; }
</style>
