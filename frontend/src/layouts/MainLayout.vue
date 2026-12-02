<template>
  <el-container class="shell" direction="vertical">
    <!-- 顶部一级分类导航栏（对齐中台双层导航风格） -->
    <el-header v-if="!flush" class="top-nav">
      <div class="top-brand" @click="router.push('/guide')">
        <img class="logo" src="/duck.png?v=insight" alt="Duck Insight" />
        <strong>Duck Insight</strong>
      </div>

      <nav class="top-tabs">
        <button
          v-for="g in menuGroups"
          :key="g.name"
          class="top-tab"
          :class="{ active: activeGroup === g.name }"
          @click="selectGroup(g)"
        >
          {{ g.name }}
        </button>
      </nav>

      <div class="top-right">
        <el-dropdown @command="onCmd">
          <span class="who">
            <span class="avatar">{{ (userStore.user.nickname || userStore.user.username || 'U').slice(0, 1) }}</span>
            {{ userStore.user.nickname || userStore.user.username }}
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="logout">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </el-header>

    <el-container class="body-shell">
      <!-- 左侧联动二级侧栏：随顶部一级分类切换 -->
      <el-aside v-if="!flush" width="208px" class="aside">
        <div class="group-header">
          <span>{{ activeGroup }}</span>
        </div>
        <el-menu
          :default-active="activeMenu"
          router
          class="side-menu"
          background-color="transparent"
          text-color="#475569"
          active-text-color="#1d6fd8"
        >
          <el-menu-item v-for="item in currentGroupItems" :key="item.path" :index="'/' + item.path">
            <el-icon><component :is="item.meta.icon" /></el-icon>
            <span>{{ item.meta.title }}</span>
          </el-menu-item>
        </el-menu>
      </el-aside>

      <el-main class="main" :class="{ flush: route.meta.flush }">
        <router-view />
      </el-main>
    </el-container>

    <!-- 全局右下角智能问答悬浮入口 -->
    <AiChat v-if="!flush" />
  </el-container>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'
import { getScenarios } from '@/api/user'
import AiChat from '@/components/AiChat.vue'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

const flush = computed(() => !!route.meta.flush)

const GROUP_ORDER = ['总览', '数据接入', '数据探查', '数据开发', '数仓工厂', '数据资产', '模型实验', '智能体', '系统管理']

const activeMenu = computed(() => {
  const p = route.path
  if (p.startsWith('/offline/sync')) return '/offline/sync'
  if (p.startsWith('/dev/tasks')) return '/dev/tasks'
  if (p.startsWith('/dev/dag')) return '/dev/dag'
  if (p.startsWith('/dw-factory/audit')) return '/dw-factory/audit'
  if (p.startsWith('/dw-factory')) return '/dw-factory'
  if (p.startsWith('/insight')) return '/insight'
  if (p.startsWith('/train')) return '/train'
  if (p.startsWith('/predict/records')) return '/predict/records'
  if (p.startsWith('/predict')) return '/predict'
  if (p.startsWith('/clean')) return '/clean'
  if (p.startsWith('/datasource')) return '/datasource'
  if (p.startsWith('/dataset')) return '/dataset'
  if (p.startsWith('/metrics')) return '/metrics'
  if (p.startsWith('/ask')) return '/ask'
  if (p.startsWith('/realtime/tasks')) return '/realtime/tasks'
  if (p.startsWith('/realtime/ops')) return '/realtime/ops'
  if (p.startsWith('/realtime/topics')) return '/realtime/topics'
  if (p.startsWith('/realtime/doris')) return '/realtime/doris'
  if (p.startsWith('/dag')) return '/dag'
  if (p.startsWith('/bi')) return '/bi'
  return p
})

const menus = computed(() => {
  const root = router.getRoutes().find(r => r.path === '/')
  return (root?.children || []).filter(r => {
    if (!r.meta?.title) return false
    if (r.meta.hidden) return false
    if (r.meta.roles && !r.meta.roles.includes(userStore.user.role)) return false
    return true
  })
})

const menuGroups = computed(() => {
  const buckets = {}
  for (const item of menus.value) {
    const name = item.meta?.group || '其他'
    if (!buckets[name]) buckets[name] = []
    buckets[name].push(item)
  }
  const ordered = GROUP_ORDER.filter(n => buckets[n]).map(n => ({ name: n, items: buckets[n] }))
  for (const name of Object.keys(buckets)) {
    if (!GROUP_ORDER.includes(name)) ordered.push({ name, items: buckets[name] })
  }
  return ordered
})

const activeGroup = computed(() => {
  if (route.meta?.group) return route.meta.group
  const hit = menus.value.find(m => ('/' + m.path) === activeMenu.value)
  return hit?.meta?.group || menuGroups.value[0]?.name || '总览'
})

const currentGroupItems = computed(() => {
  const g = menuGroups.value.find(x => x.name === activeGroup.value)
  return g ? g.items : []
})

const selectGroup = (g) => {
  if (g.items && g.items.length) {
    router.push('/' + g.items[0].path)
  }
}

const onCmd = (cmd) => {
  if (cmd === 'logout') {
    userStore.logout()
    ElMessage.success('已退出')
    router.push('/login')
  }
}

onMounted(async () => {
  const res = await getScenarios()
  userStore.setScenarios(res.data || [])
})
</script>

<style scoped>
.shell { height: 100vh; background: var(--bg); overflow: hidden; }

.top-nav {
  height: 54px !important;
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 0 20px;
  background: var(--panel);
  border-bottom: 1px solid var(--line);
  flex: none;
}

.top-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  flex: none;
  min-width: 172px;
}

.logo {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  object-fit: cover;
}

.top-brand strong {
  font-size: 15px;
  color: var(--text);
  letter-spacing: -0.02em;
}

.top-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: 1;
  overflow-x: auto;
  scrollbar-width: none;
}
.top-tabs::-webkit-scrollbar { display: none; }

.top-tab {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 14px;
  font-weight: 500;
  padding: 6px 12px;
  border-radius: 8px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s;
}

.top-tab:hover {
  background: #f1f5f9;
  color: #1e293b;
}

.top-tab.active {
  background: #eff6ff;
  color: #1d6fd8;
  font-weight: 600;
}

.top-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: none;
}

.who {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--text);
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
}

.avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent);
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 700;
}

.body-shell {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.aside {
  background: var(--panel);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  padding: 12px 10px;
}

.group-header {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
  padding: 6px 12px 12px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 8px;
}

.side-menu {
  flex: 1;
  border-right: none !important;
  overflow: auto;
}

.side-menu :deep(.el-menu-item) {
  border-radius: 8px;
  margin: 3px 0;
  height: 40px;
  font-size: 13px;
}

.side-menu :deep(.el-menu-item.is-active) {
  background: #eff6ff !important;
  color: #1d6fd8 !important;
  font-weight: 600;
}

.side-menu :deep(.el-menu-item:hover) {
  background: #f8fafc !important;
}

.main {
  background:
    radial-gradient(900px 420px at 100% 0%, rgba(29, 111, 216, 0.06), transparent 55%),
    radial-gradient(700px 360px at 0% 100%, rgba(15, 118, 110, 0.04), transparent 50%),
    var(--bg);
  padding: 18px 20px 26px;
  overflow: auto;
}

.main.flush {
  padding: 0;
  overflow: hidden;
  height: 100vh;
}
</style>
