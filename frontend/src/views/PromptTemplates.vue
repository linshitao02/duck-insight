<template>
  <div>
    <div class="prompt-toolbar">
      <el-button type="primary" @click="openPrompt()">新建模板</el-button>
      <el-radio-group v-model="promptFilter" size="small" @change="onPromptFilter">
        <el-radio-button label="">全部</el-radio-button>
        <el-radio-button label="question">用户短问题</el-radio-button>
        <el-radio-button label="system">系统提示词</el-radio-button>
      </el-radio-group>
    </div>
    <el-table :data="prompts">
      <el-table-column prop="name" label="名称" />
      <el-table-column label="分类" width="120">
        <template #default="{ row }">{{ kindText(row.prompt_kind) }}</template>
      </el-table-column>
      <el-table-column prop="scene" label="场景" width="140" />
      <el-table-column prop="content" label="内容" show-overflow-tooltip />
      <el-table-column label="默认" width="80">
        <template #default="{ row }"><el-tag v-if="row.is_default" type="success" size="small">默认</el-tag></template>
      </el-table-column>
      <el-table-column label="操作" width="160">
        <template #default="{ row }">
          <el-button link type="primary" @click="openPrompt(row)">编辑</el-button>
          <el-button link type="danger" @click="delPrompt(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <ListPager
      v-model:page="promptPage"
      v-model:pageSize="promptPageSize"
      :total="promptTotal"
      @change="onPromptPager"
    />

    <el-dialog v-model="pDialog.visible" title="提示词" width="640px">
      <el-form label-width="100px" :model="pDialog.form">
        <el-form-item label="名称"><el-input v-model="pDialog.form.name" /></el-form-item>
        <el-form-item label="分类">
          <el-select v-model="pDialog.form.prompt_kind" style="width: 100%">
            <el-option label="用户短问题" value="question" />
            <el-option label="系统提示词" value="system" />
          </el-select>
        </el-form-item>
        <el-form-item label="场景">
          <el-select v-model="pDialog.form.scene" style="width: 100%">
            <el-option label="洞察 insight" value="insight" />
            <el-option label="预测 predict" value="predict" />
            <el-option label="问答 qa" value="qa" />
            <el-option label="电价预测 price_forecast" value="price_forecast" />
            <el-option label="风险预警 predict_risk" value="predict_risk" />
            <el-option label="电力决策 power_decision" value="power_decision" />
          </el-select>
        </el-form-item>
        <el-form-item label="内容">
          <el-input v-model="pDialog.form.content" type="textarea" :rows="10" placeholder="可用 {metrics} {importance} {predictions} {context} {question}" />
        </el-form-item>
        <el-form-item label="仅问答"><el-switch v-model="pDialog.form.qa_only" :active-value="1" :inactive-value="0" /></el-form-item>
        <el-form-item label="默认"><el-switch v-model="pDialog.form.is_default" :active-value="1" :inactive-value="0" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="pDialog.visible=false">取消</el-button>
        <el-button type="primary" @click="saveP">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { listPrompts, savePrompt, deletePrompt } from '@/api'
import ListPager from '@/components/ListPager.vue'
import { unwrapPage } from '@/utils/paging'

const prompts = ref([])
const promptFilter = ref('')
const promptPage = ref(1)
const promptPageSize = ref(10)
const promptTotal = ref(0)
const pDialog = reactive({ visible: false, form: {} })

const loadPrompts = async () => {
  const packed = unwrapPage(await listPrompts({
    prompt_kind: promptFilter.value || undefined,
    page: promptPage.value,
    page_size: promptPageSize.value
  }))
  prompts.value = packed.items
  promptTotal.value = packed.total
}

const onPromptFilter = () => {
  promptPage.value = 1
  loadPrompts()
}

const onPromptPager = ({ page: p, pageSize: s }) => {
  promptPage.value = p
  promptPageSize.value = s
  loadPrompts()
}

function kindText(k) {
  return k === 'question' ? '用户短问题' : '系统提示词'
}

const openPrompt = (row) => {
  pDialog.form = row
    ? { ...row }
    : { scene: 'predict_risk', prompt_kind: 'question', qa_only: 0, is_default: 0, content: '' }
  pDialog.visible = true
}

const saveP = async () => {
  await savePrompt(pDialog.form, pDialog.form.id)
  pDialog.visible = false
  loadPrompts()
}

const delPrompt = async (row) => {
  await deletePrompt(row.id)
  loadPrompts()
}

onMounted(loadPrompts)
</script>

<style scoped>
.prompt-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
</style>
