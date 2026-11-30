<template>
  <div class="qa">
    <div class="page-head">
      <div>
        <h2>制度文档问答</h2>
        <p>
          基于角色密级（公开 / 内部 / 机密）自动过滤知识库文档，所有制度回答强制附带可追溯的原文出处（文档名、章节标题与行号），越权机密问题自动拦截。
        </p>
      </div>
      <div class="head-tags">
        <el-tag size="small" type="success" effect="plain">原文引用可追溯</el-tag>
        <el-tag size="small" type="warning" effect="plain">按角色密级权限过滤</el-tag>
        <el-tag size="small" type="info" effect="plain">流式输出 · 记忆管理</el-tag>
      </div>
    </div>
    <el-card shadow="never" class="qa-card">
      <ChatWorkspace mode="page" />
    </el-card>
  </div>
</template>

<script setup>
import ChatWorkspace from '@/components/ChatWorkspace.vue'
</script>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.page-head h2 { margin-bottom: 6px; }
.page-head p { font-size: 13px; line-height: 1.7; color: var(--muted); max-width: 720px; }
.head-tags { display: flex; gap: 6px; flex-wrap: wrap; }

.qa-card {
  height: calc(100vh - 226px);
  min-height: 460px;
}

.qa-card :deep(.el-card__body) {
  padding: 0;
  height: 100%;
}
</style>
