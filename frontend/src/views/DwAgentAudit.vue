<template>
  <div class="audit-page">
    <div class="head">
      <div>
        <h2>数仓工厂 · Agent审计</h2>
        <p class="sub">按作业汇总审计轨迹。点击卡片进入该作业的完整阶段时间线与明细。</p>
      </div>
      <div class="actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="filter-bar">
      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="搜索作业名 / 创建人"
        style="width:260px"
      />
      <el-select v-model="engineFilter" size="small" clearable placeholder="全部引擎" style="width:120px">
        <el-option label="Hive" value="hive" />
        <el-option label="MySQL" value="mysql" />
        <el-option label="Doris" value="doris" />
      </el-select>
      <span class="filter-count">共 {{ filteredRows.length }} / {{ rows.length }} 个作业</span>
    </div>

    <div v-loading="loading">
      <div v-if="!filteredRows.length" class="ws-empty">
        <div class="ws-empty-title">{{ rows.length ? '未找到匹配作业' : '暂无审计作业' }}</div>
        <div class="ws-empty-sub">
          {{ rows.length ? '请调整筛选条件。' : '先在 Data Agent 创建并运行作业后，审计卡片会出现在这里。' }}
        </div>
      </div>

      <div v-else class="ws-grid">
        <div
          v-for="job in filteredRows"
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
            阶段 {{ job.current_phase || '—' }} · 最近审计 {{ job.last_audit_time || '—' }}
          </div>

          <div class="ws-card-meta">
            <span>目标库：{{ job.target_database || '—' }}</span>
            <span>创建人：{{ job.created_by || '—' }}</span>
          </div>

          <div class="ws-card-foot">
            <span class="ws-stat">{{ job.audit_count || 0 }} 条审计 · 作业 #{{ job.id }}</span>
            <el-button type="primary" link size="small" @click.stop="openJob(job)">进入审计 →</el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { listDwAgentAudits, listDwAgentJobs } from '@/api'

const router = useRouter()
const rows = ref([])
const loading = ref(false)
const keyword = ref('')
const engineFilter = ref('')

const filteredRows = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return (rows.value || []).filter(j => {
    if (engineFilter.value && String(j.target_engine || '').toLowerCase() !== engineFilter.value) return false
    if (!kw) return true
    const blob = `${j.name || ''} ${j.created_by || ''} #${j.id}`.toLowerCase()
    return blob.includes(kw)
  })
})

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

function openJob(row) {
  if (!row?.id) return
  router.push(`/dw-factory/audit/${row.id}`)
}

async function load() {
  loading.value = true
  try {
    const [jobsRes, auditsRes] = await Promise.all([
      listDwAgentJobs({ limit: 100 }),
      listDwAgentAudits({ limit: 500 }),
    ])
    const jobs = jobsRes?.data || []
    const audits = auditsRes?.data || []
    const agg = {}
    for (const a of audits) {
      const jid = a.job_id
      if (!agg[jid]) agg[jid] = { count: 0, last: a.create_time }
      agg[jid].count += 1
      if (a.create_time && (!agg[jid].last || String(a.create_time) > String(agg[jid].last))) {
        agg[jid].last = a.create_time
      }
    }
    rows.value = jobs.map(j => ({
      ...j,
      audit_count: agg[j.id]?.count || 0,
      last_audit_time: agg[j.id]?.last || j.update_time || '—',
    }))
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.audit-page { padding: 4px 2px 24px; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; }
.head h2 { margin: 0 0 6px; font-size: 20px; color: #0f172a; }
.sub { margin: 0; color: #64748b; font-size: 13px; max-width: 640px; }
.actions { display: flex; gap: 8px; align-items: center; }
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
</style>
