import request from '@/utils/request'

export const getOverview = () => request({ url: '/dashboard/overview' })

export const listProjects = (params) => request({ url: '/project/list', params })
export const getProject = (id) => request({ url: `/project/${id}` })
export const createProject = (data) => request({ url: '/project', method: 'post', data })
export const updateProject = (id, data) => request({ url: `/project/${id}`, method: 'put', data })
export const deleteProject = (id) => request({ url: `/project/${id}`, method: 'delete' })

export const listDatasets = (params) => request({ url: '/dataset/list', params })
export const uploadDatasets = (form) => request({ url: '/dataset/upload', method: 'post', data: form, headers: { 'Content-Type': 'multipart/form-data' } })
export const previewDataset = (id, params) => request({ url: `/dataset/${id}/preview`, params })
export const getDataset = (id) => request({ url: `/dataset/${id}` })
export const updateRoles = (id, roles) => request({ url: `/dataset/${id}/roles`, method: 'put', data: { roles } })
export const updateDatasetSchema = (id, data) => request({ url: `/dataset/${id}/schema`, method: 'put', data })
export const updateDatasetMeta = (id, data) => request({ url: `/dataset/${id}/meta`, method: 'put', data })
export const deleteDataset = (id) => request({ url: `/dataset/${id}`, method: 'delete' })
export const suggestJoins = (dataset_ids) => request({ url: '/dataset/suggest-joins', method: 'post', data: { dataset_ids } })
export const createBundle = (data) => request({ url: '/dataset/bundle', method: 'post', data })
export const rebuildBundle = (id, data) => request({ url: `/dataset/bundle/${id}/rebuild`, method: 'put', data })
export const listBundles = (params) => request({ url: '/dataset/bundle/list', params })
export const getBundle = (id) => request({ url: `/dataset/bundle/${id}` })
export const previewBundle = (id, params) => request({ url: `/dataset/bundle/${id}/preview`, params })
export const deleteBundle = (id) => request({ url: `/dataset/bundle/${id}`, method: 'delete' })
export const importDemo = (project_id, max_rows = 80000) => request({
  url: '/dataset/import-demo',
  method: 'post',
  data: { project_id, max_rows }
})
export const importExtremeWeather = (project_id, force_rebuild = false) => request({
  url: '/dataset/import-extreme-weather',
  method: 'post',
  data: { project_id, force_rebuild }
})

export const listDataSources = (params) => request({ url: '/datasource/list', params })
export const getDataSource = (id) => request({ url: `/datasource/${id}` })
export const saveDataSource = (data, id) => id
  ? request({ url: `/datasource/${id}`, method: 'put', data })
  : request({ url: '/datasource', method: 'post', data })
export const deleteDataSource = (id) => request({ url: `/datasource/${id}`, method: 'delete' })
export const testDataSource = (data, id) => id
  ? request({ url: `/datasource/${id}/test`, method: 'post', data: data || {} })
  : request({ url: '/datasource/test', method: 'post', data })
export const listSourceDatabases = (id) => request({ url: `/datasource/${id}/databases` })
export const listSourceTables = (id, databases) => request({
  url: `/datasource/${id}/tables`,
  method: 'post',
  data: { databases }
})
export const importSourceTables = (id, data) => request({
  url: `/datasource/${id}/import`,
  method: 'post',
  data
})
export const previewSourceTable = (id, data) => request({
  url: `/datasource/${id}/preview`,
  method: 'post',
  data
})
export const attachLiveTable = (id, data) => request({
  url: `/datasource/${id}/attach-live`,
  method: 'post',
  data
})

export const listOps = () => request({ url: '/clean/ops' })
export const listRules = (params) => request({ url: '/clean/rule/list', params })
export const getRule = (id) => request({ url: `/clean/rule/${id}` })
export const saveRule = (data, id) => id
  ? request({ url: `/clean/rule/${id}`, method: 'put', data })
  : request({ url: '/clean/rule', method: 'post', data })
export const copyRule = (id, data) => request({
  url: `/clean/rule/${id}/copy`,
  method: 'post',
  data: data || {}
})
export const deleteRule = (id) => request({ url: `/clean/rule/${id}`, method: 'delete' })
export const previewClean = (data) => request({ url: '/clean/preview', method: 'post', data })
export const probeCleanTokens = (data) => request({ url: '/clean/probe-tokens', method: 'post', data })
export const getCleanSourceSchema = (params) => request({ url: '/clean/source-schema', params })
export const bindRule = (data) => request({ url: '/clean/bind', method: 'post', data })
export const listBindings = (params) => request({ url: '/clean/bind/list', params })
export const getBinding = (id) => request({ url: `/clean/bind/${id}` })
export const previewBinding = (id, params) => request({ url: `/clean/bind/${id}/preview`, params })
export const deleteBinding = (id, force = false) => request({
  url: `/clean/bind/${id}`,
  method: 'delete',
  params: force ? { force: 1 } : undefined
})

export const getZoo = () => request({ url: '/model/zoo' })
export const listJobs = (params) => request({ url: '/model/list', params })
export const getJob = (id) => request({ url: `/model/${id}` })
export const deleteJob = (id) => request({ url: `/model/${id}`, method: 'delete' })
export const deleteJobs = (ids) => request({ url: '/model/batch-delete', method: 'post', data: { ids } })
export const startTrain = (data) => request({ url: '/model/train', method: 'post', data })
export const compareJobs = (job_ids) => request({ url: '/model/compare', method: 'post', data: { job_ids } })
export const createInsight = (data) => request({ url: '/model/insight', method: 'post', data })
export const listInsights = (params) => request({ url: '/model/insight/list', params })
export const getInsight = (id) => request({ url: `/model/insight/${id}` })
export const deleteInsight = (id) => request({ url: `/model/insight/${id}`, method: 'delete' })
export const deleteInsights = (ids) => request({ url: '/model/insight/batch-delete', method: 'post', data: { ids } })
export const exportTrainPack = (id) => request({ url: `/model/${id}/export`, responseType: 'blob' })
export const exportInsightMd = (id) => request({ url: `/model/${id}/insight.md`, responseType: 'blob' })
export const exportInsightById = (id, fmt = 'md') => request({
  url: `/model/insight/${id}/export.${fmt}`,
  responseType: 'blob'
})

export const predictColumns = (id) => request({ url: `/predict/columns/${id}` })
export const runPredict = (data) => request({ url: '/predict/run', method: 'post', data })
export const runPredictExcel = (form) => request({ url: '/predict/run', method: 'post', data: form, headers: { 'Content-Type': 'multipart/form-data' } })
export const listPredicts = (params) => request({ url: '/predict/list', params })
export const getPredict = (id) => request({ url: `/predict/${id}` })
export const deletePredict = (id) => request({ url: `/predict/${id}`, method: 'delete' })
export const deletePredicts = (ids) => request({ url: '/predict/batch-delete', method: 'post', data: { ids } })
export const analyzePredict = (id, data) => request({ url: `/predict/${id}/analyze`, method: 'post', data })

export const listLLM = (params) => request({ url: '/llm/list', params })
export const saveLLM = (data, id) => id
  ? request({ url: `/llm/${id}`, method: 'put', data })
  : request({ url: '/llm', method: 'post', data })
export const deleteLLM = (id) => request({ url: `/llm/${id}`, method: 'delete' })
export const listPrompts = (params) => request({ url: '/prompt/list', params })
export const savePrompt = (data, id) => id
  ? request({ url: `/prompt/${id}`, method: 'put', data })
  : request({ url: '/prompt', method: 'post', data })
export const deletePrompt = (id) => request({ url: `/prompt/${id}`, method: 'delete' })

export const ragStatus = () => request({ url: '/rag/status' })
export const ragDocs = (params) => request({ url: '/rag/docs', params })
export const ragDocDetail = (name) => request({ url: '/rag/docs/detail', params: { name } })
export const ragChunks = (params) => request({ url: '/rag/chunks', params })
export const ragUpload = (form) => request({ url: '/rag/docs', method: 'post', data: form, headers: { 'Content-Type': 'multipart/form-data' } })
export const ragDelete = (name) => request({ url: '/rag/docs', method: 'delete', data: { name } })
export const ragRebuild = () => request({ url: '/rag/rebuild', method: 'post' })
export const ragAsk = (data) => request({ url: '/rag/ask', method: 'post', data })
export const ragUpdateDocPermission = (data) => request({ url: '/rag/docs/permission', method: 'put', data })

// 指标口径目录 / 术语 / SQL 示例 / 权限策略
export const listMetrics = (params) => request({ url: '/metric', params })
export const saveMetric = (data, id) => id
  ? request({ url: `/metric/${id}`, method: 'put', data })
  : request({ url: '/metric', method: 'post', data })
export const deleteMetric = (id) => request({ url: `/metric/${id}`, method: 'delete' })
export const publishMetric = (code) => request({ url: `/metric/${encodeURIComponent(code)}/publish`, method: 'post' })
export const publishAllMetrics = () => request({ url: '/metric/publish-all', method: 'post' })
export const previewMetric = (code) => request({ url: `/metric/${encodeURIComponent(code)}/preview` })
export const validateMetricSql = (data) => request({ url: '/metric/sql/validate', method: 'post', data, timeout: 30000 })
export const dryRunMetricSql = (data) => request({ url: '/metric/sql/dry-run', method: 'post', data, timeout: 60000 })

export const listMetricTerms = () => request({ url: '/metric/terms' })
export const saveMetricTerm = (data, id) => id
  ? request({ url: `/metric/terms/${id}`, method: 'put', data })
  : request({ url: '/metric/terms', method: 'post', data })
export const deleteMetricTerm = (id) => request({ url: `/metric/terms/${id}`, method: 'delete' })

export const listMetricExamples = () => request({ url: '/metric/examples' })
export const saveMetricExample = (data, id) => id
  ? request({ url: `/metric/examples/${id}`, method: 'put', data })
  : request({ url: '/metric/examples', method: 'post', data })
export const deleteMetricExample = (id) => request({ url: `/metric/examples/${id}`, method: 'delete' })

export const listAskPolicies = () => request({ url: '/metric/policies' })
export const listWhitelistTables = (params) => request({ url: '/metric/tables', params })
export const syncWhitelistTables = () => request({ url: '/metric/tables/sync', method: 'post' })
export const saveWhitelistTable = (data, id) => id
  ? request({ url: `/metric/tables/${id}`, method: 'put', data })
  : request({ url: '/metric/tables', method: 'post', data })
export const deleteWhitelistTable = (id) => request({ url: `/metric/tables/${id}`, method: 'delete' })
export const testRetrieveTables = (data) => request({ url: '/metric/tables/retrieve-test', method: 'post', data })
export const listTableRelations = () => request({ url: '/metric/relations' })
export const saveTableRelation = (data, id) => id
  ? request({ url: `/metric/relations/${id}`, method: 'put', data })
  : request({ url: '/metric/relations', method: 'post', data })
export const deleteTableRelation = (id) => request({ url: `/metric/relations/${id}`, method: 'delete' })
export const saveAskPolicy = (data, id) => id
  ? request({ url: `/metric/policies/${id}`, method: 'put', data })
  : request({ url: '/metric/policies', method: 'post', data })
export const deleteAskPolicy = (id) => request({ url: `/metric/policies/${id}`, method: 'delete' })

// Data Agent 智能问数
export const getAskContext = () => request({ url: '/ask/context' })
export const askDataAgent = (data) => request({ url: '/ask', method: 'post', data })
export const listAskHistory = (params) => request({ url: '/ask/history', params })
export const listAskSessions = (params) => request({ url: '/ask/sessions', params })
export const createAskSession = (data) => request({ url: '/ask/sessions', method: 'post', data })
export const getAskSession = (sessionId) => request({ url: `/ask/sessions/${sessionId}` })
export const renameAskSession = (sessionId, data) => request({ url: `/ask/sessions/${sessionId}`, method: 'put', data })
export const deleteAskSession = (sessionId) => request({ url: `/ask/sessions/${sessionId}`, method: 'delete' })

export const listChatSessions = (params) => request({ url: '/chat/sessions', params })
export const createChatSession = (data) => request({ url: '/chat/sessions', method: 'post', data: data || {} })
export const getChatSession = (id) => request({ url: `/chat/sessions/${id}` })
export const renameChatSession = (id, title) => request({ url: `/chat/sessions/${id}`, method: 'put', data: { title } })
export const updateChatSession = (id, data) => request({ url: `/chat/sessions/${id}`, method: 'put', data })
export const deleteChatSession = (id) => request({ url: `/chat/sessions/${id}`, method: 'delete' })
export const clearChatSessions = () => request({ url: '/chat/sessions', method: 'delete' })
export const listChatMessages = (id) => request({ url: `/chat/sessions/${id}/messages` })
export const askChat = (id, data) => request({ url: `/chat/sessions/${id}/ask`, method: 'post', data })
export const genChatTitle = (id, data) => request({ url: `/chat/sessions/${id}/title`, method: 'post', data: data || {} })
export const listChatMemories = (params) => request({ url: '/chat/memories', params })
export const deleteChatMemory = (id) => request({ url: `/chat/memories/${id}`, method: 'delete' })
export const clearChatMemories = () => request({ url: '/chat/memories', method: 'delete' })

export const graphComponents = () => request({ url: '/graph/components' })
export const listGraphs = (params) => request({ url: '/graph/list', params })
export const getGraph = (id) => request({ url: `/graph/${id}` })
export const saveGraph = (data, id) => id
  ? request({ url: `/graph/${id}`, method: 'put', data })
  : request({ url: '/graph', method: 'post', data })
export const cloneGraph = (id, data) => request({ url: `/graph/${id}/clone`, method: 'post', data })
export const runGraph = (id) => request({ url: `/graph/${id}/run`, method: 'post' })
export const getGraphRun = (id) => request({ url: `/graph/run/${id}` })
export const patchGraphSchedule = (id, data) => request({ url: `/graph/${id}/schedule`, method: 'put', data })
export const deleteGraph = (id) => request({ url: `/graph/${id}`, method: 'delete' })
export const deleteGraphs = (ids) => request({ url: '/graph/batch-delete', method: 'post', data: { ids } })
export const listGraphRuns = (params) => request({ url: '/graph/runs', params })

export const powerIngest = () => request({ url: '/power/ingest', method: 'post' })
export const powerCockpit = () => request({ url: '/power/cockpit' })
export const powerAlerts = () => request({ url: '/power/alerts' })
export const powerShock = (kind) => request({ url: '/power/shock', method: 'post', data: { kind } })
export const powerReport = () => request({ url: '/power/report', method: 'post' })
export const powerReportLatest = () => request({ url: '/power/report/latest' })

export const biCatalog = () => request({ url: '/bi/catalog' })
export const biSources = (params) => request({ url: '/bi/sources', params })
export const biSourceDetail = (kind, id) => request({ url: `/bi/source/${kind}/${id}` })
export const listBoards = (params) => request({ url: '/bi/list', params })
export const getBoard = (id) => request({ url: `/bi/${id}` })
export const saveBoard = (data, id) => id
  ? request({ url: `/bi/${id}`, method: 'put', data })
  : request({ url: '/bi', method: 'post', data })
export const deleteBoard = (id) => request({ url: `/bi/${id}`, method: 'delete' })
export const queryBoardLayout = (id, data) => request({ url: `/bi/${id}/query`, method: 'post', data })
export const queryBiWidget = (data) => request({ url: '/bi/query', method: 'post', data })
export const recommendBoard = (data) => request({ url: '/bi/recommend', method: 'post', data })

export const getRealtimeOverview = () => request({ url: '/realtime/overview' })
export const listRealtimeOpsTasks = (sync = false) => request({ url: '/realtime/ops/tasks', params: sync ? { sync: 1 } : {} })
export const listRealtimeTasks = () => request({ url: '/realtime/tasks' })
export const getRealtimeTask = (id) => request({ url: `/realtime/tasks/${id}` })
export const getRealtimeTaskRuntime = (id) => request({ url: `/realtime/tasks/${id}/runtime` })
export const saveRealtimeTask = (data, id) => id
  ? request({ url: `/realtime/tasks/${id}`, method: 'put', data })
  : request({ url: '/realtime/tasks', method: 'post', data })
export const deleteRealtimeTask = (id) => request({ url: `/realtime/tasks/${id}`, method: 'delete' })
export const previewRealtimeSql = (data) => request({ url: '/realtime/tasks/preview-sql', method: 'post', data })
export const convertRealtimeScript = (id) => request({ url: `/realtime/tasks/${id}/convert-script`, method: 'post' })
export const submitRealtimeTask = (id, resume = true, checkpointPath = '') => request({
  url: `/realtime/tasks/${id}/submit`,
  method: 'post',
  data: { resume, ...(checkpointPath ? { checkpoint_path: checkpointPath } : {}) }
})
export const stopRealtimeTask = (id) => request({ url: `/realtime/tasks/${id}/stop`, method: 'post' })
export const refreshRealtimeTask = (id) => request({ url: `/realtime/tasks/${id}/refresh`, method: 'post' })
export const fetchRealtimeSourceSchema = (sid, data) => request({ url: `/realtime/source/${sid}/schema`, method: 'post', data })
export const listKafkaTopics = () => request({ url: '/realtime/topics' })
export const createKafkaTopic = (data) => request({ url: '/realtime/topics', method: 'post', data })
export const updateKafkaTopic = (name, data) => request({ url: `/realtime/topics/${encodeURIComponent(name)}`, method: 'put', data })
export const deleteKafkaTopic = (name) => request({ url: `/realtime/topics/${encodeURIComponent(name)}`, method: 'delete' })

// Doris 实时入库（Routine Load / DWD 实时表 / SQL 控制台）
export const getDorisOverview = () => request({ url: '/doris/overview' })
export const listDorisTables = () => request({ url: '/doris/tables' })
export const previewDorisTable = (table, limit = 20) => request({ url: `/doris/tables/${encodeURIComponent(table)}/preview`, params: { limit } })
export const listDorisRoutineLoads = () => request({ url: '/doris/routine-loads' })
export const createDorisRoutineLoad = (data) => request({ url: '/doris/routine-loads', method: 'post', data })
export const controlDorisRoutineLoad = (jobName, action) => request({ url: `/doris/routine-loads/${encodeURIComponent(jobName)}/${action}`, method: 'post' })
export const updateDorisRoutineLoadCategory = (jobName, category) => request({ url: `/doris/routine-loads/${encodeURIComponent(jobName)}/category`, method: 'put', data: { category } })
export const executeDorisSql = (sql) => request({ url: '/doris/sql/execute', method: 'post', data: { sql } })

// 离线数据同步（DataX -> Hadoop HDFS / Doris）
export const getOfflineSyncStatus = () => request({ url: '/offline/sync/status' })
export const listOfflineSourceTables = (params) => request({ url: '/offline/sync/source/tables', params })
export const getOfflineSourceColumns = (params) => request({ url: '/offline/sync/source/columns', params })
export const getOfflineTargetColumns = (params) => request({ url: '/offline/sync/target/columns', params })
export const getOfflineTypeOptions = (params) => request({ url: '/offline/sync/type-options', params })
export const previewOfflineDataxJson = (data) => request({ url: '/offline/sync/preview-json', method: 'post', data })
export const listOfflineSyncTasks = () => request({ url: '/offline/sync/tasks' })
export const saveOfflineSyncTask = (data, id) => id
  ? request({ url: `/offline/sync/tasks/${id}`, method: 'put', data })
  : request({ url: '/offline/sync/tasks', method: 'post', data })
export const deleteOfflineSyncTask = (id) => request({ url: `/offline/sync/tasks/${id}`, method: 'delete' })
export const runOfflineSyncTask = (id) => request({ url: `/offline/sync/tasks/${id}/run`, method: 'post', timeout: 240000 })
export const listOfflineSyncRuns = (params) => request({ url: '/offline/sync/runs', params })
export const listHdfsDir = (path = '/warehouse') => request({ url: '/offline/sync/hdfs/ls', params: { path } })
export const previewHdfsFile = (path) => request({ url: '/offline/sync/hdfs/preview', params: { path } })

// 数据开发（开发大类 -> 二级目录树 -> 画布拖拽 + SQL 脚本，多引擎支持）
export const listDevWorkspaces = () => request({ url: '/dev/workspaces' })
export const saveDevWorkspace = (data, id) => id
  ? request({ url: `/dev/workspaces/${id}`, method: 'put', data })
  : request({ url: '/dev/workspaces', method: 'post', data })
export const deleteDevWorkspace = (id) => request({ url: `/dev/workspaces/${id}`, method: 'delete' })
export const listDevFolders = (workspace_id) => request({ url: '/dev/folders', params: { workspace_id } })
export const saveDevFolder = (data, id) => id
  ? request({ url: `/dev/folders/${id}`, method: 'put', data })
  : request({ url: '/dev/folders', method: 'post', data })
export const deleteDevFolder = (id) => request({ url: `/dev/folders/${id}`, method: 'delete' })
export const listDevDatabases = (params) => request({ url: '/dev/databases', params })
export const checkDevSql = (data) => request({ url: '/dev/sql/check', method: 'post', data, timeout: 120000 })
export const listDevTables = (params) => request({ url: '/dev/tables', params })
export const getDevTableColumns = (table, params) => request({ url: `/dev/tables/${encodeURIComponent(table)}/columns`, params })
export const compileDevCanvas = (data) => request({ url: '/dev/compile', method: 'post', data })
export const listDevTasks = (params) => request({ url: '/dev/tasks', params })
export const saveDevTask = (data, id) => id
  ? request({ url: `/dev/tasks/${id}`, method: 'put', data })
  : request({ url: '/dev/tasks', method: 'post', data })
export const moveDevTask = (id, folder_id) => request({ url: `/dev/tasks/${id}/move`, method: 'put', data: { folder_id } })
export const deleteDevTask = (id) => request({ url: `/dev/tasks/${id}`, method: 'delete' })
export const runDevTask = (id, data = {}) => request({ url: `/dev/tasks/${id}/run`, method: 'post', data, timeout: 180000 })
export const listDevRuns = (params) => request({ url: '/dev/runs', params })

// 数据开发运维中心（对齐 Taier 运维中心）
export const getDevOpsOverview = () => request({ url: '/dev/ops/overview' })
export const listDevOpsInstances = (params) => request({ url: '/dev/ops/instances', params })
export const listDevOpsTasks = (params) => request({ url: '/dev/ops/tasks', params })
export const rerunDevOpsTask = (data) => request({ url: '/dev/ops/rerun', method: 'post', data, timeout: 300000 })

// 数据开发离线 DAG 编排（独立于模型训练 DAG，支持同步节点 + 开发节点 + DolphinScheduler）
export const getDataDagStatus = () => request({ url: '/dev/dags/status' })
export const getDataDagCatalog = () => request({ url: '/dev/dags/catalog' })
export const listDataDags = () => request({ url: '/dev/dags' })
export const layoutDataDag = (data) => request({ url: '/dev/dags/layout', method: 'post', data })
export const saveDataDag = (data, id) => id
  ? request({ url: `/dev/dags/${id}`, method: 'put', data })
  : request({ url: '/dev/dags', method: 'post', data })
export const deleteDataDag = (id) => request({ url: `/dev/dags/${id}`, method: 'delete' })
export const runDataDag = (id) => request({ url: `/dev/dags/${id}/run`, method: 'post', timeout: 300000 })
export const pushDataDagToDs = (id) => request({ url: `/dev/dags/${id}/push-ds`, method: 'post', timeout: 60000 })
export const getDataDagDsState = (id) => request({ url: `/dev/dags/${id}/ds-state`, method: 'get', timeout: 20000 })
export const offlineDataDagFromDs = (id, data = {}) => request({ url: `/dev/dags/${id}/ds-offline`, method: 'post', data, timeout: 60000 })
export const listDataDagRuns = (params) => request({ url: '/dev/dags/runs', params })

// 系统管理：业务域管理（全站统一下拉主数据）
export const listDomains = (params) => request({ url: '/domains', params })
export const saveDomain = (data, id) => id
  ? request({ url: `/domains/${id}`, method: 'put', data })
  : request({ url: '/domains', method: 'post', data })
export const toggleDomainStatus = (id, status) => request({ url: `/domains/${id}/status`, method: 'put', data: { status } })
export const deleteDomain = (id) => request({ url: `/domains/${id}`, method: 'delete' })

// 数据探查（Data Profiling）
export const listProfileDatabases = (params) => request({ url: '/profile/databases', params })
export const listProfileTables = (params) => request({ url: '/profile/tables', params })
export const runDataProfile = (data) => request({ url: '/profile/run', method: 'post', data, timeout: 300000 })
export const listProfileReports = () => request({ url: '/profile/reports' })
export const getProfileReport = (id) => request({ url: `/profile/reports/${id}` })
export const deleteProfileReport = (id) => request({ url: `/profile/reports/${id}`, method: 'delete' })
export const aiAnalyzeProfileReport = (id, data = {}) =>
  request({ url: `/profile/reports/${id}/ai-analyze`, method: 'post', data, timeout: 300000 })

// 数仓工厂 DataAgent（LangGraph 确定性离线流水线）
export const listDwAgentJobs = (params) => request({ url: '/dw-agent/jobs', params })
export const getDwAgentJob = (id) => request({ url: `/dw-agent/jobs/${id}` })
export const createDwAgentJob = (data) => request({ url: '/dw-agent/jobs', method: 'post', data })
export const runDwAgentJob = (id, data = {}) => request({ url: `/dw-agent/jobs/${id}/run`, method: 'post', data, timeout: 300000 })
export const approveDwAgentJob = (id) => request({ url: `/dw-agent/jobs/${id}/approve`, method: 'post', timeout: 300000 })
export const listDwAgentAudits = (params) => request({ url: '/dw-agent/audits', params })
export const previewDwAgentBlueprint = (data) => request({ url: '/dw-agent/preview', method: 'post', data, timeout: 120000 })
export const getDwAgentEngine = () => request({ url: '/dw-agent/engine' })
