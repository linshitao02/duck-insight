<template>
  <div class="tp-page">
    <div class="tp-head">
      <div>
        <h2>Kafka 主题</h2>
        <p class="sub">同步任务勾表后会自动在此登记主题；也可以手工补建。命名建议使用下划线，例如 <code>cdc_ecommerce_oms_order_item</code>。</p>
      </div>
      <div class="tp-actions">
        <el-button @click="loadTopics" :loading="loading">刷新</el-button>
        <el-button type="primary" @click="openCreate">新建主题</el-button>
      </div>
    </div>

    <el-card shadow="never" class="table-card">
      <div class="filter-bar">
        <el-select v-model="filterCategory" size="small" clearable placeholder="按业务域/分类筛选" style="width:170px">
          <el-option label="全部分类" value="" />
          <el-option v-for="c in topicCategories" :key="c" :label="c" :value="c" />
          <el-option label="未分类" value="__NONE__" />
        </el-select>
        <el-input v-model="filterKeyword" size="small" clearable placeholder="搜索主题名 / 备注..." style="width:240px" />
        <span class="muted" style="margin-left:auto">共 {{ filteredTopics.length }} / {{ topics.length }} 个主题</span>
      </div>
      <el-table :data="filteredTopics" v-loading="loading" empty-text="还没有 Kafka 主题">
        <el-table-column prop="name" label="主题名称" min-width="220">
          <template #default="{ row }">
            <code>{{ row.name }}</code>
            <el-tag v-if="row.cluster_only" size="small" type="info" style="margin-left: 8px">集群发现</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="业务域/分类" width="120">
          <template #default="{ row }">
            <el-tag v-if="row.category" size="small" effect="plain">{{ row.category }}</el-tag>
            <span v-else class="muted">未分类</span>
          </template>
        </el-table-column>
        <el-table-column prop="partitions" label="分区数" width="90" />
        <el-table-column prop="replication_factor" label="副本数" width="90" />
        <el-table-column label="保留时长" width="110">
          <template #default="{ row }">
            {{ Math.round((row.retention_ms || 604800000) / 86400000) }} 天
          </template>
        </el-table-column>
        <el-table-column label="来源任务" width="120">
          <template #default="{ row }">
            <el-link v-if="row.source_task_id" type="primary" @click="router.push(`/realtime/tasks/${row.source_task_id}`)">
              任务 #{{ row.source_task_id }}
            </el-link>
            <span v-else class="muted">手工创建</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="200" />
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openCatEdit(row)">设分类</el-button>
            <el-popconfirm v-if="!row.cluster_only" title="确定移除该主题记录？" @confirm="onDelete(row)">
              <template #reference>
                <el-button link type="danger">移除</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogOpen" title="新建 Kafka 主题" width="460px">
      <el-form label-width="96px">
        <el-form-item label="主题名称" required>
          <el-input v-model="form.name" placeholder="例如：cdc_ecommerce_oms_order" />
        </el-form-item>
        <el-form-item label="业务域/分类">
          <el-select
            v-model="form.category"
            filterable
            clearable
            placeholder="从系统业务域选择"
            style="width: 100%"
          >
            <el-option v-for="c in domainNames" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="分区数">
          <el-input-number v-model="form.partitions" :min="1" :max="32" />
        </el-form-item>
        <el-form-item label="副本数">
          <el-input-number v-model="form.replication_factor" :min="1" :max="3" />
        </el-form-item>
        <el-form-item label="保留天数">
          <el-input-number v-model="form.retention_days" :min="1" :max="90" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" placeholder="用途说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="catDlg.visible" title="设置主题业务域/分类" width="420px">
      <el-form label-width="92px">
        <el-form-item label="主题名称">
          <code>{{ catDlg.name }}</code>
        </el-form-item>
        <el-form-item label="业务域/分类">
          <el-select
            v-model="catDlg.category"
            filterable
            clearable
            placeholder="从系统业务域选择"
            style="width: 100%"
          >
            <el-option v-for="c in catFormOptions" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="catDlg.remark" placeholder="用途说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="catDlg.visible = false">取消</el-button>
        <el-button type="primary" :loading="catDlg.saving" @click="onSaveCat">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useDomainOptions } from '@/utils/domainStore'
import { createKafkaTopic, deleteKafkaTopic, listKafkaTopics, updateKafkaTopic } from '@/api'

const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const dialogOpen = ref(false)
const topics = ref([])
const { domainNames, ensureDomains, mergeWithExisting } = useDomainOptions()
const filterCategory = ref('')
const filterKeyword = ref('')
const topicCategories = computed(() => mergeWithExisting(topics.value.map(t => t.category)))
const catFormOptions = computed(() => {
  const cur = (catDlg.category || '').trim()
  return cur && !domainNames.value.includes(cur) ? [cur, ...domainNames.value] : domainNames.value
})
const filteredTopics = computed(() => {
  const kw = filterKeyword.value.trim().toLowerCase()
  return topics.value.filter(t => {
    const cat = (t.category || '').trim()
    if (filterCategory.value === '__NONE__' && cat) return false
    if (filterCategory.value && filterCategory.value !== '__NONE__' && cat !== filterCategory.value) return false
    if (kw && !`${t.name || ''} ${cat} ${t.remark || ''}`.toLowerCase().includes(kw)) return false
    return true
  })
})
const form = reactive({
  name: '',
  category: '',
  partitions: 1,
  replication_factor: 1,
  retention_days: 7,
  remark: ''
})
const catDlg = reactive({ visible: false, saving: false, name: '', category: '', remark: '' })

async function loadTopics() {
  loading.value = true
  try {
    const res = await listKafkaTopics()
    topics.value = res.data || []
  } catch (e) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.name = ''
  form.category = ''
  form.partitions = 1
  form.replication_factor = 1
  form.retention_days = 7
  form.remark = ''
  dialogOpen.value = true
}

function openCatEdit(row) {
  catDlg.name = row.name
  catDlg.category = row.category || ''
  catDlg.remark = row.remark || ''
  catDlg.visible = true
}

async function onSaveCat() {
  catDlg.saving = true
  try {
    await updateKafkaTopic(catDlg.name, { category: catDlg.category, remark: catDlg.remark })
    ElMessage.success('主题分类已更新')
    catDlg.visible = false
    loadTopics()
  } catch (e) {
    ElMessage.error(e?.message || '更新失败')
  } finally {
    catDlg.saving = false
  }
}

async function onCreate() {
  if (!form.name.trim()) return ElMessage.warning('请填写主题名称')
  saving.value = true
  try {
    const res = await createKafkaTopic({ ...form })
    ElMessage.success(res.data?.cluster_synced ? '主题已在 Kafka 创建' : '主题已登记到目录')
    dialogOpen.value = false
    loadTopics()
  } catch (e) {
    ElMessage.error(e?.message || '创建失败')
  } finally {
    saving.value = false
  }
}

async function onDelete(row) {
  try {
    await deleteKafkaTopic(row.name)
    ElMessage.success('已移除')
    loadTopics()
  } catch (e) {
    ElMessage.error(e?.message || '移除失败')
  }
}

onMounted(() => {
  ensureDomains()
  loadTopics()
})
</script>

<style scoped>
.tp-page { display: flex; flex-direction: column; gap: 14px; }
.tp-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.tp-head h2 { margin: 0 0 4px; font-size: 20px; color: #0f172a; }
.sub { margin: 0; font-size: 13px; color: #64748b; }
.tp-actions { display: flex; gap: 8px; }
.table-card { border-radius: 10px; }
.filter-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.muted { font-size: 12px; color: #94a3b8; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; color: #0f172a; }
</style>
