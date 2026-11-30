<template>
  <div class="domain-page">
    <div class="page-head">
      <div>
        <h2>业务域管理</h2>
        <p>统一维护平台业务域主数据（编码、边界说明、常用口径标签预设与启停状态），全站指标、DAG、数据同步等业务域下拉均从此列表读取。</p>
      </div>
      <div class="head-actions">
        <el-button type="primary" @click="openDialog()">新建业务域</el-button>
      </div>
    </div>

    <div class="kpi-row">
      <div class="kpi-card">
        <span>业务域总数</span>
        <strong>{{ domains.length }}</strong>
      </div>
      <div class="kpi-card">
        <span>已启用（下拉可选）</span>
        <strong class="ok">{{ enabledCount }}</strong>
      </div>
      <div class="kpi-card">
        <span>已停用</span>
        <strong class="muted-num">{{ domains.length - enabledCount }}</strong>
      </div>
      <div class="kpi-card">
        <span>全站已关联资产</span>
        <strong>{{ totalUsage }}</strong>
      </div>
    </div>

    <el-card shadow="never">
      <div class="toolbar">
        <el-input
          v-model="kw"
          clearable
          size="small"
          placeholder="搜索域名称 / 编码 / 负责人 / 边界说明"
          style="width: 280px"
        />
        <el-radio-group v-model="statusFilter" size="small">
          <el-radio-button label="">全部状态</el-radio-button>
          <el-radio-button label="1">已启用</el-radio-button>
          <el-radio-button label="0">已停用</el-radio-button>
        </el-radio-group>
      </div>

      <el-table :data="filteredDomains" stripe border size="small" v-loading="loading">
        <el-table-column prop="sort_order" label="排序" width="68" align="center" />
        <el-table-column label="业务域" min-width="170">
          <template #default="{ row }">
            <div class="dom-name">
              <strong>{{ row.name }}</strong>
              <code>{{ row.code }}</code>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="owner" label="负责人" width="110">
          <template #default="{ row }">
            <span>{{ row.owner || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="业务边界说明" min-width="230" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.description || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="常用口径标签预设" min-width="220">
          <template #default="{ row }">
            <el-tag
              v-for="t in (row.caliber_presets || [])"
              :key="t"
              size="small"
              effect="light"
              class="preset-tag"
            >
              {{ t }}
            </el-tag>
            <span v-if="!(row.caliber_presets || []).length" class="muted-text">未配置</span>
          </template>
        </el-table-column>
        <el-table-column label="关联资产" width="160">
          <template #default="{ row }">
            <el-tooltip
              v-if="row.usage_total > 0"
              placement="top"
              :content="formatUsageDetail(row.usage)"
            >
              <el-tag size="small" type="info" effect="plain">{{ row.usage_total }} 项资产</el-tag>
            </el-tooltip>
            <span v-else class="muted-text">0 项</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-switch
              :model-value="row.status === 1"
              size="small"
              @change="(val) => onToggleStatus(row, val)"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDialog(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="onDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="dlg.visible"
      :title="dlg.id ? '编辑业务域' : '新建业务域'"
      width="580px"
      destroy-on-close
    >
      <el-form :model="dlg.form" label-width="112px" size="small">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="业务域名称" required>
              <el-input v-model="dlg.form.name" placeholder="如：财务域、电商交易" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="英文编码" required>
              <el-input v-model="dlg.form.code" placeholder="小写字母开头，如 finance" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-input v-model="dlg.form.owner" placeholder="如：财务数据组" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="排序权重">
              <el-input-number v-model="dlg.form.sort_order" :min="0" :max="9999" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="业务边界说明">
          <el-input
            v-model="dlg.form.description"
            type="textarea"
            :rows="2"
            placeholder="明确哪些主题表、指标或调度任务归属该业务域"
          />
        </el-form-item>
        <el-form-item label="常用口径标签">
          <el-select
            v-model="dlg.form.caliber_presets"
            multiple
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="输入标签后回车添加，如 含税、不含税、已扣除退款"
            style="width: 100%"
          >
            <el-option v-for="t in commonPresetSuggestions" :key="t" :label="t" :value="t" />
          </el-select>
          <div class="form-tip">在「指标口径中心」选择该业务域时，这里的标签会优先作为口径标签推荐项出现。</div>
        </el-form-item>
        <el-form-item v-if="dlg.id && dlg.origName && dlg.form.name !== dlg.origName" label="改名联动">
          <el-checkbox v-model="dlg.form.sync_rename">
            同步更新已关联资产（指标、DAG、同步任务等）中的原域名称「{{ dlg.origName }}」
          </el-checkbox>
        </el-form-item>
        <el-form-item label="启用状态">
          <el-switch v-model="dlg.form.enabled" active-text="启用（下拉可选）" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">取消</el-button>
        <el-button type="primary" :loading="dlg.saving" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listDomains, saveDomain, toggleDomainStatus, deleteDomain } from '@/api'
import { invalidateDomains } from '@/utils/domainStore'

const loading = ref(false)
const domains = ref([])
const kw = ref('')
const statusFilter = ref('')

const USAGE_LABELS = {
  metric: '指标口径',
  dag: '数据开发 DAG',
  offline_sync: '离线同步',
  realtime_sync: '实时同步',
  kafka_topic: 'Kafka 主题',
  doris_load: 'Doris 入库',
  whitelist_table: '探索表',
}

const commonPresetSuggestions = [
  '已扣除退款', '含已退款原额', '仅退款', '不含退款', '含未支付', '不含未支付',
  '含税', '不含税', '权责发生制', '收付实现制', '已扣手续费', '已入账',
  '去重用户', '新客', '老客', '已签收', '已发货', '全量',
]

const enabledCount = computed(() => domains.value.filter(d => d.status === 1).length)
const totalUsage = computed(() => domains.value.reduce((acc, d) => acc + (d.usage_total || 0), 0))
const filteredDomains = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return domains.value.filter(d => {
    if (statusFilter.value !== '' && String(d.status) !== statusFilter.value) return false
    if (!q) return true
    return (
      (d.name || '').toLowerCase().includes(q) ||
      (d.code || '').toLowerCase().includes(q) ||
      (d.owner || '').toLowerCase().includes(q) ||
      (d.description || '').toLowerCase().includes(q)
    )
  })
})

const formatUsageDetail = (u) => {
  if (!u) return '无关联资产'
  return Object.entries(u)
    .filter(([, v]) => v > 0)
    .map(([k, v]) => `${USAGE_LABELS[k] || k} ${v} 项`)
    .join(' / ')
}

const load = async () => {
  loading.value = true
  try {
    const res = await listDomains({ with_usage: 1 })
    domains.value = res?.data || []
  } finally {
    loading.value = false
  }
}

const dlg = reactive({
  visible: false,
  saving: false,
  id: null,
  origName: '',
  form: {
    name: '',
    code: '',
    owner: '',
    description: '',
    caliber_presets: [],
    sort_order: 100,
    enabled: true,
    sync_rename: true,
  },
})

const openDialog = (row = null) => {
  dlg.id = row?.id || null
  dlg.origName = row?.name || ''
  dlg.form = row
    ? {
        name: row.name || '',
        code: row.code || '',
        owner: row.owner || '',
        description: row.description || '',
        caliber_presets: [...(row.caliber_presets || [])],
        sort_order: row.sort_order ?? 100,
        enabled: row.status === 1,
        sync_rename: true,
      }
    : {
        name: '',
        code: '',
        owner: '',
        description: '',
        caliber_presets: [],
        sort_order: (domains.value.length + 1) * 10,
        enabled: true,
        sync_rename: true,
      }
  dlg.visible = true
}

const submit = async () => {
  if (!dlg.form.name.trim()) return ElMessage.warning('请填写业务域名称')
  if (!dlg.form.code.trim()) return ElMessage.warning('请填写英文编码')
  dlg.saving = true
  try {
    const payload = {
      name: dlg.form.name.trim(),
      code: dlg.form.code.trim(),
      owner: dlg.form.owner.trim(),
      description: dlg.form.description.trim(),
      caliber_presets: dlg.form.caliber_presets || [],
      sort_order: dlg.form.sort_order,
      status: dlg.form.enabled ? 1 : 0,
      sync_rename: dlg.form.sync_rename,
    }
    const res = await saveDomain(payload, dlg.id)
    ElMessage.success(res?.message || '已保存')
    dlg.visible = false
    await Promise.all([load(), invalidateDomains()])
  } finally {
    dlg.saving = false
  }
}

const onToggleStatus = async (row, val) => {
  await toggleDomainStatus(row.id, val ? 1 : 0)
  ElMessage.success(val ? `已启用「${row.name}」` : `已停用「${row.name}」（不再出现在新建下拉中）`)
  await Promise.all([load(), invalidateDomains()])
}

const onDelete = async (row) => {
  await ElMessageBox.confirm(
    row.usage_total > 0
      ? `业务域「${row.name}」当前关联了 ${row.usage_total} 项资产，后端将拦截删除。建议改为「停用」。确定尝试删除吗？`
      : `确定删除业务域「${row.name}」？`,
    '删除确认',
    { type: 'warning' }
  )
  await deleteDomain(row.id)
  ElMessage.success('已删除')
  await Promise.all([load(), invalidateDomains()])
}

onMounted(load)
</script>

<style scoped>
.domain-page { display: flex; flex-direction: column; gap: 14px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); }
.kpi-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.kpi-card { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
.kpi-card span { font-size: 12px; color: var(--muted); }
.kpi-card strong { font-size: 22px; color: #0f172a; }
.kpi-card strong.ok { color: #16a34a; }
.kpi-card strong.muted-num { color: #64748b; }
.toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
.dom-name { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.dom-name code { font-size: 11px; color: #475569; background: #f1f5f9; padding: 1px 6px; border-radius: 4px; }
.preset-tag { margin: 2px 4px 2px 0; }
.muted-text { font-size: 12px; color: #94a3b8; }
.form-tip { margin-top: 4px; font-size: 12px; line-height: 1.5; color: var(--muted); }
</style>
