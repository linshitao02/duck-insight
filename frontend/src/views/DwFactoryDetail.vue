<template>
  <div class="dw-page" v-loading="loading">
    <div class="head">
      <div>
        <el-button link type="primary" @click="router.push('/dw-factory')">← 返回作业列表</el-button>
        <h2>作业详情 #{{ job?.id || route.params.id }}</h2>
        <p class="sub">{{ job?.name || '—' }}</p>
      </div>
      <div class="actions" v-if="job">
        <el-button size="small" :loading="acting" @click="doRun(false)">运行至门禁</el-button>
        <el-button
          size="small"
          type="warning"
          :disabled="job.status !== 'pending_approval'"
          :loading="acting"
          @click="doApprove"
        >批准并继续</el-button>
        <el-button size="small" type="success" :loading="acting" @click="doRun(true)">全量续跑</el-button>
        <el-button size="small" @click="router.push(`/dw-factory/audit/${job.id}`)">查看审计</el-button>
      </div>
    </div>

    <template v-if="job">
      <el-descriptions :column="3" size="small" border class="mb">
        <el-descriptions-item label="探查报告">#{{ job.profile_report_id }}</el-descriptions-item>
        <el-descriptions-item label="目标数据源">
          <template v-if="targetSourceLabel">{{ targetSourceLabel }}</template>
          <template v-else>{{ job.target_database }} / {{ job.target_engine }}</template>
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag size="small" :type="statusType(job.status)">{{ job.status }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="业务域">{{ job.blueprint?.category || job.blueprint?.target?.category || '—' }}</el-descriptions-item>
        <el-descriptions-item label="目标库">{{ job.target_database }} / {{ (job.target_engine || '').toUpperCase() }}</el-descriptions-item>
        <el-descriptions-item label="阶段">{{ job.current_phase }}</el-descriptions-item>
        <el-descriptions-item label="创建人">{{ job.created_by || '—' }}</el-descriptions-item>
        <el-descriptions-item label="更新时间">{{ job.update_time || '—' }}</el-descriptions-item>
        <el-descriptions-item label="错误" :span="3">{{ job.error_message || '—' }}</el-descriptions-item>
      </el-descriptions>

      <el-card shadow="never">
        <el-tabs v-model="tab">
          <el-tab-pane label="蓝图完整性" name="comp">
            <pre class="code">{{ pretty(job.blueprint?.completeness) }}</pre>
          </el-tab-pane>
          <el-tab-pane label="可执行蓝图 JSON" name="bp">
            <pre class="code">{{ pretty(job.blueprint) }}</pre>
          </el-tab-pane>
          <el-tab-pane label="SQL 工件" name="arts">
            <div v-for="(a, i) in (job.artifacts || [])" :key="i" class="art">
              <div class="art-h">{{ a.layer }} · {{ a.object }} ({{ a.dialect }})</div>
              <div class="art-label">DDL</div>
              <pre class="code sm">{{ a.ddl }}</pre>
              <div class="art-label">ETL</div>
              <pre class="code sm">{{ a.etl }}</pre>
            </div>
            <el-empty v-if="!(job.artifacts || []).length" description="尚未编译（批准后才会产出）" />
          </el-tab-pane>
          <el-tab-pane label="近期审计" name="audit">
            <el-table :data="audits" size="small" border max-height="520">
              <el-table-column prop="id" label="ID" width="64" />
              <el-table-column prop="phase" label="阶段" width="140" />
              <el-table-column prop="event" label="事件" width="120" />
              <el-table-column prop="level" label="级别" width="80" />
              <el-table-column prop="message" label="消息" min-width="220" show-overflow-tooltip />
              <el-table-column prop="create_time" label="时间" width="170" />
              <el-table-column label="明细" width="80">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="showDetail(row)">查看</el-button>
                </template>
              </el-table-column>
            </el-table>
            <div class="more">
              <el-button link type="primary" @click="router.push(`/dw-factory/audit/${job.id}`)">打开完整审计页 →</el-button>
            </div>
          </el-tab-pane>
        </el-tabs>
      </el-card>
    </template>
    <el-empty v-else-if="!loading" description="作业不存在" />

    <el-drawer v-model="detailVisible" title="审计明细" size="46%">
      <pre class="code">{{ pretty(detail) }}</pre>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  approveDwAgentJob,
  getDwAgentJob,
  listDwAgentAudits,
  runDwAgentJob,
} from '@/api'

const route = useRoute()
const router = useRouter()
const job = ref(null)
const audits = ref([])
const loading = ref(false)
const acting = ref(false)
const tab = ref('comp')
const detailVisible = ref(false)
const detail = ref(null)

const targetSourceLabel = computed(() => {
  const t = job.value?.blueprint?.target || {}
  const sid = t.source_id || job.value?.blueprint?.runtime?.target_source_id
  if (!sid && !t.source_name) return ''
  const eng = String(t.engine || job.value?.target_engine || '').toUpperCase()
  const name = t.source_name || ''
  return `#${sid || '?'} ${name}${eng ? `（${eng}）` : ''}`.trim()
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

function showDetail(row) {
  detail.value = row?.detail ?? row
  detailVisible.value = true
}

async function load() {
  const id = Number(route.params.id)
  if (!id) return
  loading.value = true
  try {
    const res = await getDwAgentJob(id)
    job.value = res?.data || null
    const ar = await listDwAgentAudits({ job_id: id, limit: 100 })
    audits.value = ar?.data || []
  } finally {
    loading.value = false
  }
}

async function doRun(resume) {
  if (!job.value?.id) return
  acting.value = true
  try {
    const res = await runDwAgentJob(job.value.id, { resume })
    job.value = res?.data || null
    const ar = await listDwAgentAudits({ job_id: job.value.id, limit: 100 })
    audits.value = ar?.data || []
    ElMessage.success('已执行')
  } catch (e) {
    ElMessage.error(e?.message || '执行失败')
  } finally {
    acting.value = false
  }
}

async function doApprove() {
  if (!job.value?.id) return
  acting.value = true
  try {
    const res = await approveDwAgentJob(job.value.id)
    job.value = res?.data || null
    const ar = await listDwAgentAudits({ job_id: job.value.id, limit: 100 })
    audits.value = ar?.data || []
    ElMessage.success('已批准并继续')
  } catch (e) {
    ElMessage.error(e?.message || '批准失败')
  } finally {
    acting.value = false
  }
}

watch(() => route.params.id, load)
onMounted(load)
</script>

<style scoped>
.dw-page { padding: 4px 2px 24px; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; }
.head h2 { margin: 4px 0 6px; font-size: 20px; color: #0f172a; }
.sub { margin: 0; color: #64748b; font-size: 13px; }
.actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.mb { margin-bottom: 12px; }
.more { margin-top: 8px; }
.code {
  background: #0b1220; color: #e2e8f0; padding: 12px; border-radius: 8px;
  font-size: 12px; overflow: auto; max-height: 560px; margin: 0;
}
.code.sm { max-height: 220px; margin-bottom: 10px; }
.art { margin-bottom: 16px; border-bottom: 1px solid #e2e8f0; padding-bottom: 12px; }
.art-h { font-weight: 600; margin-bottom: 6px; color: #1e293b; }
.art-label { font-size: 12px; color: #64748b; margin: 4px 0; }
</style>
