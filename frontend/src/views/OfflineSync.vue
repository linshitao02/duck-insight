<template>
  <div class="sync-page">
    <div class="page-head">
      <div>
        <h2>离线数据同步（DataX）</h2>
        <p>通过向导字段映射或 DataX JSON 脚本实现多数据源之间的全量/增量离线同步（支持 Hive / HDFS / Doris 等目标），并可直接浏览 HDFS 落盘文件。</p>
      </div>
      <div class="head-ops">
        <el-tooltip :content="status.hdfs?.message || (status.hdfs?.ok ? 'HDFS 正常' : 'HDFS 未就绪')" placement="bottom">
          <el-tag :type="status.hdfs?.ok ? 'success' : 'danger'" effect="light">
            HDFS: {{ status.hdfs?.ok ? '正常' : '未就绪' }}
          </el-tag>
        </el-tooltip>
        <el-tooltip :content="status.datax?.message || (status.datax?.ok ? 'DataX 就绪' : 'DataX 未就绪')" placement="bottom">
          <el-tag :type="status.datax?.ok ? 'success' : 'danger'" effect="light">
            DataX: {{ status.datax?.ok ? '就绪' : '未就绪' }}
          </el-tag>
        </el-tooltip>
        <el-button size="small" @click="loadAll">刷新状态</el-button>
        <el-button type="primary" size="small" @click="openTaskDlg()">新建离线同步任务</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-tabs v-model="activeTab">
        <el-tab-pane :label="`同步任务 (${filteredTasks.length}/${tasks.length})`" name="tasks">
          <div class="filter-bar">
            <el-select v-model="filterCategory" size="small" clearable placeholder="按业务域/分类筛选" style="width:170px">
              <el-option label="全部分类" value="" />
              <el-option v-for="c in taskCategories" :key="c" :label="c" :value="c" />
              <el-option label="未分类" value="__NONE__" />
            </el-select>
            <el-input v-model="filterKeyword" size="small" clearable placeholder="搜索任务名 / 源表 / 目标..." style="width:240px" />
          </div>
          <el-table :data="filteredTasks" stripe border size="small">
            <el-table-column prop="name" label="任务名称" min-width="180" />
            <el-table-column label="业务域/分类" width="120">
              <template #default="{ row }">
                <el-tag v-if="row.category" size="small" effect="plain">{{ row.category }}</el-tag>
                <span v-else class="muted">未分类</span>
              </template>
            </el-table-column>
            <el-table-column label="源表" min-width="180">
              <template #default="{ row }"><code>{{ row.source_db }}.{{ row.source_table }}</code></template>
            </el-table-column>
            <el-table-column label="目标存储" min-width="240">
              <template #default="{ row }">
                <el-tag size="small" :type="row.target_type === 'hdfs' ? 'primary' : 'success'" style="margin-right:6px">
                  {{ (row.target_type || 'hdfs').toUpperCase() }}
                </el-tag>
                <code>{{ row.target_path }}</code>
              </template>
            </el-table-column>
            <el-table-column label="模式" width="110">
              <template #default="{ row }">
                {{ row.sync_mode === 'incremental' ? '增量' : '全量' }} / {{ row.write_mode }}
              </template>
            </el-table-column>
            <el-table-column label="最近状态" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.last_status)">{{ row.last_status || 'IDLE' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="last_rows" label="写入行数" width="95" />
            <el-table-column prop="last_run_time" label="最近执行" width="165" />
            <el-table-column label="操作" width="210" fixed="right">
              <template #default="{ row }">
                <el-button link type="success" :loading="runningId === row.id" @click="onRun(row)">立即同步</el-button>
                <el-button link type="primary" @click="openTaskDlg(row)">编辑</el-button>
                <el-button link type="danger" @click="onDelete(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`执行记录 (${runs.length})`" name="runs">
          <el-table :data="runs" stripe border size="small">
            <el-table-column prop="id" label="ID" width="65" />
            <el-table-column prop="task_id" label="任务ID" width="75" />
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="读/写/错" width="130">
              <template #default="{ row }">{{ row.read_rows }} / {{ row.write_rows }} / {{ row.error_rows }}</template>
            </el-table-column>
            <el-table-column prop="elapsed_ms" label="耗时(ms)" width="95" />
            <el-table-column prop="output_path" label="目标路径" min-width="220" show-overflow-tooltip />
            <el-table-column prop="trigger_by" label="触发方式" width="110" />
            <el-table-column prop="start_time" label="开始时间" width="165" />
            <el-table-column label="日志" width="80" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openLog(row)">查看</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="Hadoop HDFS 文件浏览器" name="hdfs">
          <div class="hdfs-bar">
            <el-input v-model="hdfsPath" size="small" style="max-width:420px" placeholder="/warehouse" @keyup.enter="loadHdfs" />
            <el-button size="small" type="primary" @click="loadHdfs">浏览目录</el-button>
            <el-button size="small" @click="goParentHdfs">上级目录</el-button>
            <el-button size="small" @click="hdfsPath='/warehouse'; loadHdfs()">/warehouse</el-button>
            <span class="muted">{{ status.hdfs?.default_fs }}</span>
          </div>
          <el-table :data="hdfsItems" stripe border size="small">
            <el-table-column label="名称" min-width="240">
              <template #default="{ row }">
                <el-button v-if="row.type === 'DIRECTORY'" link type="primary" @click="hdfsPath = row.path; loadHdfs()">
                  [目录] {{ row.name }}
                </el-button>
                <span v-else>{{ row.name }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="type" label="类型" width="110" />
            <el-table-column prop="length" label="字节数" width="120" />
            <el-table-column label="操作" width="110">
              <template #default="{ row }">
                <el-button v-if="row.type === 'FILE'" link type="primary" @click="onPreviewHdfs(row)">预览内容</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="hdfsPreview.path" class="preview-box">
            <div class="preview-head">
              <strong>HDFS 文件预览：<code>{{ hdfsPreview.path }}</code>（前 {{ hdfsPreview.lines.length }} 行）</strong>
              <el-button link size="small" @click="hdfsPreview.path = ''">关闭</el-button>
            </div>
            <pre class="code-pre">{{ hdfsPreview.lines.join('\n') || '(空文件)' }}</pre>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <!-- 新建/编辑同步任务弹窗 -->
    <el-dialog v-model="dlg.visible" :title="dlg.id ? '编辑离线同步任务' : '新建离线同步任务'" width="860px" destroy-on-close>
      <el-form ref="formRef" :model="dlg.form" :rules="formRules" label-width="110px" size="small">
        <el-row :gutter="12">
          <el-col :span="10">
            <el-form-item label="任务名称" prop="name" required>
              <el-input v-model="dlg.form.name" placeholder="如：订单明细同步到 HDFS ODS" />
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="业务域/分类">
              <el-select
                v-model="dlg.form.category"
                filterable
                clearable
                placeholder="从系统业务域选择"
                style="width:100%"
              >
                <el-option v-for="c in formCategoryOptions" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="配置模式" label-width="80px">
              <el-radio-group v-model="dlg.form.edit_mode">
                <el-radio-button value="wizard">向导映射</el-radio-button>
                <el-radio-button value="json">DataX JSON</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="源数据源" prop="source_id" required>
              <el-select v-model="dlg.form.source_id" filterable clearable placeholder="请选择源数据源" style="width:100%" @change="onSourceChange">
                <el-option v-for="ds in dataSources" :key="ds.id" :label="`${ds.name} (${ds.engine})`" :value="ds.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="源库" prop="source_db" required>
              <el-select v-model="dlg.form.source_db" filterable allow-create placeholder="请选择源库" style="width:100%" @change="loadSourceTables">
                <el-option v-for="d in sourceDbs" :key="d.name" :label="d.name" :value="d.name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="源表" prop="source_table" required>
              <el-select v-model="dlg.form.source_table" filterable allow-create placeholder="请选择源表" style="width:100%" @change="onSourceTableChange">
                <el-option v-for="t in sourceTables" :key="t.table_name" :label="`${t.table_name} (${t.table_rows || 0}行)`" :value="t.table_name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="2">
            <el-button size="small" @click="loadSourceTables">刷新</el-button>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="目标类型" prop="target_type" required>
              <el-select v-model="dlg.form.target_type" placeholder="请选择目标类型" style="width:100%" @change="onTargetTypeChange">
                <el-option label="Hadoop HDFS" value="hdfs" />
                <el-option label="Apache Hive" value="hive" />
                <el-option label="Apache Doris" value="doris" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="dlg.form.target_type === 'hive'" :span="8">
            <el-form-item label="Hive 目标库" required>
              <el-select
                v-model="hiveTargetDb"
                filterable
                allow-create
                default-first-option
                placeholder="选择或手写库名（如 ods）"
                style="width:100%"
                @change="onHiveTargetDbChange"
              >
                <el-option v-for="d in hiveTargetDbs" :key="d.name" :label="d.name" :value="d.name" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="dlg.form.target_type === 'hive'" :span="8">
            <el-form-item label="Hive 目标表" prop="target_path" required>
              <el-select
                v-model="hiveTargetTable"
                filterable
                allow-create
                default-first-option
                placeholder="选择已有表或手写新表名"
                style="width:100%"
                @change="syncHiveTargetPath"
              >
                <el-option v-for="t in hiveTargetTables" :key="t.table" :label="t.table" :value="t.table" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-else :span="16">
            <el-form-item :label="dlg.form.target_type === 'doris' ? 'Doris 目标表名' : 'HDFS 目标路径'" prop="target_path" required>
              <el-input
                v-model="dlg.form.target_path"
                :placeholder="dlg.form.target_type === 'doris' ? '请输入 Doris 目标表名，如 ods_order_item' : '请输入 HDFS 目标路径，如 /warehouse/ods/ods_order_item'"
                @blur="dlg.form.target_type === 'doris' && loadTargetColumns(true)"
                @keyup.enter="dlg.form.target_type === 'doris' && loadTargetColumns(true)"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="同步方式">
              <el-select v-model="dlg.form.sync_mode" style="width:100%">
                <el-option label="全量同步" value="full" />
                <el-option label="按字段增量" value="incremental" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="写入模式">
              <el-select v-model="dlg.form.write_mode" style="width:100%">
                <el-option label="覆盖 (truncate)" value="truncate" />
                <el-option label="追加 (append)" value="append" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="文件格式">
              <el-select v-model="dlg.form.file_type" style="width:100%" :disabled="dlg.form.target_type === 'doris'">
                <el-option label="TEXT (TSV)" value="text" />
                <el-option label="ORC" value="orc" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="增量字段">
              <el-input v-model="dlg.form.incremental_col" placeholder="增量模式可选，如 updated_at" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="WHERE 过滤">
              <el-input v-model="dlg.form.where_clause" placeholder="可选过滤条件，如 status='PAID'" />
            </el-form-item>
          </el-col>
        </el-row>

        <template v-if="dlg.form.edit_mode === 'wizard'">
          <div class="sub-head">
            <span>
              字段映射（源端 {{ dlg.form.columns.length }} 列
              <template v-if="dlg.form.target_type === 'hive' || dlg.form.target_type === 'doris'">
                / 目标端 {{ targetSchema.exists ? `${targetSchema.columns.length} 列（已存在）` : '新表（同步时自动创建）' }}
              </template>）
            </span>
            <div style="display:flex;gap:6px;align-items:center">
              <el-button
                v-if="dlg.form.target_type === 'hive' || dlg.form.target_type === 'doris'"
                size="small"
                :loading="targetSchema.loading"
                @click="loadTargetColumns(true)"
              >
                读取目标结构
              </el-button>
              <el-button
                v-if="targetSchema.exists"
                size="small"
                @click="applyTargetColumnMatch"
              >
                同名自动匹配
              </el-button>
              <el-button size="small" @click="onPreviewJson">预览生成的 DataX JSON</el-button>
            </div>
          </div>

          <!-- 目标表完整结构展示（两端全部可见：已匹配标绿，未匹配标灰） -->
          <div v-if="targetSchema.exists && targetSchema.columns.length" class="target-schema-bar">
            <span class="ts-label">目标表结构（{{ targetSchema.columns.length }} 列）：</span>
            <el-tag
              v-for="tc in targetSchema.columns"
              :key="tc.name"
              size="small"
              :type="mappedDstSet.has(tc.name.toLowerCase()) ? 'success' : 'info'"
              effect="plain"
            >
              {{ tc.name }} <span style="opacity:.7">({{ tc.type }})</span>
            </el-tag>
          </div>

          <el-table :data="dlg.form.columns" border size="small" max-height="240">
            <el-table-column label="启用" width="60">
              <template #default="{ row }"><el-checkbox v-model="row.enabled" /></template>
            </el-table-column>
            <el-table-column prop="src" label="源字段" width="145" />
            <el-table-column prop="src_type" label="源类型" width="105" />
            <el-table-column label="目标字段" width="180">
              <template #default="{ row }">
                <el-select
                  v-if="targetSchema.exists"
                  v-model="row.dst"
                  size="small"
                  clearable
                  filterable
                  allow-create
                  placeholder="未匹配（留空）"
                  style="width:100%"
                  @change="onTargetFieldSelect(row)"
                >
                  <el-option
                    v-for="tc in targetSchema.columns"
                    :key="tc.name"
                    :label="`${tc.name} (${tc.type})`"
                    :value="tc.name"
                  />
                </el-select>
                <el-input v-else v-model="row.dst" size="small" />
              </template>
            </el-table-column>
            <el-table-column label="目标类型" width="140">
              <template #default="{ row }">
                <el-select v-model="row.dst_type" size="small" filterable allow-create>
                  <el-option v-for="t in typeOptions" :key="t" :label="t" :value="t" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column prop="comment" label="注释" show-overflow-tooltip />
          </el-table>
        </template>

        <el-form-item v-else label="DataX JSON">
          <el-input v-model="dlg.form.datax_json" type="textarea" :rows="12" class="mono-input" />
        </el-form-item>

        <pre v-if="previewJsonText && dlg.form.edit_mode === 'wizard'" class="code-pre" style="margin-top:10px">{{ previewJsonText }}</pre>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitTask">保存任务</el-button>
      </template>
    </el-dialog>

    <!-- 日志弹窗 -->
    <el-dialog v-model="logDlg.visible" title="DataX 执行日志" width="820px">
      <div v-if="logDlg.row?.error_msg" style="margin-bottom:10px">
        <el-alert type="error" :title="logDlg.row.error_msg" :closable="false" show-icon />
      </div>
      <pre class="code-pre" style="max-height:460px">{{ logDlg.row?.log_text || '暂无日志' }}</pre>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useDomainOptions } from '@/utils/domainStore'
import {
  getOfflineSyncStatus, listOfflineSourceTables, getOfflineSourceColumns, getOfflineTargetColumns,
  previewOfflineDataxJson, listOfflineSyncTasks, saveOfflineSyncTask,
  deleteOfflineSyncTask, runOfflineSyncTask, listOfflineSyncRuns,
  listHdfsDir, previewHdfsFile, listDataSources, listSourceDatabases, listSourceTables,
  getOfflineTypeOptions,
} from '@/api'

const activeTab = ref('tasks')
const status = reactive({ hdfs: {}, datax: {} })
const tasks = ref([])
const { domainNames, ensureDomains, mergeWithExisting } = useDomainOptions()
const filterCategory = ref('')
const filterKeyword = ref('')
const taskCategories = computed(() => mergeWithExisting(tasks.value.map(t => t.category)))
const formCategoryOptions = computed(() => {
  const cur = (dlg.form.category || '').trim()
  return cur && !domainNames.value.includes(cur) ? [cur, ...domainNames.value] : domainNames.value
})
const filteredTasks = computed(() => {
  const kw = filterKeyword.value.trim().toLowerCase()
  return tasks.value.filter(t => {
    const cat = (t.category || '').trim()
    if (filterCategory.value === '__NONE__' && cat) return false
    if (filterCategory.value && filterCategory.value !== '__NONE__' && cat !== filterCategory.value) return false
    if (kw && !`${t.name || ''} ${cat} ${t.source_db || ''}.${t.source_table || ''} ${t.target_path || ''}`.toLowerCase().includes(kw)) return false
    return true
  })
})
const runs = ref([])
const dataSources = ref([])
const sourceDbs = ref([])
const sourceTables = ref([])
const hiveTargetDb = ref('ods')
const hiveTargetTable = ref('')
const hiveTargetDbs = ref([])
const hiveTargetTables = ref([])
const typeOptions = ref([])
const targetSchema = reactive({ loading: false, exists: false, columns: [] })

const mappedDstSet = computed(() => {
  const s = new Set()
  for (const c of dlg.form.columns || []) {
    if (c.enabled && c.dst) s.add(String(c.dst).toLowerCase())
  }
  return s
})

const applyTargetColumnMatch = () => {
  if (!targetSchema.exists || !targetSchema.columns.length) return
  const map = new Map()
  for (const tc of targetSchema.columns) {
    map.set(String(tc.name).toLowerCase(), tc)
  }
  for (const row of dlg.form.columns || []) {
    const key = String(row.src || '').toLowerCase()
    const matched = map.get(key)
    if (matched) {
      row.dst = matched.name
      row.dst_type = matched.type || row.dst_type
      row.enabled = true
    } else {
      row.dst = ''
      row.enabled = false
    }
  }
}

const onTargetFieldSelect = (row) => {
  const val = (row.dst || '').trim()
  if (!val) {
    row.enabled = false
    return
  }
  row.enabled = true
  const hit = targetSchema.columns.find(tc => tc.name.toLowerCase() === val.toLowerCase())
  if (hit && hit.type) {
    row.dst_type = hit.type
  }
}

const loadTargetColumns = async (autoMatch = true) => {
  const tt = (dlg.form.target_type || '').toLowerCase()
  if (tt !== 'hive' && tt !== 'doris') {
    targetSchema.exists = false
    targetSchema.columns = []
    return
  }
  const db = tt === 'hive' ? (hiveTargetDb.value || 'ods') : ''
  const tbl = tt === 'hive' ? (hiveTargetTable.value || '') : (dlg.form.target_path || '')
  if (!tbl.trim()) {
    targetSchema.exists = false
    targetSchema.columns = []
    return
  }
  targetSchema.loading = true
  try {
    const res = await getOfflineTargetColumns({ target_type: tt, database: db, table: tbl.trim() })
    targetSchema.exists = !!res.data?.exists
    targetSchema.columns = res.data?.columns || []
    if (autoMatch && targetSchema.exists && dlg.form.columns.length) {
      applyTargetColumnMatch()
    }
  } catch (e) {
    targetSchema.exists = false
    targetSchema.columns = []
  } finally {
    targetSchema.loading = false
  }
}

// 目标表名默认值：源表已以 ods_ 开头时不再重复加前缀（避免 ods_ods_xxx）
const odsName = (tbl) => (tbl && tbl.startsWith('ods_') ? tbl : `ods_${tbl}`)
const runningId = ref(null)
const hdfsPath = ref('/warehouse')
const hdfsItems = ref([])
const hdfsPreview = reactive({ path: '', lines: [] })
const previewJsonText = ref('')
const logDlg = reactive({ visible: false, row: null })

const formRef = ref(null)
const formRules = {
  name: [{ required: true, message: '请输入任务名称', trigger: 'blur' }],
  source_id: [{ required: true, message: '请选择源数据源', trigger: 'change' }],
  source_db: [{ required: true, message: '请选择源库', trigger: 'change' }],
  source_table: [{ required: true, message: '请选择源表', trigger: 'change' }],
  target_type: [{ required: true, message: '请选择目标类型', trigger: 'change' }],
  target_path: [{ required: true, message: '请填写目标路径或目标表', trigger: 'change' }],
}

const dlg = reactive({
  visible: false,
  id: null,
  form: {
    name: '', category: '', description: '', source_id: null, source_db: '', source_table: '',
    target_type: '', target_path: '', file_type: 'text',
    write_mode: 'truncate', sync_mode: 'full', incremental_col: '', where_clause: '',
    channel_num: 1, edit_mode: 'wizard', columns: [], datax_json: '',
  },
})

const statusTag = (s) => ({ SUCCESS: 'success', RUNNING: 'warning', FAILED: 'danger' }[s] || 'info')

const loadAll = async () => {
  const [stRes, tRes, rRes, dsRes] = await Promise.all([
    getOfflineSyncStatus().catch(() => ({ data: {} })),
    listOfflineSyncTasks().catch(() => ({ data: [] })),
    listOfflineSyncRuns({ limit: 40 }).catch(() => ({ data: [] })),
    listDataSources({ page: 1, page_size: 100 }).catch(() => ({ data: [] })),
  ])
  Object.assign(status, stRes.data || {})
  tasks.value = tRes.data || []
  runs.value = rRes.data || []
  const dsRaw = dsRes.data
  dataSources.value = Array.isArray(dsRaw) ? dsRaw : (dsRaw?.items || [])
}

const loadSourceDbs = async (sid) => {
  if (!sid) {
    sourceDbs.value = [{ name: 'ecommerce' }]
    return
  }
  try {
    const res = await listSourceDatabases(sid)
    sourceDbs.value = res.data?.items || []
    if (res.data?.default && !dlg.form.source_db) {
      dlg.form.source_db = res.data.default
    } else if (sourceDbs.value.length && !sourceDbs.value.some(d => d.name === dlg.form.source_db)) {
      dlg.form.source_db = sourceDbs.value[0].name
    }
  } catch (e) {
    sourceDbs.value = []
  }
}

const onSourceChange = async (sid) => {
  dlg.form.source_db = ''
  dlg.form.source_table = ''
  dlg.form.columns = []
  await loadSourceDbs(sid)
  await loadSourceTables()
}

const getHiveSourceId = () => {
  const h = dataSources.value.find(d => (d.engine || '').toLowerCase() === 'hive')
  return h?.id || null
}

const syncHiveTargetPath = () => {
  const db = (hiveTargetDb.value || 'ods').trim()
  const tb = (hiveTargetTable.value || '').trim()
  dlg.form.target_path = tb ? `${db}.${tb}` : db
  if (tb) loadTargetColumns(true)
}

const loadHiveTargetDbs = async () => {
  const hid = getHiveSourceId()
  if (!hid) {
    hiveTargetDbs.value = [{ name: 'ods' }, { name: 'default' }]
    return
  }
  try {
    const res = await listSourceDatabases(hid)
    hiveTargetDbs.value = res.data?.items || []
  } catch (e) {
    hiveTargetDbs.value = [{ name: 'ods' }, { name: 'default' }]
  }
}

const loadHiveTargetTables = async (db) => {
  const hid = getHiveSourceId()
  if (!hid || !db) {
    hiveTargetTables.value = []
    return
  }
  try {
    const res = await listSourceTables(hid, [db])
    hiveTargetTables.value = res.data?.items || []
  } catch (e) {
    hiveTargetTables.value = []
  }
}

const onHiveTargetDbChange = async (db) => {
  syncHiveTargetPath()
  await loadHiveTargetTables(db)
}

const initHiveTargetFromPath = async () => {
  const raw = (dlg.form.target_path || '').trim()
  if (raw.includes('.') && !raw.startsWith('/')) {
    const [db, tb] = raw.split('.', 2)
    hiveTargetDb.value = db || 'ods'
    hiveTargetTable.value = tb || ''
  } else {
    hiveTargetDb.value = 'ods'
    hiveTargetTable.value = dlg.form.source_table ? odsName(dlg.form.source_table) : ''
  }
  syncHiveTargetPath()
  await loadHiveTargetDbs()
  await loadHiveTargetTables(hiveTargetDb.value)
}

// 按目标类型加载可选的目标逻辑类型（后端按 DataX 插件 / 目标引擎的类型表返回）
const loadTypeOptions = async (t) => {
  try {
    const res = await getOfflineTypeOptions({ target_type: t || 'hdfs' })
    typeOptions.value = res.data?.options || []
  } catch (e) {
    typeOptions.value = []
  }
}

// 切换目标类型后，按新目标重新推导每个字段的目标类型，保留用户已改的目标字段名与启用状态
const refreshColumnTypes = async (t) => {
  if (!dlg.form.source_table || !dlg.form.columns.length) return
  try {
    const res = await getOfflineSourceColumns({
      source_id: dlg.form.source_id || undefined,
      database: dlg.form.source_db,
      table: dlg.form.source_table,
      target_type: t || 'hdfs',
    })
    const fresh = new Map((res.data || []).map(c => [c.src, c]))
    dlg.form.columns = dlg.form.columns.map(c => {
      const f = fresh.get(c.src)
      return f ? { ...c, dst_type: f.dst_type } : c
    })
  } catch (e) {
    // 保持原值
  }
}

const onTargetTypeChange = async (t) => {
  await loadTypeOptions(t)
  await refreshColumnTypes(t)
  const tbl = dlg.form.source_table || 'table_name'
  if (t === 'hive') {
    if (!dlg.form.target_path || dlg.form.target_path.startsWith('/')) {
      dlg.form.target_path = `ods.${odsName(tbl)}`
    }
    await initHiveTargetFromPath()
  } else if (t === 'hdfs') {
    if (!dlg.form.target_path || !dlg.form.target_path.startsWith('/')) {
      dlg.form.target_path = `/warehouse/ods/${odsName(tbl)}`
    }
  } else if (t === 'doris') {
    if (!dlg.form.target_path || dlg.form.target_path.startsWith('/') || dlg.form.target_path.includes('.')) {
      dlg.form.target_path = odsName(tbl)
    }
  }
}

const loadSourceTables = async () => {
  try {
    const res = await listOfflineSourceTables({
      source_id: dlg.form.source_id || undefined,
      database: dlg.form.source_db || undefined,
    })
    sourceTables.value = res.data?.tables || []
  } catch (e) {
    sourceTables.value = []
  }
}

const onSourceTableChange = async (tbl) => {
  if (!tbl) return
  if (!dlg.form.name) {
    const tLabel = dlg.form.target_type === 'hive' ? 'Hive' : (dlg.form.target_type === 'doris' ? 'Doris' : 'HDFS')
    dlg.form.name = `同步_${tbl}_到${tLabel}`
  }
  if (!dlg.form.target_path || dlg.form.target_path === '/warehouse/ods/') {
    dlg.form.target_path = dlg.form.target_type === 'hive'
      ? `ods.${odsName(tbl)}`
      : (dlg.form.target_type === 'doris' ? odsName(tbl) : `/warehouse/ods/${odsName(tbl)}`)
  }
  const res = await getOfflineSourceColumns({
    source_id: dlg.form.source_id || undefined,
    database: dlg.form.source_db,
    table: tbl,
    target_type: dlg.form.target_type || 'hdfs',
  })
  dlg.form.columns = res.data || []
  await loadTargetColumns(true)
}

const openTaskDlg = async (row) => {
  previewJsonText.value = ''
  dlg.id = row?.id || null
  if (row) {
    Object.assign(dlg.form, {
      name: row.name, category: row.category || '', description: row.description || '',
      source_id: row.source_id || null,
      source_db: row.source_db || 'ecommerce', source_table: row.source_table || '',
      target_type: row.target_type || 'hdfs', target_path: row.target_path || '',
      file_type: row.file_type || 'text', write_mode: row.write_mode || 'truncate',
      sync_mode: row.sync_mode || 'full', incremental_col: row.incremental_col || '',
      where_clause: row.where_clause || '', channel_num: row.channel_num || 1,
      edit_mode: row.edit_mode || 'wizard', columns: (row.columns || []).map(c => ({ ...c })),
      datax_json: typeof row.datax_json === 'string' ? row.datax_json : (row.datax_json ? JSON.stringify(row.datax_json, null, 2) : ''),
    })
  } else {
    sourceDbs.value = []
    sourceTables.value = []
    hiveTargetDb.value = ''
    hiveTargetTable.value = ''
    hiveTargetTables.value = []
    Object.assign(dlg.form, {
      name: '', category: '', description: '',
      source_id: null,
      source_db: '', source_table: '',
      target_type: '', target_path: '', file_type: 'text',
      write_mode: 'truncate', sync_mode: 'full', incremental_col: '', where_clause: '',
      channel_num: 1, edit_mode: 'wizard', columns: [], datax_json: '',
    })
  }
  dlg.visible = true
  if (dlg.form.source_id) {
    await loadSourceDbs(dlg.form.source_id)
    await loadSourceTables()
  }
  if (dlg.form.target_type === 'hive') {
    await initHiveTargetFromPath()
  }
  await loadTypeOptions(dlg.form.target_type || 'hdfs')
}

const onPreviewJson = async () => {
  const res = await previewOfflineDataxJson(dlg.form)
  previewJsonText.value = JSON.stringify(res.data, null, 2)
}

const submitTask = async () => {
  if (dlg.form.target_type === 'hive') {
    syncHiveTargetPath()
    if (!hiveTargetDb.value || !hiveTargetTable.value) {
      ElMessage.warning('请选择或填写 Hive 目标库和目标表')
      return
    }
  }
  try {
    await formRef.value?.validate()
  } catch {
    return
  }
  await saveOfflineSyncTask(dlg.form, dlg.id)
  ElMessage.success('已保存离线同步任务')
  dlg.visible = false
  await loadAll()
}

const onRun = async (row) => {
  runningId.value = row.id
  try {
    const res = await runOfflineSyncTask(row.id)
    if (res.data?.status === 'SUCCESS') {
      ElMessage.success(`同步成功：写入 ${res.data.write_rows} 行，耗时 ${res.data.elapsed_ms} ms`)
    } else {
      ElMessage.error(res.data?.error_msg || '同步失败，请查看日志')
    }
    await loadAll()
  } finally {
    runningId.value = null
  }
}

const onDelete = async (row) => {
  await ElMessageBox.confirm(`确认删除离线同步任务「${row.name}」？`, '删除确认', { type: 'warning' })
  await deleteOfflineSyncTask(row.id)
  ElMessage.success('已删除')
  await loadAll()
}

const openLog = (row) => {
  logDlg.row = row
  logDlg.visible = true
}

const loadHdfs = async () => {
  const res = await listHdfsDir(hdfsPath.value || '/warehouse')
  hdfsItems.value = res.data?.items || []
}

const goParentHdfs = () => {
  const parts = (hdfsPath.value || '/').split('/').filter(Boolean)
  parts.pop()
  hdfsPath.value = '/' + parts.join('/')
  loadHdfs()
}

const onPreviewHdfs = async (row) => {
  const res = await previewHdfsFile(row.path)
  hdfsPreview.path = row.path
  hdfsPreview.lines = res.data?.lines || []
}

onMounted(async () => {
  ensureDomains()
  await loadAll()
  await loadHdfs()
})
</script>

<style scoped>
.sync-page { display: flex; flex-direction: column; gap: 12px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); }
.head-ops { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.filter-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.hdfs-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.muted { font-size: 12px; color: var(--muted); }
.sub-head { display: flex; justify-content: space-between; align-items: center; margin: 8px 0; font-size: 13px; font-weight: 600; }
.target-schema-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  padding: 8px 10px; margin-bottom: 8px;
  background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; font-size: 12px;
}
.ts-label { font-weight: 600; color: #334155; }
.preview-box { margin-top: 12px; border: 1px solid var(--line); border-radius: 8px; padding: 10px; background: #f8fafc; }
.preview-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; }
.code-pre { margin: 0; padding: 10px; background: #0f172a; color: #e2e8f0; border-radius: 8px; font-size: 12px; overflow: auto; max-height: 280px; }
.mono-input :deep(textarea) { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
</style>
