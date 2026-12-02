<template>
  <div>
    <el-button type="primary" style="margin-bottom: 12px" @click="openLLM()">新建配置</el-button>
    <el-table :data="llms">
      <el-table-column prop="name" label="名称" />
      <el-table-column prop="model_name" label="模型" />
      <el-table-column prop="base_url" label="Base URL" show-overflow-tooltip />
      <el-table-column label="本地" width="80">
        <template #default="{ row }">{{ row.is_local_llm ? '是' : '否' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="200">
        <template #default="{ row }">
          <el-button link type="primary" @click="openLLM(row)">编辑</el-button>
          <el-button link type="success" @click="test(row)">测试</el-button>
          <el-button link type="danger" @click="delLLM(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <ListPager
      v-model:page="llmPage"
      v-model:pageSize="llmPageSize"
      :total="llmTotal"
      @change="onLlmPager"
    />
    <el-drawer v-model="tester.visible" :title="'测试 · ' + tester.name" size="40%">
      <el-input v-model="tester.input" type="textarea" :rows="3" />
      <el-button type="primary" style="margin: 10px 0" :loading="tester.loading" @click="doTest">发送</el-button>
      <pre class="out">{{ tester.out }}</pre>
    </el-drawer>

    <el-dialog v-model="lDialog.visible" title="LLM 配置" width="640px">
      <el-form label-width="110px" :model="lDialog.form">
        <el-form-item label="名称"><el-input v-model="lDialog.form.name" /></el-form-item>
        <el-form-item label="模型名"><el-input v-model="lDialog.form.model" /></el-form-item>
        <el-form-item label="API Key">
          <el-input
            v-model="lDialog.form.api_key"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="apiKeyPlaceholder"
          />
          <div class="hint">
            密钥加密存储；编辑时不回显明文。已配置则留空表示不修改，仅在更换时重新输入。
          </div>
        </el-form-item>
        <el-form-item label="Base URL"><el-input v-model="lDialog.form.base_url" /></el-form-item>
        <el-form-item label="温度"><el-input-number v-model="lDialog.form.temperature" :step="0.1" :min="0" :max="2" /></el-form-item>
        <el-form-item label="最大 Token"><el-input-number v-model="lDialog.form.max_tokens" :step="100" /></el-form-item>
        <el-form-item label="本地 LLM"><el-switch v-model="lDialog.form.is_local_llm" :active-value="1" :inactive-value="0" /></el-form-item>
        <el-form-item label="默认"><el-switch v-model="lDialog.form.is_default" :active-value="1" :inactive-value="0" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="lDialog.visible=false">取消</el-button>
        <el-button type="primary" @click="saveL">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import Cookies from 'js-cookie'
import { ElMessage } from 'element-plus'
import { listLLM, saveLLM, deleteLLM } from '@/api'
import ListPager from '@/components/ListPager.vue'
import { unwrapPage } from '@/utils/paging'

const llms = ref([])
const llmPage = ref(1)
const llmPageSize = ref(10)
const llmTotal = ref(0)
const lDialog = reactive({ visible: false, form: {} })
const tester = reactive({ visible: false, name: '', id: null, input: '用一句话介绍你自己', out: '', loading: false })

const loadLlms = async () => {
  const packed = unwrapPage(await listLLM({ page: llmPage.value, page_size: llmPageSize.value }))
  llms.value = packed.items
  llmTotal.value = packed.total
}

const onLlmPager = ({ page: p, pageSize: s }) => {
  llmPage.value = p
  llmPageSize.value = s
  loadLlms()
}

const apiKeyPlaceholder = computed(() => {
  const f = lDialog.form || {}
  if (f.id && (f.has_api_key || f.api_key_masked)) {
    return `已配置（${f.api_key_masked || '••••••••'}），留空不修改`
  }
  return '请输入 API Key（不会在界面明文回显）'
})

const openLLM = (row) => {
  if (row) {
    const { api_key, ...rest } = row
    lDialog.form = {
      ...rest,
      model: row.model_name || row.model,
      api_key: '',
      has_api_key: !!row.has_api_key,
      api_key_masked: row.api_key_masked || '',
    }
  } else {
    lDialog.form = {
      temperature: 0.5,
      max_tokens: 2000,
      is_local_llm: 0,
      is_default: 0,
      api_key: '',
      has_api_key: false,
      api_key_masked: '',
    }
  }
  lDialog.visible = true
}

const saveL = async () => {
  const { system_prompt, api_key_masked, has_api_key, ...form } = lDialog.form
  const payload = { ...form }
  if (!(payload.api_key || '').trim()) {
    delete payload.api_key
  }
  if (!payload.id && !payload.is_local_llm && !(payload.api_key || '').trim()) {
    return ElMessage.warning('请填写 API Key')
  }
  try {
    await saveLLM(payload, payload.id)
    lDialog.visible = false
    loadLlms()
    ElMessage.success('已保存（密钥已加密存储）')
  } catch (e) {
    ElMessage.error(e?.message || '保存失败')
  }
}

const delLLM = async (row) => {
  await deleteLLM(row.id)
  loadLlms()
}

const test = (row) => {
  tester.id = row.id
  tester.name = row.name
  tester.out = ''
  tester.visible = true
}

const doTest = async () => {
  tester.loading = true
  tester.out = ''
  try {
    const token = Cookies.get('token')
    const resp = await fetch(`/api/llm/${tester.id}/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: token ? `Bearer ${token}` : '' },
      body: JSON.stringify({ message: tester.input })
    })
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      const chunk = decoder.decode(value)
      for (const line of chunk.split('\n')) {
        if (!line.startsWith('data:')) continue
        const body = line.slice(5).trim()
        if (!body) continue
        try {
          const data = JSON.parse(body)
          if (data.content) tester.out += data.content
          if (data.error) tester.out += '\n' + data.error
        } catch {}
      }
    }
  } finally {
    tester.loading = false
  }
}

onMounted(loadLlms)
</script>

<style scoped>
.out {
  white-space: pre-wrap;
  background: var(--panel-soft);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px;
  min-height: 160px;
  color: var(--text);
}
.hint {
  margin-top: 4px;
  font-size: 12px;
  color: #94a3b8;
  line-height: 1.4;
}
</style>
