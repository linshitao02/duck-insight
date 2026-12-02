<template>
  <div class="guide">
    <section class="hero">
      <div class="hero-grid" />
      <div class="hero-inner">
        <p class="eyebrow">总览 · 上手指南</p>
        <h1>离线数仓自动化：探查 → Agent 配置 → 人工发布</h1>
        <p class="lead">
          Data Agent 只负责<strong>自动配置</strong>同步任务、开发 SQL 与两套 DAG（全量 / T+1），
          <strong>不会自动跑任务，也不会推送 DolphinScheduler</strong>。看懂下面链路后，点方块即可跳转操作。
        </p>
        <div class="hero-actions">
          <el-button type="primary" @click="go('/profile')">从数据探查开始</el-button>
          <el-button @click="go('/dw-factory')">打开 Data Agent</el-button>
        </div>
      </div>
    </section>

    <section class="block">
      <div class="block-head">
        <h2>推荐操作链路</h2>
        <span>点击方块直接进入对应页面</span>
      </div>
      <div class="pipe">
        <template v-for="(s, i) in steps" :key="s.path">
          <button class="tile" type="button" @click="go(s.path)">
            <span class="idx">{{ i + 1 }}</span>
            <strong>{{ s.title }}</strong>
            <em>{{ s.module }}</em>
            <p>{{ s.desc }}</p>
            <span class="go">进入 →</span>
          </button>
          <span v-if="i < steps.length - 1" class="arrow" aria-hidden="true">→</span>
        </template>
      </div>
    </section>

    <section class="block two-col">
      <div class="panel">
        <h3>全量 vs T+1，怎么理解</h3>
        <ul>
          <li><b>全量 DAG</b>：首次灌历史数据。含全量 ODS 同步 +「全量」目录下的 DICT/DIM/DWD/DWS（DWD/DWS 按业务日 <code>dt</code> 分区写入）。</li>
          <li><b>T+1 DAG</b>：日常增量。含 T+1 ODS 抽取 +「T+1增量」目录 SQL（只写昨日 <code>dt</code> 分区）。配置好后由人工推到 DolphinScheduler，建议凌晨调度。</li>
          <li>业务日字段由<strong>数据探查</strong>识别（如 <code>order_time</code> / <code>settle_date</code>），并贯通 ODS → DWD → DWS。</li>
        </ul>
      </div>
      <div class="panel accent">
        <h3>Agent 会做什么 / 不会做什么</h3>
        <ul>
          <li>会做：按探查蓝图生成同步任务、分区 SQL、两套数据开发 DAG，并自动美化画布。</li>
          <li>不会做：自动执行同步/开发、自动上线 DolphinScheduler。</li>
          <li>建议顺序：探查（选 DeepSeek 等模型）→ 数仓工厂批准跑 Agent → 先手动跑全量 DAG 验证 → 再推 T+1 DAG 做日更。</li>
        </ul>
      </div>
    </section>

    <section class="block">
      <div class="block-head">
        <h2>常用入口</h2>
        <span>按需直达</span>
      </div>
      <div class="quick">
        <button v-for="q in quickLinks" :key="q.path" type="button" class="qcard" @click="go(q.path)">
          <strong>{{ q.title }}</strong>
          <span>{{ q.desc }}</span>
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'

const router = useRouter()
const go = (path) => router.push(path)

const steps = [
  {
    title: '配置业务源',
    module: '数据接入',
    path: '/datasource',
    desc: '先接好 MySQL 等业务库，Agent 才能探查与抽数。',
  },
  {
    title: '数据探查',
    module: '数据探查',
    path: '/profile',
    desc: '出表画像、质量问题，并识别日增量业务时间字段。',
  },
  {
    title: 'Data Agent',
    module: '数仓工厂',
    path: '/dw-factory',
    desc: '一键配置：全量/T+1 同步、分区 SQL、双 DAG（只配置不跑）。',
  },
  {
    title: '开发任务 / DAG',
    module: '数据开发',
    path: '/dev/dag',
    desc: '查看「全量」「T+1增量」目录与两套 DAG，手动执行或推 DS。',
  },
  {
    title: '运维复核',
    module: '数据开发',
    path: '/dev/ops',
    desc: '看同步/开发/DAG 实例成败，失败可定位重跑。',
  },
]

const quickLinks = [
  { title: '数据探查报告', path: '/profile', desc: '新建探查 / 看建模建议' },
  { title: '数仓工厂 · Data Agent', path: '/dw-factory', desc: '从探查报告创建作业' },
  { title: 'Agent 审计', path: '/dw-factory/audit', desc: '阶段轨迹与失败原因' },
  { title: '离线数据同步', path: '/offline/sync', desc: '查看 [Agent] ODS 任务' },
  { title: '数据开发任务', path: '/dev/tasks', desc: '全量 / T+1 SQL 目录' },
  { title: '数据开发 DAG', path: '/dev/dag', desc: 'FULL 与 T+1 两套编排' },
]
</script>

<style scoped>
.guide {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-bottom: 24px;
}
.hero {
  position: relative;
  overflow: hidden;
  border: 1px solid #dbe4f0;
  border-radius: 14px;
  background: linear-gradient(135deg, #f8fbff 0%, #eef6f3 48%, #f7f4ea 100%);
  padding: 28px 28px 24px;
}
.hero-grid {
  position: absolute;
  inset: 0;
  background-image: radial-gradient(#94a3b8 1px, transparent 1px);
  background-size: 18px 18px;
  opacity: .18;
  pointer-events: none;
}
.hero-inner { position: relative; max-width: 920px; }
.eyebrow {
  margin: 0 0 8px;
  font-size: 12px;
  letter-spacing: .04em;
  color: #64748b;
  font-weight: 600;
}
.hero h1 {
  margin: 0 0 10px;
  font-size: 26px;
  line-height: 1.25;
  color: #0f172a;
  font-weight: 720;
}
.lead {
  margin: 0 0 16px;
  font-size: 14px;
  line-height: 1.7;
  color: #334155;
  max-width: 780px;
}
.lead strong { color: #0f172a; }
.hero-actions { display: flex; gap: 8px; flex-wrap: wrap; }

.block {
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #fff;
  padding: 16px 18px 18px;
}
.block-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.block-head h2 {
  margin: 0;
  font-size: 16px;
  color: #0f172a;
}
.block-head span {
  font-size: 12px;
  color: #64748b;
}

.pipe {
  display: flex;
  align-items: stretch;
  gap: 8px;
  overflow-x: auto;
  padding-bottom: 4px;
}
.tile {
  flex: 1 1 160px;
  min-width: 168px;
  text-align: left;
  border: 1px solid #dbe4f0;
  border-radius: 12px;
  background: #f8fafc;
  padding: 14px 14px 12px;
  cursor: pointer;
  transition: border-color .15s, transform .15s, box-shadow .15s;
}
.tile:hover {
  border-color: #3b82f6;
  transform: translateY(-1px);
  box-shadow: 0 8px 18px rgba(15, 23, 42, .06);
  background: #fff;
}
.idx {
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #0f172a;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  margin-bottom: 8px;
}
.tile strong {
  display: block;
  font-size: 15px;
  color: #0f172a;
  margin-bottom: 2px;
}
.tile em {
  display: block;
  font-style: normal;
  font-size: 11px;
  color: #1d6fd8;
  margin-bottom: 8px;
}
.tile p {
  margin: 0 0 10px;
  font-size: 12px;
  line-height: 1.55;
  color: #475569;
  min-height: 56px;
}
.go {
  font-size: 12px;
  font-weight: 600;
  color: #1d6fd8;
}
.arrow {
  flex: 0 0 auto;
  align-self: center;
  color: #94a3b8;
  font-size: 18px;
  padding: 0 2px;
}

.two-col {
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  gap: 12px;
  border: none;
  background: transparent;
  padding: 0;
}
.panel {
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #fff;
  padding: 16px 18px;
}
.panel.accent {
  background: #f8fafc;
  border-color: #dbe4f0;
}
.panel h3 {
  margin: 0 0 10px;
  font-size: 15px;
  color: #0f172a;
}
.panel ul {
  margin: 0;
  padding-left: 18px;
  color: #334155;
  font-size: 13px;
  line-height: 1.7;
}
.panel code {
  font-size: 12px;
  background: #eef2ff;
  color: #1e3a8a;
  padding: 0 4px;
  border-radius: 4px;
}

.quick {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}
.qcard {
  text-align: left;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  padding: 12px 14px;
  cursor: pointer;
  transition: border-color .15s, background .15s;
}
.qcard:hover {
  border-color: #3b82f6;
  background: #f8fbff;
}
.qcard strong {
  display: block;
  font-size: 13px;
  color: #0f172a;
  margin-bottom: 4px;
}
.qcard span {
  font-size: 12px;
  color: #64748b;
}

@media (max-width: 960px) {
  .two-col { grid-template-columns: 1fr; }
  .arrow { display: none; }
  .tile p { min-height: 0; }
}
</style>
