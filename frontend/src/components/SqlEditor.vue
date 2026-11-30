<template>
  <div ref="hostRef" class="sql-cm-host" :style="{ height: height }"></div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorState, Compartment } from '@codemirror/state'
import {
  EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter,
  drawSelection, dropCursor, placeholder as cmPlaceholder,
} from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands'
import {
  syntaxHighlighting, HighlightStyle, bracketMatching, indentOnInput,
  foldGutter, foldKeymap, syntaxTree,
} from '@codemirror/language'
import { sql, MySQL } from '@codemirror/lang-sql'
import { autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete'
import { lintGutter, linter, forceLinting } from '@codemirror/lint'
import { tags as t } from '@lezer/highlight'

/**
 * SQL 编辑器（CodeMirror 6）
 * - 语法高亮：关键字 / 字符串 / 数字 / 注释 / 函数分色（浅色主题）
 * - 实时语法检查：基于 SQL 语法树标出无法解析的片段（红色波浪线）
 * - 服务端检查结果：由父组件通过 serverDiagnostics 传入（EXPLAIN 预检得到的行号错误/警告）
 * - 表名补全：由 tables 提供候选
 */
const props = defineProps({
  modelValue: { type: String, default: '' },
  dialect: { type: String, default: 'hive' },
  tables: { type: Array, default: () => [] },
  serverDiagnostics: { type: Array, default: () => [] },
  placeholder: { type: String, default: '' },
  height: { type: String, default: '420px' },
})
const emit = defineEmits(['update:modelValue'])

const hostRef = ref(null)
let view = null
// 服务端诊断（用户再次编辑后自动清空，避免位置错位）
let serverDiags = []

const dialectCompartment = new Compartment()

// Hive / Doris / MySQL 都使用反引号标识符，统一用 MySQL 方言，避免 `表名` 被误判为语法错误
const sqlFor = (tables) => sql({
  dialect: MySQL,
  upperCaseKeywords: true,
  schema: Object.fromEntries((tables || []).map(tb => [tb, []])),
})

const lightTheme = EditorView.theme({
  '&': { height: '100%', fontSize: '13px', backgroundColor: '#ffffff', color: '#1f2328' },
  '.cm-scroller': {
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace',
    lineHeight: '1.7',
  },
  '.cm-content': { padding: '6px 0', caretColor: '#1f2328' },
  '.cm-gutters': { backgroundColor: '#f6f8fa', color: '#8c959f', border: 'none', borderRight: '1px solid #e5e7eb' },
  // 当前行必须半透明：不透明背景会盖住选区层，导致拖拽/Ctrl+A 选中的文字看不见
  '.cm-activeLine': { backgroundColor: 'rgba(9, 105, 218, 0.05)' },
  '.cm-activeLineGutter': { backgroundColor: '#eaeef2', color: '#1f2328' },
  '&.cm-focused': { outline: 'none' },
  '.cm-selectionBackground, ::selection': { backgroundColor: '#cfe3ff !important' },
  '.cm-foldGutter span': { color: '#8c959f' },
  '.cm-tooltip.cm-tooltip-autocomplete': { border: '1px solid #d0d7de', borderRadius: '6px' },
  '.cm-lintRange-error': { backgroundImage: 'url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' width=\'6\' height=\'3\'%3E%3Cpath d=\'m0 3 l2 -2 l1 0 l2 2 l1 0\' stroke=\'%23d1242f\' fill=\'none\' stroke-width=\'1.1\'/%3E%3C/svg%3E")' },
  '.cm-lintRange-warning': { backgroundImage: 'url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' width=\'6\' height=\'3\'%3E%3Cpath d=\'m0 3 l2 -2 l1 0 l2 2 l1 0\' stroke=\'%239a6700\' fill=\'none\' stroke-width=\'1.1\'/%3E%3C/svg%3E")' },
  '.cm-diagnostic': { padding: '4px 8px', fontSize: '12px' },
}, { dark: false })

const sqlHighlight = HighlightStyle.define([
  { tag: [t.keyword, t.operatorKeyword, t.modifier], color: '#0033b3', fontWeight: '600' },
  { tag: [t.string, t.special(t.string)], color: '#067d17' },
  { tag: [t.number, t.bool, t.null], color: '#1750eb' },
  { tag: t.comment, color: '#8c8c8c', fontStyle: 'italic' },
  { tag: [t.typeName, t.className], color: '#00627a' },
  { tag: t.function(t.variableName), color: '#7a3e9d' },
  { tag: t.special(t.name), color: '#871094' },
  { tag: [t.operator, t.punctuation], color: '#1f2328' },
  { tag: [t.name, t.variableName, t.propertyName], color: '#1f2328' },
])

// 本地语法检查：语法树中无法解析的片段
const localDiagnostics = (v) => {
  const out = []
  const doc = v.state.doc
  syntaxTree(v.state).iterate({
    enter(node) {
      if (!node.type.isError) return
      let from = node.from
      let to = Math.max(node.to, from + 1)
      if (from >= doc.length) from = Math.max(0, doc.length - 1)
      to = Math.min(to, doc.length)
      const snippet = doc.sliceString(from, Math.min(from + 16, doc.length)).replace(/\s+/g, ' ')
      out.push({
        from,
        to,
        severity: 'error',
        source: 'SQL 语法',
        message: snippet ? `语法无法解析：附近 “${snippet}”` : '语法无法解析',
      })
    },
  })
  return out
}

// 服务端诊断（行号 + 列号）转为编辑器范围
const serverDiagnosticsToCM = (v) => {
  const doc = v.state.doc
  return serverDiags.map(d => {
    const lineNo = Math.min(Math.max(1, Number(d.line) || 1), doc.lines)
    const line = doc.line(lineNo)
    const col = Math.max(1, Number(d.col) || 1)
    const from = Math.min(line.from + col - 1, line.to)
    const rest = line.text.slice(Math.max(0, col - 1))
    const m = rest.match(/^[\w.`'"]+/)
    const to = Math.min(doc.length, Math.max(from + 1, from + (m ? m[0].length : 1)))
    return {
      from: Math.min(from, doc.length),
      to,
      severity: d.severity === 'warning' ? 'warning' : 'error',
      source: d.severity === 'warning' ? '依赖检查' : 'EXPLAIN 预检',
      message: d.message,
    }
  })
}

const sqlLinter = linter((v) => [...localDiagnostics(v), ...serverDiagnosticsToCM(v)], { delay: 500 })

const buildState = (doc) => EditorState.create({
  doc,
  extensions: [
    lineNumbers(),
    highlightActiveLineGutter(),
    highlightActiveLine(),
    history(),
    foldGutter(),
    drawSelection(),
    dropCursor(),
    indentOnInput(),
    bracketMatching(),
    closeBrackets(),
    autocompletion(),
    syntaxHighlighting(sqlHighlight),
    dialectCompartment.of(sqlFor(props.tables)),
    lintGutter(),
    sqlLinter,
    cmPlaceholder(props.placeholder || '编写 SQL 语句...'),
    keymap.of([
      ...closeBracketsKeymap,
      ...defaultKeymap,
      ...historyKeymap,
      ...completionKeymap,
      ...foldKeymap,
      indentWithTab,
    ]),
    EditorView.updateListener.of((u) => {
      if (!u.docChanged) return
      if (serverDiags.length) {
        // 用户编辑后清空服务端诊断，避免行列错位
        serverDiags = []
      }
      emit('update:modelValue', u.state.doc.toString())
    }),
    lightTheme,
  ],
})

onMounted(() => {
  view = new EditorView({ state: buildState(props.modelValue || ''), parent: hostRef.value })
  serverDiags = props.serverDiagnostics || []
})

onBeforeUnmount(() => {
  if (view) {
    view.destroy()
    view = null
  }
})

// 外部切换任务时同步文档内容
watch(() => props.modelValue, (v) => {
  if (!view) return
  const cur = view.state.doc.toString()
  if ((v ?? '') === cur) return
  view.dispatch({ changes: { from: 0, to: cur.length, insert: v ?? '' } })
})

// 切换引擎 / 表清单时重新配置 SQL 方言与补全
watch(() => [props.dialect, props.tables], () => {
  if (!view) return
  view.dispatch({ effects: dialectCompartment.reconfigure(sqlFor(props.tables)) })
}, { deep: true })

// 服务端检查结果更新时刷新诊断
watch(() => props.serverDiagnostics, (v) => {
  serverDiags = v || []
  if (view) forceLinting(view)
})
</script>

<style scoped>
.sql-cm-host { width: 100%; min-width: 0; }
.sql-cm-host :deep(.cm-editor) { height: 100%; }
.sql-cm-host :deep(.cm-editor .cm-scroller) { overflow: auto; }
</style>
