<template>
  <div class="audit-page" v-loading="loading">
    <div class="head">
      <div>
        <el-button link type="primary" @click="router.push('/dw-factory/audit')">← 返回审计列表</el-button>
        <h2>作业 #{{ jobId }} 审计轨迹</h2>
        <p class="sub">
          {{ job?.name || '—' }}
          <template v-if="job"> · {{ job.status }} / {{ job.current_phase }}</template>
        </p>
      </div>
      <div class="actions">
        <el-button size="small" @click="router.push(`/dw-factory/${jobId}`)">打开作业详情</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-table :data="rows" size="small" border stripe max-height="680">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="phase" label="阶段" width="150" />
        <el-table-column prop="event" label="事件" width="130" />
        <el-table-column label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'error' ? 'danger' : row.level === 'warn' ? 'warning' : 'info'">
              {{ row.level }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="message" label="消息" min-width="260" show-overflow-tooltip />
        <el-table-column prop="created_by" label="操作人" width="90" />
        <el-table-column prop="create_time" label="时间" width="170" />
        <el-table-column label="明细" width="90">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="showDetail(row)">查看</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="detailVisible" title="审计明细" size="46%">
      <pre class="code">{{ pretty(detail) }}</pre>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getDwAgentJob, listDwAgentAudits } from '@/api'

const route = useRoute()
const router = useRouter()
const jobId = computed(() => Number(route.params.jobId))
const job = ref(null)
const rows = ref([])
const loading = ref(false)
const detailVisible = ref(false)
const detail = ref(null)

function pretty(v) {
  try { return JSON.stringify(v ?? {}, null, 2) } catch { return String(v) }
}

function showDetail(row) {
  detail.value = row?.detail ?? row
  detailVisible.value = true
}

async function load() {
  if (!jobId.value) return
  loading.value = true
  try {
    const [jRes, aRes] = await Promise.all([
      getDwAgentJob(jobId.value),
      listDwAgentAudits({ job_id: jobId.value, limit: 500 }),
    ])
    job.value = jRes?.data || null
    rows.value = aRes?.data || []
  } finally {
    loading.value = false
  }
}

watch(jobId, load)
onMounted(load)
</script>

<style scoped>
.audit-page { padding: 4px 2px 24px; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; }
.head h2 { margin: 4px 0 6px; font-size: 20px; color: #0f172a; }
.sub { margin: 0; color: #64748b; font-size: 13px; max-width: 720px; }
.actions { display: flex; gap: 8px; align-items: center; }
.code {
  background: #0b1220; color: #e2e8f0; padding: 12px; border-radius: 8px;
  font-size: 12px; overflow: auto; max-height: 80vh; margin: 0;
}
</style>
