import { createRouter, createWebHistory } from 'vue-router'
import Cookies from 'js-cookie'

const routes = [
  { path: '/login', name: 'Login', component: () => import('@/views/Login.vue'), meta: { title: '登录' } },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/guide',
    children: [
      // 一级分类：总览
      { path: 'guide', name: 'Guide', component: () => import('@/views/Guide.vue'), meta: { title: '上手指南', icon: 'Reading', group: '总览' } },
      { path: 'dashboard', name: 'Dashboard', component: () => import('@/views/Dashboard.vue'), meta: { title: '工作台', icon: 'DataBoard', group: '总览' } },
      { path: 'power', name: 'PowerCockpit', component: () => import('@/views/PowerCockpit.vue'), meta: { title: '电力决策舱', icon: 'Lightning', hidden: true, group: '总览' } },
      { path: 'bi', name: 'BiBoard', component: () => import('@/views/BiBoard.vue'), meta: { title: 'BI 看板', icon: 'DataAnalysis', group: '总览' } },
      { path: 'bi/new', name: 'BiNew', component: () => import('@/views/BiStudio.vue'), meta: { title: '新建看板', icon: 'DataAnalysis', hidden: true, flush: true, group: '总览' } },
      { path: 'bi/:id/view', name: 'BiView', component: () => import('@/views/BiView.vue'), meta: { title: '预览看板', icon: 'DataAnalysis', hidden: true, flush: true, group: '总览' } },
      { path: 'bi/:id', name: 'BiEdit', component: () => import('@/views/BiStudio.vue'), meta: { title: '编辑看板', icon: 'DataAnalysis', hidden: true, flush: true, group: '总览' } },

      // 一级分类：数据接入（数据源 + 数据集配置 + 离线同步 DataX + 实时同步 Flink）
      { path: 'datasource', name: 'DataSource', component: () => import('@/views/DataSource.vue'), meta: { title: '数据源管理', icon: 'Connection', group: '数据接入' } },
      { path: 'dataset', name: 'Dataset', component: () => import('@/views/Dataset.vue'), meta: { title: '数据集配置', icon: 'FolderOpened', group: '数据接入' } },
      { path: 'dataset/workspace/:projectId', name: 'ProjectWorkspace', component: () => import('@/views/ProjectWorkspace.vue'), meta: { title: '任务工作区', icon: 'FolderOpened', hidden: true, group: '数据接入' } },
      { path: 'dataset/workspace/:projectId/bundle/new', name: 'BundleConfigNew', component: () => import('@/views/BundleConfig.vue'), meta: { title: '新建逻辑数据集', icon: 'FolderOpened', hidden: true, group: '数据接入' } },
      { path: 'dataset/workspace/:projectId/bundle/:bundleId', name: 'BundleConfig', component: () => import('@/views/BundleConfig.vue'), meta: { title: '配置关联字段', icon: 'FolderOpened', hidden: true, group: '数据接入' } },
      { path: 'dataset/workspace/:projectId/table/new', name: 'DatasetTaskNew', component: () => import('@/views/DatasetTask.vue'), meta: { title: '新建数据表', icon: 'FolderOpened', hidden: true, group: '数据接入' } },
      { path: 'dataset/workspace/:projectId/table/:id', name: 'DatasetTask', component: () => import('@/views/DatasetTask.vue'), meta: { title: '数据表配置', icon: 'FolderOpened', hidden: true, group: '数据接入' } },
      { path: 'dataset/new', redirect: '/dataset' },
      { path: 'dataset/:id(\\d+)', redirect: () => '/dataset' },
      { path: 'offline/sync', name: 'OfflineSync', component: () => import('@/views/OfflineSync.vue'), meta: { title: '离线数据同步', icon: 'Download', group: '数据接入' } },
      { path: 'realtime/tasks', name: 'RealtimeTasks', component: () => import('@/views/RealtimeTasks.vue'), meta: { title: '实时同步(Flink)', icon: 'Switch', group: '数据接入' } },
      { path: 'realtime/tasks/new', name: 'RealtimeTaskNew', component: () => import('@/views/RealtimeTaskEditor.vue'), meta: { title: '新建实时同步', icon: 'Switch', hidden: true, group: '数据接入' } },
      { path: 'realtime/tasks/:id', name: 'RealtimeTaskEdit', component: () => import('@/views/RealtimeTaskEditor.vue'), meta: { title: '实时同步配置', icon: 'Switch', hidden: true, group: '数据接入' } },
      { path: 'realtime/topics', name: 'KafkaTopics', component: () => import('@/views/KafkaTopics.vue'), meta: { title: 'Kafka 主题', icon: 'MessageBox', group: '数据接入' } },
      { path: 'realtime/doris', name: 'DorisSync', component: () => import('@/views/DorisSync.vue'), meta: { title: 'Doris 实时入库', icon: 'Coin', group: '数据接入' } },
      { path: 'realtime/ops', name: 'RealtimeOps', component: () => import('@/views/RealtimeOps.vue'), meta: { title: '实时运维中心', icon: 'Monitor', group: '数据接入' } },

      // 一级分类：数据探查（源表画像、字段统计、关联发现与质量报告）
      { path: 'profile', name: 'DataProfile', component: () => import('@/views/DataProfile.vue'), meta: { title: '数据探查报告', icon: 'Search', group: '数据探查' } },

      // 一级分类：数据开发（开发大类与目录树 + 画布/SQL + DAG 编排 + 运维中心）
      { path: 'dev/tasks', name: 'DataDev', component: () => import('@/views/DataDev.vue'), meta: { title: '数据开发任务', icon: 'EditPen', group: '数据开发' } },
      { path: 'dev/dag', name: 'DataDag', component: () => import('@/views/DataDag.vue'), meta: { title: '数据开发 DAG', icon: 'Share', group: '数据开发' } },
      { path: 'dev/ops', name: 'DevOps', component: () => import('@/views/DevOps.vue'), meta: { title: '开发运维中心', icon: 'Monitor', group: '数据开发' } },

      // 一级分类：数据资产
      { path: 'metrics', name: 'MetricCatalog', component: () => import('@/views/MetricCatalog.vue'), meta: { title: '指标口径', icon: 'Aim', group: '数据资产' } },

      // 一级分类：模型实验（清洗规则 + 模型训练/预测 + 模型训练 DAG）
      { path: 'clean', name: 'Clean', component: () => import('@/views/CleanRule.vue'), meta: { title: '清洗规则', icon: 'SetUp', group: '模型实验' } },
      { path: 'clean/rule/new', name: 'CleanRuleNew', component: () => import('@/views/CleanRuleEditor.vue'), meta: { title: '新建清洗规则', icon: 'SetUp', hidden: true, group: '模型实验' } },
      { path: 'clean/rule/:id', name: 'CleanRuleEdit', component: () => import('@/views/CleanRuleEditor.vue'), meta: { title: '编辑清洗规则', icon: 'SetUp', hidden: true, group: '模型实验' } },
      { path: 'train', name: 'Train', component: () => import('@/views/Train.vue'), meta: { title: '模型训练', icon: 'Cpu', group: '模型实验' } },
      { path: 'train/new', name: 'TrainNew', component: () => import('@/views/TrainEditor.vue'), meta: { title: '新建训练任务', icon: 'Cpu', hidden: true, group: '模型实验' } },
      { path: 'train/:id', name: 'TrainEdit', component: () => import('@/views/TrainEditor.vue'), meta: { title: '训练任务', icon: 'Cpu', hidden: true, group: '模型实验' } },
      { path: 'experiment', redirect: '/train' },
      { path: 'predict', name: 'Predict', component: () => import('@/views/Predict.vue'), meta: { title: '数据预测', icon: 'Promotion', group: '模型实验' } },
      { path: 'predict/records', name: 'PredictRecords', component: () => import('@/views/PredictRecords.vue'), meta: { title: '模型预测记录', icon: 'Tickets', group: '模型实验' } },
      { path: 'dag', name: 'Dag', component: () => import('@/views/Dag.vue'), meta: { title: '模型训练 DAG', icon: 'Share', group: '模型实验' } },
      { path: 'dag/new', name: 'DagNew', component: () => import('@/views/DagStudio.vue'), meta: { title: '新建训练编排', icon: 'Share', hidden: true, group: '模型实验' } },
      { path: 'dag/:id', name: 'DagEdit', component: () => import('@/views/DagStudio.vue'), meta: { title: '编辑训练编排', icon: 'Share', hidden: true, group: '模型实验' } },

      // 一级分类：数仓工厂（LangGraph 确定性离线数仓 DataAgent）
      { path: 'dw-factory', name: 'DwFactory', component: () => import('@/views/DwFactory.vue'), meta: { title: 'Data Agent', icon: 'Cpu', group: '数仓工厂' } },
      { path: 'dw-factory/audit', name: 'DwAgentAudit', component: () => import('@/views/DwAgentAudit.vue'), meta: { title: 'Agent审计', icon: 'Tickets', group: '数仓工厂' } },
      { path: 'dw-factory/audit/:jobId', name: 'DwAgentAuditDetail', component: () => import('@/views/DwAgentAuditDetail.vue'), meta: { title: '审计详情', icon: 'Tickets', hidden: true, group: '数仓工厂' } },
      { path: 'dw-factory/:id', name: 'DwFactoryDetail', component: () => import('@/views/DwFactoryDetail.vue'), meta: { title: '作业详情', icon: 'Cpu', hidden: true, group: '数仓工厂' } },

      // 一级分类：智能体
      { path: 'ask', name: 'AskAgent', component: () => import('@/views/AskAgent.vue'), meta: { title: '智能问数', icon: 'TrendCharts', group: '智能体' } },
      { path: 'insight', name: 'Insight', component: () => import('@/views/Insight.vue'), meta: { title: '洞察报告', icon: 'Notebook', group: '智能体' } },
      { path: 'insight/:id', name: 'InsightDetail', component: () => import('@/views/InsightDetail.vue'), meta: { title: '报告详情', icon: 'Notebook', hidden: true, group: '智能体' } },
      { path: 'knowledge', name: 'Knowledge', component: () => import('@/views/Knowledge.vue'), meta: { title: '制度与知识库', icon: 'Collection', group: '智能体' } },
      { path: 'qa', name: 'QA', component: () => import('@/views/QA.vue'), meta: { title: '制度文档问答', icon: 'ChatDotRound', group: '智能体' } },

      // 一级分类：系统管理
      { path: 'llm', name: 'LLM', component: () => import('@/views/LLMConfig.vue'), meta: { title: 'LLM 配置', icon: 'Cpu', group: '系统管理' } },
      { path: 'prompts', name: 'PromptTemplates', component: () => import('@/views/PromptTemplates.vue'), meta: { title: '提示词模板', icon: 'Document', group: '系统管理' } },
      { path: 'domains', name: 'BusinessDomain', component: () => import('@/views/BusinessDomain.vue'), meta: { title: '业务域管理', icon: 'CollectionTag', roles: ['admin'], group: '系统管理' } },
      { path: 'user', name: 'User', component: () => import('@/views/User.vue'), meta: { title: '用户管理', icon: 'User', roles: ['admin'], group: '系统管理' } },
    ]
  }
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach((to, from, next) => {
  const token = Cookies.get('token')
  if (to.path === '/login') {
    next(token ? '/' : undefined)
  } else if (!token) {
    next('/login')
  } else {
    next()
  }
})

export default router
