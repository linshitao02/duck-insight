<template>
  <div class="ddag-page">
    <!-- ==================== 视图 1：数据开发 DAG 列表 ==================== -->
    <template v-if="!editingDag">
      <div class="page-head">
        <div>
          <h2>数据开发 DAG 编排（同步 + 开发联合调度）</h2>
          <p>独立于模型训练 DAG。先在列表中选择或新建数据开发 DAG，点击进入后可拖入离线同步任务与各开发大类任务进行可视化连线编排与调度。</p>
        </div>
        <div class="head-ops">
          <el-tag :type="status.dolphinscheduler?.ok ? 'success' : 'warning'" effect="light">
            DolphinScheduler: {{ status.dolphinscheduler?.ok ? '在线' : '未就绪' }}
          </el-tag>
          <el-button v-if="status.dolphinscheduler?.url" size="small" tag="a" :href="status.dolphinscheduler.url" target="_blank">
            打开 DolphinScheduler UI
          </el-button>
          <el-button type="primary" size="small" @click="newDag">+ 新建数据开发 DAG</el-button>
        </div>
      </div>

      <!-- 筛选栏 -->
      <div class="filter-bar">
        <el-input
          v-model="dagFilter.keyword"
          size="small"
          clearable
          placeholder="搜索 DAG 名称 / Cron / 描述..."
          style="width:260px"
        />
        <el-select v-model="dagFilter.category" size="small" clearable filterable placeholder="业务域/分类" style="width:150px">
          <el-option label="全部分类" value="" />
          <el-option v-for="c in dagCategoryOptions" :key="c" :label="c" :value="c" />
        </el-select>
        <el-select v-model="dagFilter.status" size="small" clearable placeholder="最近状态" style="width:130px">
          <el-option label="全部状态" value="" />
          <el-option label="SUCCESS" value="SUCCESS" />
          <el-option label="FAILED" value="FAILED" />
          <el-option label="RUNNING" value="RUNNING" />
          <el-option label="IDLE" value="IDLE" />
        </el-select>
        <el-select v-model="dagFilter.engine" size="small" clearable placeholder="调度引擎" style="width:140px">
          <el-option label="全部引擎" value="" />
          <el-option label="DolphinScheduler" value="dolphinscheduler" />
          <el-option label="本地调度" value="local" />
        </el-select>
        <span class="filter-count">共 {{ filteredDags.length }} / {{ dags.length }} 个 DAG</span>
      </div>

      <div v-if="!filteredDags.length" class="dag-empty">
        <div class="dag-empty-title">{{ dags.length ? '未找到匹配的 DAG' : '暂无数据开发 DAG' }}</div>
        <div class="dag-empty-sub">
          {{ dags.length ? '请尝试调整筛选条件或清空搜索关键词。' : '点击右上角「+ 新建数据开发 DAG」开始编排离线同步与数仓开发任务。' }}
        </div>
        <el-button v-if="!dags.length" type="primary" size="small" @click="newDag">+ 新建数据开发 DAG</el-button>
      </div>

      <div v-else class="dag-grid">
        <div v-for="d in filteredDags" :key="d.id" class="dag-card" @click="selectDag(d)">
          <div class="dag-card-head">
            <strong class="dag-card-title" :title="d.name">{{ d.name }}</strong>
            <div class="dag-card-tags">
              <el-tag v-if="d.category" size="small" type="warning" effect="plain">{{ d.category }}</el-tag>
              <el-tag size="small" :type="statusTag(d.last_status)">{{ d.last_status || 'IDLE' }}</el-tag>
            </div>
          </div>
          <div class="dag-card-meta">
            <span>节点数：{{ (d.nodes || []).length }} 个</span>
            <span>调度方式：{{ d.scheduler_engine === 'dolphinscheduler' ? 'DolphinScheduler' : '本地拓扑' }}</span>
            <span>定时策略：{{ d.schedule_enabled ? (d.schedule_cron || '已开启') : '手动触发' }}</span>
          </div>
          <div class="dag-card-foot">
            <span class="muted">
              {{ d.ds_process_code ? `DS 工作流 #${d.ds_process_code}` : '未推送 DS' }}
            </span>
            <div class="dag-card-ops" @click.stop>
              <el-button type="primary" link size="small" @click="selectDag(d)">进入编排 →</el-button>
              <el-button type="danger" link size="small" @click="onDeleteByItem(d)">删除</el-button>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ==================== 视图 2：DAG 编排画布工作台 ==================== -->
    <template v-else>
      <div class="page-head">
        <div class="dag-crumb">
          <el-button size="small" @click="backToDagList">← 返回 DAG 列表</el-button>
          <div>
            <h2>{{ current.name || '新建数据开发 DAG' }}</h2>
            <p>从左侧拖入「离线同步任务 (DataX)」和各开发大类的「数据开发任务」连线编排，支持滚轮缩放与左键拖拽画布、本地拓扑执行及一键推送 DolphinScheduler。</p>
          </div>
        </div>
        <div class="head-ops">
          <el-tag :type="status.dolphinscheduler?.ok ? 'success' : 'warning'" effect="light">
            DolphinScheduler: {{ status.dolphinscheduler?.ok ? '在线' : '未就绪' }}
          </el-tag>
          <el-button v-if="status.dolphinscheduler?.url" size="small" tag="a" :href="status.dolphinscheduler.url" target="_blank">
            打开 DolphinScheduler UI
          </el-button>
        </div>
      </div>

      <div class="ddag-shell">
        <!-- 左侧：可拖拽任务库（按大类/业务域钻取 + 搜索直达） -->
        <aside class="left-col">
          <div class="box" style="flex:1;display:flex;flex-direction:column;min-height:0">
            <div class="box-title-row">
              <span class="box-title" style="margin-bottom:0">拖拽任务入画布</span>
              <span class="muted" style="font-size:11px">
                {{ (catalog.sync_tasks?.length || 0) + (catalog.dev_tasks?.length || 0) }} 个任务
              </span>
            </div>
            <el-input
              v-model="catKeyword"
              size="small"
              clearable
              placeholder="搜索任务名 / 分类 / 大类..."
              style="margin-bottom:8px"
            />

            <!-- 1. 搜索模式：跨大类直接匹配 -->
            <div v-if="catKeyword.trim()" class="cat-scroll">
              <div class="cat-sub">离线同步匹配（{{ filteredSyncTasks.length }}）</div>
              <div v-if="!filteredSyncTasks.length" class="muted" style="margin-bottom:8px">无匹配的离线同步任务</div>
              <div
                v-for="t in filteredSyncTasks"
                :key="'s-' + t.ref_id"
                class="cat-item sync"
                draggable="true"
                @dragstart="onDragTask($event, t)"
              >
                <div class="cat-item-top">
                  <strong :title="t.label">{{ formatTaskParts(t.label).name }}</strong>
                  <span class="cat-pill sync">{{ formatTaskParts(t.label).layer || t.category || '未分类' }}</span>
                </div>
                <div class="cat-meta" :title="t.label">{{ t.sub }}</div>
              </div>

              <div class="cat-sub" style="margin-top:10px">数据开发匹配（{{ filteredDevTasks.length }}）</div>
              <div v-if="!filteredDevTasks.length" class="muted">无匹配的数据开发任务</div>
              <div
                v-for="t in filteredDevTasks"
                :key="'d-' + t.ref_id"
                class="cat-item dev"
                draggable="true"
                @dragstart="onDragTask($event, t)"
              >
                <div class="cat-item-top">
                  <strong :title="t.label">{{ formatTaskParts(t.label).name }}</strong>
                  <span class="cat-pill" :class="(t.engine || 'doris').toLowerCase()">{{ formatTaskParts(t.label).layer || t.engine }}</span>
                </div>
                <div class="cat-meta">
                  {{ t.workspace_name }}{{ t.folder_name ? ` / ${t.folder_name}` : '' }} · {{ t.target_table || t.edit_mode }}
                </div>
              </div>
            </div>

            <!-- 2. 二级视图：已点进某个开发大类或离线同步业务域 -->
            <div v-else-if="activeGroup" class="cat-scroll">
              <div class="drill-head">
                <el-button size="small" link type="primary" @click="activeGroup = null">← 返回大类</el-button>
                <div class="drill-title">
                  <span class="cat-pill" :class="activeGroup.badgeClass">{{ activeGroup.badge }}</span>
                  <strong :title="activeGroup.title">{{ activeGroup.title }}</strong>
                </div>
              </div>

              <template v-if="activeGroup.kind === 'sync'">
                <div v-if="!activeGroupTasks.length" class="muted">该分类下暂无离线同步任务</div>
                <div
                  v-for="t in activeGroupTasks"
                  :key="'s-' + t.ref_id"
                  class="cat-item sync"
                  draggable="true"
                  @dragstart="onDragTask($event, t)"
                >
                  <strong :title="t.label">{{ formatTaskParts(t.label).name }}</strong>
                  <div class="cat-meta" :title="t.label">
                    <span v-if="formatTaskParts(t.label).layer" class="layer-inline">{{ formatTaskParts(t.label).layer }}</span>
                    {{ t.sub }}
                  </div>
                </div>
              </template>

              <template v-else>
                <div v-if="!activeDevFolders.length" class="muted">该大类下暂无数据开发任务</div>
                <div v-for="fg in activeDevFolders" :key="fg.folder" class="folder-block">
                  <div class="folder-sub">📁 {{ fg.folder }}（{{ fg.tasks.length }}）</div>
                  <div
                    v-for="t in fg.tasks"
                    :key="'d-' + t.ref_id"
                    class="cat-item dev"
                    draggable="true"
                    @dragstart="onDragTask($event, t)"
                  >
                    <strong :title="t.label">{{ formatTaskParts(t.label).name }}</strong>
                    <div class="cat-meta" :title="t.label">
                      <span v-if="formatTaskParts(t.label).layer" class="layer-inline">{{ formatTaskParts(t.label).layer }}</span>
                      {{ t.target_table || (t.edit_mode === 'sql' ? 'SQL 脚本' : '画布任务') }}
                    </div>
                  </div>
                </div>
              </template>
            </div>

            <!-- 3. 一级视图：大类 / 业务域卡片导航，点进去再拖拉拽 -->
            <div v-else class="cat-scroll">
              <div class="cat-section-head">
                <span>数据开发大类</span>
                <span class="cat-cnt">{{ devGroups.length }} 个大类 · {{ catalog.dev_tasks.length }} 个任务</span>
              </div>
              <div v-if="!devGroups.length" class="muted" style="margin-bottom:10px">
                请先在「数据开发任务」创建大类与任务
              </div>
              <div
                v-for="g in devGroups"
                :key="'ws-' + g.key"
                class="group-card dev"
                @click="openGroup(g)"
              >
                <div class="gc-top">
                  <strong class="gc-name" :title="g.title">{{ g.title }}</strong>
                  <span class="cat-pill" :class="g.badgeClass">{{ g.badge }}</span>
                </div>
                <div class="gc-foot">
                  <span>{{ g.count }} 个开发任务</span>
                  <span class="gc-arrow">进入拖拽 →</span>
                </div>
              </div>

              <div class="cat-section-head" style="margin-top:12px">
                <span>离线同步（DataX）</span>
                <span class="cat-cnt">{{ syncGroups.length }} 个分类 · {{ catalog.sync_tasks.length }} 个任务</span>
              </div>
              <div v-if="!syncGroups.length" class="muted">
                请先在「离线数据同步」创建任务
              </div>
              <div
                v-for="g in syncGroups"
                :key="'sc-' + g.key"
                class="group-card sync"
                @click="openGroup(g)"
              >
                <div class="gc-top">
                  <strong class="gc-name" :title="g.title">{{ g.title }}</strong>
                  <span class="cat-pill sync">DataX</span>
                </div>
                <div class="gc-foot">
                  <span>{{ g.count }} 个同步任务</span>
                  <span class="gc-arrow">进入拖拽 →</span>
                </div>
              </div>
            </div>
          </div>
        </aside>

      <!-- 右侧画布 + 运行态 -->
      <section class="right-col">
        <div class="toolbar">
          <span class="name-label">DAG 名称<em>*</em></span>
          <el-input v-model="current.name" size="small" placeholder="DAG 名称（如：电商每日 T+1 入仓与加工）" style="width:260px" />
          <el-select v-model="current.category" size="small" clearable filterable placeholder="业务域/分类" style="width:140px">
            <el-option v-for="c in dagFormCategoryOptions" :key="c" :label="c" :value="c" />
          </el-select>
          <el-button size="small" :type="current.schedule_enabled ? 'primary' : 'default'" plain @click="openSchedDialog">
            ⏰ {{ current.schedule_enabled ? `定时: ${current.schedule_cron || '未设置'}` : '配置定时调度' }}
          </el-button>
          <div style="flex:1" />
          <el-button size="small" :disabled="!current.nodes.length" :loading="layouting" @click="onAutoLayout">自动美化</el-button>
          <el-button size="small" type="primary" @click="onSave">保存编排</el-button>
          <el-button v-if="current.id" size="small" type="success" :loading="running" @click="onRun">立即执行</el-button>
          <el-button v-if="current.id" size="small" type="warning" :loading="pushing" @click="onPushDs">推送 DolphinScheduler</el-button>
          <el-button v-if="current.id" size="small" type="danger" plain @click="onDelete">删除</el-button>
        </div>

        <div v-if="current.ds_process_code" class="ds-bar">
          <div class="ds-bar-left">
            <span>DolphinScheduler：工作流 <code>{{ current.ds_process_code }}</code></span>
            <el-tag size="small" :type="dsState.workflow_state === 'ONLINE' ? 'success' : 'info'" effect="plain">
              工作流: {{ dsState.workflow_state === 'ONLINE' ? '已上线' : (dsState.workflow_state === 'OFFLINE' ? '已下线' : dsState.workflow_state || '未知') }}
            </el-tag>
            <el-tag size="small" :type="dsState.schedule_state === 'ONLINE' ? 'primary' : 'info'" effect="plain">
              定时: {{ dsState.schedule_state === 'ONLINE' ? `在线 (${dsState.schedule_cron || ''})` : '未上线' }}
            </el-tag>
            <el-tag v-if="dsState.is_running" size="small" type="warning" effect="dark">
              ● 正在 DS 中运行（{{ dsState.running_count }} 个实例）
            </el-tag>
            <el-tag v-else size="small" type="info" effect="plain">
              DS 空闲{{ dsState.latest_instance?.state ? ` · 最近: ${dsState.latest_instance.state}` : '' }}
            </el-tag>
          </div>
          <div class="ds-bar-ops">
            <el-button size="small" link type="primary" :loading="dsStateLoading" @click="loadDsState">刷新状态</el-button>
            <el-button size="small" type="warning" plain :loading="offlining" @click="onOfflineDs(false)">停止并下线</el-button>
            <el-button size="small" type="danger" plain :loading="offlining" @click="onOfflineDs(true)">撤回 DS</el-button>
          </div>
        </div>

        <!-- 拖拽画布（支持滚轮缩放 + 左键拖拽平移） -->
        <div
          ref="stageRef"
          class="dag-stage"
          :class="{ 'drag-over': isDragOver, panning: isPanning }"
          @dragover.prevent="isDragOver = true"
          @dragleave="isDragOver = false"
          @drop="onDropTask"
          @wheel.prevent="onStageWheel"
          @mousedown="onStageMouseDown"
          @mousemove="onStageMove"
          @mouseup="onStageMouseUp"
          @mouseleave="onStageMouseUp"
        >
          <div class="zoom-bar" @mousedown.stop>
            <button class="z-btn" @click="adjustZoom(-0.15)">−</button>
            <span class="z-pct">{{ Math.round(viewport.scale * 100) }}%</span>
            <button class="z-btn" @click="adjustZoom(0.15)">+</button>
            <button class="z-btn" @click="resetViewport">重置</button>
          </div>

          <div v-if="!current.nodes.length" class="stage-empty">
            从左侧拖入「离线同步任务」或「数据开发任务」到此处；按住节点右侧圆点拖到下游节点即可连线（支持一对多并行分支），点击连线可删除。
          </div>

          <div
            class="dag-viewport"
            :style="{ transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.scale})` }"
          >
            <svg class="edge-svg" width="3200" height="2400">
              <defs>
                <marker id="ddag-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
                  <path d="M0,0.5 L0,6.5 L7.5,3.5 z" fill="#475569" />
                </marker>
                <marker id="ddag-arrow-draft" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
                  <path d="M0,0.5 L0,6.5 L7.5,3.5 z" fill="#2563eb" />
                </marker>
              </defs>
              <g
                v-for="(e, idx) in current.edges"
                :key="`${e.source}-${e.target}-${idx}`"
                class="edge-group"
                @click.stop="current.edges.splice(idx, 1)"
              >
                <title>点击删除连线</title>
                <path :d="edgePath(e.source, e.target)" class="edge-hit" fill="none" />
                <path
                  :d="edgePath(e.source, e.target)"
                  class="edge-line"
                  fill="none"
                  marker-end="url(#ddag-arrow)"
                />
              </g>
              <path
                v-if="dragLink.active"
                :d="bezierPath(dragLink.x1, dragLink.y1, dragLink.x2, dragLink.y2)"
                class="edge-draft"
                fill="none"
                marker-end="url(#ddag-arrow-draft)"
              />
            </svg>

            <div
              v-for="n in current.nodes"
              :key="n.id"
              class="dag-node"
              :class="[n.type, { linking: linkFrom === n.id || (dragLink.active && dragLink.sourceId === n.id), 'link-target': dragLink.active && dragLink.sourceId !== n.id }]"
              :style="{ left: n.x + 'px', top: n.y + 'px' }"
              @mousedown.stop="startMove($event, n)"
              @mouseup.stop="finishDragLink(n)"
              @click.stop="onNodeClick(n)"
            >
              <div class="port port-in" title="拖到此处连为下游" @mouseup.stop="finishDragLink(n)" />
              <div class="port port-out" title="按住拖拽连线到下游节点（可连多个并行分支）" @mousedown.stop="startDragLink($event, n)" />
              <div class="dn-head">
                <div class="dn-tags">
                  <el-tag size="small" :type="n.type === 'sync' ? 'primary' : 'success'">
                    {{ n.type === 'sync' ? '离线同步' : '数据开发' }}
                  </el-tag>
                  <el-tag
                    v-if="formatTaskParts(n.label).layer"
                    size="small"
                    effect="plain"
                    :type="layerTagType(formatTaskParts(n.label).layer)"
                  >
                    {{ formatTaskParts(n.label).layer }}
                  </el-tag>
                </div>
                <div class="dn-ops">
                  <button class="dn-btn" title="也可点击此按钮再点目标节点连线" @click.stop="linkFrom = linkFrom === n.id ? null : n.id">连线</button>
                  <button class="dn-btn danger" @click.stop="removeNode(n.id)">×</button>
                </div>
              </div>
              <div class="dn-title" :title="n.label">{{ formatTaskParts(n.label).name }}</div>
              <div class="dn-sub" :title="n.label">#{{ n.ref_id }} · {{ n.label }}</div>
            </div>
          </div>
        </div>

        <!-- 最近执行节点追踪 -->
        <div class="runs-panel">
          <div class="box-title">最近执行历史（点击查看各节点状态）</div>
          <el-table :data="runs" stripe border size="small" max-height="180">
            <el-table-column prop="id" label="Run" width="60" />
            <el-table-column label="状态" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="节点执行链" min-width="320">
              <template #default="{ row }">
                <div class="state-chips">
                  <el-tag v-for="s in (row.node_states || [])" :key="s.node_id" size="small" :type="statusTag(s.status)" effect="plain">
                    {{ s.label }} ({{ s.status }}<template v-if="s.rows != null"> · {{ s.rows }}行</template>)
                  </el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="elapsed_ms" label="耗时(ms)" width="90" />
            <el-table-column prop="start_time" label="开始时间" width="160" />
          </el-table>
        </div>
      </section>
    </div>
    </template>

    <!-- 弹窗：定时调度配置（支持保存并一键推送到 DolphinScheduler） -->
    <!-- 新建 DAG：先命名再进入画布 -->
    <el-dialog v-model="createDlg.visible" title="新建数据开发 DAG" width="460px" destroy-on-close>
      <el-form label-width="84px" @submit.prevent="confirmCreateDag">
        <el-form-item label="DAG 名称" required>
          <el-input
            v-model="createDlg.name"
            maxlength="64"
            show-word-limit
            placeholder="如：电商每日 T+1 入仓与加工"
            @keyup.enter="confirmCreateDag"
          />
        </el-form-item>
        <el-form-item label="业务域/分类">
          <el-select v-model="createDlg.category" clearable filterable placeholder="可选，从系统业务域选择" style="width:100%">
            <el-option v-for="c in domainNames" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createDlg.description" type="textarea" :rows="2" placeholder="可选，说明这个 DAG 的用途" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDlg.visible = false">取消</el-button>
        <el-button type="primary" :loading="createDlg.saving" @click="confirmCreateDag">开始编排</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="schedDlg.visible" title="定时调度配置" width="500px" destroy-on-close>
      <el-form label-width="96px" size="small">
        <el-form-item label="启用定时">
          <el-switch v-model="schedDlg.enabled" active-text="开启定时调度" inactive-text="仅手动触发" />
        </el-form-item>

        <template v-if="schedDlg.enabled">
          <el-form-item label="调度周期">
            <el-radio-group v-model="schedDlg.mode" @change="rebuildCronFromPreset">
              <el-radio-button value="daily">每天</el-radio-button>
              <el-radio-button value="hourly">每小时</el-radio-button>
              <el-radio-button value="weekly">每周</el-radio-button>
              <el-radio-button value="monthly">每月</el-radio-button>
              <el-radio-button value="custom">自定义</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <el-form-item v-if="schedDlg.mode === 'weekly'" label="执行星期">
            <el-select v-model="schedDlg.weekday" style="width:180px" @change="rebuildCronFromPreset">
              <el-option label="每周一" value="MON" />
              <el-option label="每周二" value="TUE" />
              <el-option label="每周三" value="WED" />
              <el-option label="每周四" value="THU" />
              <el-option label="每周五" value="FRI" />
              <el-option label="每周六" value="SAT" />
              <el-option label="每周日" value="SUN" />
            </el-select>
          </el-form-item>

          <el-form-item v-if="schedDlg.mode === 'monthly'" label="执行日期">
            <el-input-number v-model="schedDlg.dayOfMonth" :min="1" :max="28" @change="rebuildCronFromPreset" />
            <span class="muted" style="margin-left:8px">号</span>
          </el-form-item>

          <el-form-item v-if="schedDlg.mode !== 'custom'" label="执行时间">
            <div style="display:flex;align-items:center;gap:6px">
              <template v-if="schedDlg.mode !== 'hourly'">
                <el-input-number v-model="schedDlg.hour" :min="0" :max="23" style="width:100px" @change="rebuildCronFromPreset" />
                <span>时</span>
              </template>
              <el-input-number v-model="schedDlg.minute" :min="0" :max="59" style="width:100px" @change="rebuildCronFromPreset" />
              <span>分</span>
            </div>
          </el-form-item>

          <el-form-item label="Cron 表达式">
            <el-input
              v-model="schedDlg.cron"
              :disabled="schedDlg.mode !== 'custom'"
              placeholder="如：0 0 2 * * ? *（7位 Quartz Cron）"
            />
            <div class="muted" style="margin-top:4px">时区默认 Asia/Shanghai，推送后将自动在 DolphinScheduler 创建并上线定时任务。</div>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button size="small" @click="schedDlg.visible = false">取消</el-button>
        <el-button size="small" :loading="schedDlg.saving" @click="onApplySchedule(false)">仅保存配置</el-button>
        <el-button size="small" type="warning" :loading="schedDlg.saving" @click="onApplySchedule(true)">
          保存并推送 DolphinScheduler
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getDataDagStatus, getDataDagCatalog, listDataDags, layoutDataDag, saveDataDag,
  deleteDataDag, runDataDag, pushDataDagToDs, getDataDagDsState, offlineDataDagFromDs, listDataDagRuns,
} from '@/api'
import { useDomainOptions } from '@/utils/domainStore'

const { domainNames, ensureDomains, mergeWithExisting } = useDomainOptions()

const status = reactive({ dolphinscheduler: {} })
const catalog = reactive({ sync_tasks: [], dev_tasks: [], workspaces: [] })
const dags = ref([])
const editingDag = ref(false)
const dagFilter = reactive({ keyword: '', category: '', status: '', engine: '' })
const dagCategoryOptions = computed(() => mergeWithExisting(dags.value.map(d => d.category)))
const dagFormCategoryOptions = computed(() => {
  const cur = (current.category || '').trim()
  return cur && !domainNames.value.includes(cur) ? [cur, ...domainNames.value] : domainNames.value
})
const catKeyword = ref('')
const activeGroup = ref(null)

const filteredDags = computed(() => {
  const kw = dagFilter.keyword.trim().toLowerCase()
  return dags.value.filter(d => {
    if (dagFilter.category && (d.category || '') !== dagFilter.category) return false
    if (dagFilter.status && (d.last_status || 'IDLE') !== dagFilter.status) return false
    if (dagFilter.engine) {
      const eng = d.scheduler_engine === 'dolphinscheduler' ? 'dolphinscheduler' : 'local'
      if (eng !== dagFilter.engine) return false
    }
    if (kw) {
      const hay = `${d.name || ''} ${d.schedule_cron || ''} ${d.description || ''}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

const filteredSyncTasks = computed(() => {
  const kw = catKeyword.value.trim().toLowerCase()
  if (!kw) return catalog.sync_tasks || []
  return (catalog.sync_tasks || []).filter(t => `${t.label || ''} ${t.category || ''} ${t.sub || ''}`.toLowerCase().includes(kw))
})

const filteredDevTasks = computed(() => {
  const kw = catKeyword.value.trim().toLowerCase()
  if (!kw) return catalog.dev_tasks || []
  return (catalog.dev_tasks || []).filter(t => `${t.label || ''} ${t.workspace_name || ''} ${t.folder_name || ''} ${t.sub || ''}`.toLowerCase().includes(kw))
})

const devGroups = computed(() => {
  const map = new Map()
  for (const w of (catalog.workspaces || [])) {
    const key = String(w.id)
    const eng = (w.engine || 'DORIS').toUpperCase()
    map.set(key, { kind: 'dev', key, title: w.name, badge: eng, badgeClass: eng.toLowerCase(), tasks: [] })
  }
  for (const t of (catalog.dev_tasks || [])) {
    const key = String(t.workspace_id || 'default')
    if (!map.has(key)) {
      const eng = (t.engine || 'DORIS').toUpperCase()
      map.set(key, { kind: 'dev', key, title: t.workspace_name || '默认空间', badge: eng, badgeClass: eng.toLowerCase(), tasks: [] })
    }
    map.get(key).tasks.push(t)
  }
  return Array.from(map.values()).map(g => ({ ...g, count: g.tasks.length }))
})

const syncGroups = computed(() => {
  const map = new Map()
  for (const t of (catalog.sync_tasks || [])) {
    const cat = (t.category || '').trim() || '未分类'
    if (!map.has(cat)) {
      map.set(cat, { kind: 'sync', key: cat, title: cat, badge: 'DataX', badgeClass: 'sync', tasks: [] })
    }
    map.get(cat).tasks.push(t)
  }
  return Array.from(map.values())
    .sort((a, b) => (a.key === '未分类' ? 1 : b.key === '未分类' ? -1 : a.key.localeCompare(b.key)))
    .map(g => ({ ...g, count: g.tasks.length }))
})

const openGroup = (g) => {
  activeGroup.value = { kind: g.kind, key: g.key, title: g.title, badge: g.badge, badgeClass: g.badgeClass }
}

const activeGroupTasks = computed(() => {
  if (!activeGroup.value) return []
  const list = activeGroup.value.kind === 'sync' ? syncGroups.value : devGroups.value
  const found = list.find(g => g.key === activeGroup.value.key)
  return found ? found.tasks : []
})

const activeDevFolders = computed(() => {
  if (!activeGroup.value || activeGroup.value.kind !== 'dev') return []
  const map = new Map()
  for (const t of activeGroupTasks.value) {
    const fn = (t.folder_name || '').trim() || '大类根目录'
    if (!map.has(fn)) map.set(fn, [])
    map.get(fn).push(t)
  }
  return Array.from(map.entries())
    .sort((a, b) => (a[0] === '大类根目录' ? 1 : b[0] === '大类根目录' ? -1 : a[0].localeCompare(b[0])))
    .map(([folder, tasks]) => ({ folder, tasks }))
})
const runs = ref([])
const running = ref(false)
const layouting = ref(false)
const pushing = ref(false)
const offlining = ref(false)
const dsStateLoading = ref(false)
const dsState = reactive({
  synced: false, exists: false, workflow_state: '', schedule_state: '', schedule_cron: '',
  is_running: false, running_count: 0, latest_instance: null,
})
const stageRef = ref(null)
const linkFrom = ref(null)
const dragLink = reactive({ active: false, sourceId: null, x1: 0, y1: 0, x2: 0, y2: 0 })
const movingNode = ref(null)
const isDragOver = ref(false)
let moveOffset = { x: 0, y: 0 }
const viewport = reactive({ x: 0, y: 0, scale: 1 })
const isPanning = ref(false)
let panStart = { mx: 0, my: 0, vx: 0, vy: 0 }

const adjustZoom = (delta) => {
  viewport.scale = Math.min(2, Math.max(0.4, +(viewport.scale + delta).toFixed(2)))
}
const resetViewport = () => { viewport.x = 0; viewport.y = 0; viewport.scale = 1 }
const onStageWheel = (e) => {
  const rect = stageRef.value?.getBoundingClientRect()
  if (!rect) return
  const oldS = viewport.scale
  const newS = Math.min(2, Math.max(0.4, +(oldS * (e.deltaY < 0 ? 1.1 : 0.9)).toFixed(3)))
  const mx = e.clientX - rect.left
  const my = e.clientY - rect.top
  viewport.x = mx - ((mx - viewport.x) / oldS) * newS
  viewport.y = my - ((my - viewport.y) / oldS) * newS
  viewport.scale = newS
}
const onStageMouseDown = (e) => {
  if (e.button !== 0) return
  isPanning.value = true
  panStart = { mx: e.clientX, my: e.clientY, vx: viewport.x, vy: viewport.y }
}
const onStageMouseUp = () => {
  movingNode.value = null
  isPanning.value = false
  dragLink.active = false
  dragLink.sourceId = null
}

const current = reactive({
  id: null, name: '', description: '', category: '', schedule_cron: '', schedule_enabled: false,
  scheduler_engine: 'local', ds_project_code: '', ds_process_code: '',
  nodes: [], edges: [],
})

const statusTag = (s) => ({ SUCCESS: 'success', RUNNING: 'warning', FAILED: 'danger', SKIPPED: 'info' }[s] || 'info')

const loadAll = async () => {
  ensureDomains()
  const [stRes, catRes, dagRes] = await Promise.all([
    getDataDagStatus().catch(() => ({ data: {} })),
    getDataDagCatalog().catch(() => ({ data: { sync_tasks: [], dev_tasks: [] } })),
    listDataDags().catch(() => ({ data: [] })),
  ])
  Object.assign(status, stRes.data || {})
  Object.assign(catalog, catRes.data || {})
  dags.value = dagRes.data || []
}

const loadRuns = async (dagId) => {
  const res = await listDataDagRuns(dagId ? { dag_id: dagId, limit: 20 } : { limit: 20 })
  runs.value = res.data || []
}

const loadDsState = async () => {
  if (!current.id || !current.ds_process_code) {
    Object.assign(dsState, { synced: false, exists: false, workflow_state: '', schedule_state: '', schedule_cron: '', is_running: false, running_count: 0, latest_instance: null })
    return
  }
  dsStateLoading.value = true
  try {
    const res = await getDataDagDsState(current.id)
    Object.assign(dsState, res.data || {})
  } catch (e) {
    // 静默失败，不阻断页面操作
  } finally {
    dsStateLoading.value = false
  }
}

const selectDag = async (d) => {
  Object.assign(current, {
    id: d.id, name: d.name, description: d.description || '', category: d.category || '',
    schedule_cron: d.schedule_cron || '', schedule_enabled: !!d.schedule_enabled,
    scheduler_engine: d.scheduler_engine || 'local',
    ds_project_code: d.ds_project_code || '', ds_process_code: d.ds_process_code || '',
    nodes: JSON.parse(JSON.stringify(d.nodes || [])),
    edges: JSON.parse(JSON.stringify(d.edges || [])),
  })
  editingDag.value = true
  resetViewport()
  await Promise.all([loadRuns(d.id), loadDsState()])
}

const createDlg = reactive({ visible: false, saving: false, name: '', description: '', category: '' })

// 点击「新建」先弹出命名框，确认名称后再进入画布编排
const newDag = () => {
  createDlg.name = ''
  createDlg.description = ''
  createDlg.category = ''
  createDlg.visible = true
}

// 确认名称后立即落库（空画布），保证返回列表时能看到这个 DAG；后续编排通过「保存编排」更新
const confirmCreateDag = async () => {
  const name = createDlg.name.trim()
  if (!name) return ElMessage.warning('请先填写 DAG 名称')
  createDlg.saving = true
  try {
    const res = await saveDataDag({
      name,
      description: createDlg.description.trim(),
      category: (createDlg.category || '').trim(),
      schedule_cron: '0 0 2 * * ?',
      schedule_enabled: false,
      scheduler_engine: 'local',
      nodes: [],
      edges: [],
    }, null)
    createDlg.visible = false
    await loadAll()
    await selectDag(res.data)
    ElMessage.success('已创建 DAG，可开始编排')
  } finally {
    createDlg.saving = false
  }
}

const backToDagList = async () => {
  editingDag.value = false
  catKeyword.value = ''
  await loadAll()
}

const NODE_W = 228
const NODE_H = 96

/** 去掉 [Agent] 前缀，拆出 ODS/DICT/… 层与表名，便于节点内完整辨认 */
const formatTaskParts = (label) => {
  const full = (label || '').trim()
  const stripped = full.replace(/^\[Agent\]\s*/i, '')
  const m = stripped.match(/^(ODS|DICT|DIM|DWD|DWS|ADS)\.(.+)$/i)
  if (m) {
    return { layer: m[1].toUpperCase(), name: m[2], full }
  }
  const m2 = stripped.match(/^(ods|dict|dim|dwd|dws|ads)_(.+)$/i)
  if (m2) {
    return { layer: m2[1].toUpperCase(), name: stripped, full }
  }
  return { layer: '', name: stripped || full || '未命名', full }
}

const layerTagType = (layer) => ({
  ODS: 'primary',
  DICT: 'info',
  DIM: 'warning',
  DWD: 'success',
  DWS: 'danger',
  ADS: '',
}[layer] || 'info')

const addTaskNode = (t, x, y) => {
  const id = `${t.type}_${t.ref_id}_${Date.now() % 10000}`
  current.nodes.push({ id, type: t.type, ref_id: t.ref_id, label: t.label, x: Math.max(16, Math.round(x)), y: Math.max(16, Math.round(y)) })
}

const addEdge = (sourceId, targetId) => {
  if (!sourceId || !targetId || sourceId === targetId) return
  if (current.edges.some(e => e.source === sourceId && e.target === targetId)) return
  current.edges.push({ source: sourceId, target: targetId })
}

const startDragLink = (e, n) => {
  if (e.button !== 0 || !stageRef.value) return
  const p = portOutOf(n.id)
  dragLink.active = true
  dragLink.sourceId = n.id
  dragLink.x1 = p.x
  dragLink.y1 = p.y
  dragLink.x2 = p.x
  dragLink.y2 = p.y
}

const finishDragLink = (n) => {
  if (dragLink.active && dragLink.sourceId && dragLink.sourceId !== n.id) {
    addEdge(dragLink.sourceId, n.id)
  }
  onStageMouseUp()
}

const onDragTask = (e, t) => {
  e.dataTransfer.setData('application/json', JSON.stringify(t))
}

const onDropTask = (e) => {
  isDragOver.value = false
  const raw = e.dataTransfer.getData('application/json')
  if (!raw || !stageRef.value) return
  const t = JSON.parse(raw)
  const rect = stageRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  addTaskNode(t, wx - 80, wy - 30)
}

const startMove = (e, n) => {
  if (e.button !== 0) return
  const rect = stageRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  movingNode.value = n
  moveOffset = { x: wx - n.x, y: wy - n.y }
}

const onStageMove = (e) => {
  if (dragLink.active && stageRef.value) {
    const rect = stageRef.value.getBoundingClientRect()
    dragLink.x2 = (e.clientX - rect.left - viewport.x) / viewport.scale
    dragLink.y2 = (e.clientY - rect.top - viewport.y) / viewport.scale
    return
  }
  if (movingNode.value) {
    const rect = stageRef.value.getBoundingClientRect()
    const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
    const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
    movingNode.value.x = Math.max(8, Math.round(wx - moveOffset.x))
    movingNode.value.y = Math.max(8, Math.round(wy - moveOffset.y))
    return
  }
  if (isPanning.value) {
    viewport.x = panStart.vx + (e.clientX - panStart.mx)
    viewport.y = panStart.vy + (e.clientY - panStart.my)
  }
}

const onNodeClick = (n) => {
  if (linkFrom.value && linkFrom.value !== n.id) {
    addEdge(linkFrom.value, n.id)
    linkFrom.value = null
  }
}

const removeNode = (id) => {
  current.nodes = current.nodes.filter(n => n.id !== id)
  current.edges = current.edges.filter(e => e.source !== id && e.target !== id)
}

const portOutOf = (id) => {
  const n = current.nodes.find(x => x.id === id)
  return n ? { x: n.x + NODE_W, y: n.y + NODE_H / 2 } : { x: 0, y: 0 }
}

const portInOf = (id) => {
  const n = current.nodes.find(x => x.id === id)
  return n ? { x: n.x, y: n.y + NODE_H / 2 } : { x: 0, y: 0 }
}

const bezierPath = (x1, y1, x2, y2) => {
  const dx = Math.max(48, Math.abs(x2 - x1) * 0.45)
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
}

const edgePath = (srcId, dstId) => {
  const a = portOutOf(srcId)
  const b = portInOf(dstId)
  return bezierPath(a.x, a.y, b.x, b.y)
}

/** 与后端 data_dag_service.auto_layout_nodes 同算法（左→右分层 + 重心排序） */
const autoLayoutNodesLocal = (nodes, edges) => {
  if (!nodes?.length) return []
  const out = nodes.map(n => ({ ...n }))
  const nmap = Object.fromEntries(out.filter(n => n.id).map(n => [n.id, n]))
  const ids = Object.keys(nmap)
  if (!ids.length) return out

  const preds = Object.fromEntries(ids.map(id => [id, []]))
  const succs = Object.fromEntries(ids.map(id => [id, []]))
  for (const e of edges || []) {
    const s = e.source
    const t = e.target
    if (nmap[s] && nmap[t] && s !== t) {
      preds[t].push(s)
      succs[s].push(t)
    }
  }

  const layerHint = (n) => {
    const label = (n.label || '').toUpperCase()
    const keys = ['ODS', 'DICT', 'DIM', 'DWD', 'DWS', 'ADS']
    for (let i = 0; i < keys.length; i++) if (label.includes(keys[i])) return i
    return (n.type || '') === 'sync' ? 0 : 3
  }

  const indeg = Object.fromEntries(ids.map(id => [id, preds[id].length]))
  const order = []
  const q = ids.filter(id => indeg[id] === 0)
  while (q.length) {
    const cur = q.shift()
    order.push(cur)
    for (const nxt of succs[cur]) {
      indeg[nxt] -= 1
      if (indeg[nxt] === 0) q.push(nxt)
    }
  }
  for (const id of ids) if (!order.includes(id)) order.push(id)

  const rank = Object.fromEntries(ids.map(id => [id, 0]))
  for (const id of order) {
    rank[id] = preds[id].length ? Math.max(...preds[id].map(p => rank[p])) + 1 : 0
  }
  const maxRank = Math.max(0, ...Object.values(rank))
  const layers = Array.from({ length: maxRank + 1 }, () => [])
  for (const id of order) layers[rank[id]].push(id)
  for (let i = 0; i < layers.length; i++) {
    layers[i].sort((a, b) => {
      const ha = layerHint(nmap[a]) - layerHint(nmap[b])
      if (ha) return ha
      return String(nmap[a].label || '').localeCompare(String(nmap[b].label || '')) || a.localeCompare(b)
    })
  }

  const bary = (nids, refPos, neighbors) => nids
    .map((id, idx) => {
      const refs = neighbors[id].filter(p => p in refPos).map(p => refPos[p])
      const score = refs.length ? refs.reduce((s, v) => s + v, 0) / refs.length : (refPos[id] ?? idx)
      return { score, hint: layerHint(nmap[id]), label: nmap[id].label || '', id }
    })
    .sort((a, b) => a.score - b.score || a.hint - b.hint || a.label.localeCompare(b.label) || a.id.localeCompare(b.id))
    .map(x => x.id)

  for (let pass = 0; pass < 4; pass++) {
    for (let r = 1; r < layers.length; r++) {
      const pos = Object.fromEntries(layers[r - 1].map((id, i) => [id, i]))
      layers[r] = bary(layers[r], pos, preds)
    }
    for (let r = layers.length - 2; r >= 0; r--) {
      const pos = Object.fromEntries(layers[r + 1].map((id, i) => [id, i]))
      layers[r] = bary(layers[r], pos, succs)
    }
  }

  const hGap = 96
  const vGap = 40
  const marginX = 40
  const marginY = 40
  const colW = NODE_W + hGap
  const rowH = NODE_H + vGap
  const maxRows = Math.max(1, ...layers.map(L => L.length))
  const totalH = maxRows * rowH - vGap
  layers.forEach((layer, r) => {
    const layerH = layer.length ? layer.length * rowH - vGap : 0
    const y0 = marginY + Math.max(0, Math.floor((totalH - layerH) / 2))
    layer.forEach((id, i) => {
      nmap[id].x = marginX + r * colW
      nmap[id].y = y0 + i * rowH
    })
  })
  return out
}

const applyLayoutResult = (laid) => {
  const pos = new Map((laid || []).map(n => [n.id, n]))
  current.nodes = current.nodes.map(n => {
    const p = pos.get(n.id)
    return p ? { ...n, x: p.x, y: p.y } : n
  })
  resetViewport()
}

const onAutoLayout = async () => {
  if (!current.nodes.length) return ElMessage.warning('画布上还没有节点')
  layouting.value = true
  try {
    try {
      const res = await layoutDataDag({ nodes: current.nodes, edges: current.edges })
      const laid = res.data?.nodes || []
      if (!laid.length) throw new Error('empty')
      applyLayoutResult(laid)
    } catch {
      // 后端未热加载 /layout 时本地同算法兜底
      applyLayoutResult(autoLayoutNodesLocal(current.nodes, current.edges))
    }
    ElMessage.success('已自动美化排列（未保存，可点「保存编排」落库）')
  } catch (e) {
    ElMessage.error(e?.message || '自动美化失败')
  } finally {
    layouting.value = false
  }
}

const onSave = async () => {
  if (!current.name.trim()) return ElMessage.warning('请先填写 DAG 名称')
  const res = await saveDataDag({ ...current }, current.id)
  await loadAll()
  await selectDag(res.data)
  ElMessage.success('已保存数据开发 DAG')
}

const onRun = async () => {
  if (!current.id) return
  running.value = true
  try {
    const res = await runDataDag(current.id)
    if (res.data?.status === 'SUCCESS') {
      ElMessage.success(`DAG 执行成功，耗时 ${res.data.elapsed_ms} ms`)
    } else {
      ElMessage.error(res.data?.error_msg || 'DAG 执行失败')
    }
    await loadAll()
    await loadRuns(current.id)
  } finally {
    running.value = false
  }
}

const onPushDs = async () => {
  if (!current.id) return
  pushing.value = true
  try {
    const res = await pushDataDagToDs(current.id)
    current.ds_project_code = res.data?.project_code || ''
    current.ds_process_code = res.data?.process_code || ''
    const smsg = res.data?.schedule_msg ? `，${res.data.schedule_msg}` : ''
    ElMessage.success(`已推送并上线至 DolphinScheduler (工作流 ${current.ds_process_code}${smsg})`)
    await Promise.all([loadAll(), loadDsState()])
  } finally {
    pushing.value = false
  }
}

const onOfflineDs = async (withdraw = false) => {
  if (!current.id) return
  const tip = withdraw
    ? '将停止 DolphinScheduler 中正在运行的实例、下线定时与工作流，并删除 DS 上的工作流定义（本地 DAG 保留），确认彻底撤回？'
    : '将停止 DolphinScheduler 中正在运行的实例，并下线定时与工作流（保留 DS 定义，后续可重新推送上线），确认执行？'
  await ElMessageBox.confirm(tip, withdraw ? '撤回 DolphinScheduler 工作流' : '停止并下线', { type: 'warning' })
  offlining.value = true
  try {
    const res = await offlineDataDagFromDs(current.id, { withdraw })
    const stopped = (res.data?.stopped_instance_ids || []).length
    const stopHint = stopped ? `（已停止 ${stopped} 个运行中实例）` : ''
    ElMessage.success((withdraw ? '已从 DolphinScheduler 彻底撤回' : '已下线 DolphinScheduler 定时与工作流') + stopHint)
    current.schedule_enabled = false
    if (withdraw) {
      current.ds_process_code = ''
      current.scheduler_engine = 'local'
    }
    await Promise.all([loadAll(), loadDsState()])
  } finally {
    offlining.value = false
  }
}

// ---- 定时调度配置弹窗 ----
const schedDlg = reactive({
  visible: false,
  saving: false,
  enabled: false,
  mode: 'daily',
  hour: 2,
  minute: 0,
  weekday: 'MON',
  dayOfMonth: 1,
  cron: '0 0 2 * * ? *',
})

const rebuildCronFromPreset = () => {
  const m = Number(schedDlg.minute) || 0
  const h = Number(schedDlg.hour) || 0
  if (schedDlg.mode === 'daily') {
    schedDlg.cron = `0 ${m} ${h} * * ? *`
  } else if (schedDlg.mode === 'hourly') {
    schedDlg.cron = `0 ${m} * * * ? *`
  } else if (schedDlg.mode === 'weekly') {
    schedDlg.cron = `0 ${m} ${h} ? * ${schedDlg.weekday || 'MON'} *`
  } else if (schedDlg.mode === 'monthly') {
    schedDlg.cron = `0 ${m} ${h} ${Number(schedDlg.dayOfMonth) || 1} * ? *`
  }
}

const openSchedDialog = () => {
  schedDlg.enabled = !!current.schedule_enabled
  const raw = (current.schedule_cron || '').trim()
  schedDlg.cron = raw || '0 0 2 * * ? *'
  // 简单识别常见每天 Cron: 0 <min> <hour> * * ? [*]
  const dailyMatch = raw.match(/^0\s+(\d+)\s+(\d+)\s+\*\s+\*\s+\?(?:\s+\*)?$/)
  const hourlyMatch = raw.match(/^0\s+(\d+)\s+\*\s+\*\s+\*\s+\?(?:\s+\*)?$/)
  if (!raw || dailyMatch) {
    schedDlg.mode = 'daily'
    schedDlg.minute = dailyMatch ? Number(dailyMatch[1]) : 0
    schedDlg.hour = dailyMatch ? Number(dailyMatch[2]) : 2
  } else if (hourlyMatch) {
    schedDlg.mode = 'hourly'
    schedDlg.minute = Number(hourlyMatch[1])
  } else {
    schedDlg.mode = 'custom'
  }
  schedDlg.visible = true
}

const onApplySchedule = async (pushToDs = false) => {
  if (schedDlg.enabled && !schedDlg.cron.trim()) {
    return ElMessage.warning('请填写 Cron 表达式')
  }
  if (!current.name.trim()) {
    return ElMessage.warning('请先填写 DAG 名称')
  }
  schedDlg.saving = true
  try {
    current.schedule_enabled = schedDlg.enabled
    current.schedule_cron = schedDlg.enabled ? schedDlg.cron.trim() : current.schedule_cron
    const saved = await saveDataDag({ ...current }, current.id)
    await selectDag(saved.data)
    if (pushToDs) {
      const res = await pushDataDagToDs(current.id)
      current.ds_project_code = res.data?.project_code || ''
      current.ds_process_code = res.data?.process_code || ''
      const smsg = res.data?.schedule_msg ? `，${res.data.schedule_msg}` : ''
      ElMessage.success(`定时已保存并推送至 DolphinScheduler (工作流 ${current.ds_process_code}${smsg})`)
    } else {
      ElMessage.success('定时配置已保存')
    }
    await loadAll()
    schedDlg.visible = false
  } finally {
    schedDlg.saving = false
  }
}

const onDelete = async () => {
  if (!current.id) return
  await ElMessageBox.confirm(`确认删除数据开发 DAG「${current.name}」？`, '删除确认', { type: 'warning' })
  await deleteDataDag(current.id)
  editingDag.value = false
  ElMessage.success('已删除')
  await loadAll()
}

const onDeleteByItem = async (d) => {
  await ElMessageBox.confirm(`确认删除数据开发 DAG「${d.name}」？`, '删除确认', { type: 'warning' })
  await deleteDataDag(d.id)
  ElMessage.success('已删除')
  await loadAll()
}

onMounted(async () => {
  window.addEventListener('mouseup', onStageMouseUp)
  await loadAll()
})

onBeforeUnmount(() => {
  window.removeEventListener('mouseup', onStageMouseUp)
})
</script>

<style scoped>
.ddag-page { display: flex; flex-direction: column; gap: 12px; min-height: calc(100vh - 96px); }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; font-size: 13px; color: var(--muted); }
.head-ops { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.filter-count { font-size: 12px; color: #64748b; margin-left: auto; }
.dag-empty {
  background: #fff; border: 1px dashed #cbd5e1; border-radius: 12px; padding: 52px 24px;
  text-align: center; display: flex; flex-direction: column; align-items: center; gap: 10px;
}
.dag-empty-title { font-size: 16px; font-weight: 600; color: #0f172a; }
.dag-empty-sub { font-size: 13px; color: #64748b; }
.dag-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 14px; }
.dag-card {
  background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px;
  cursor: pointer; transition: all .18s ease; display: flex; flex-direction: column; gap: 10px;
}
.dag-card:hover { border-color: #3b82f6; box-shadow: 0 6px 18px rgba(37, 99, 235, 0.08); transform: translateY(-1px); }
.dag-card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.dag-card-tags { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.dag-card-title { font-size: 15px; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dag-card-meta {
  display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #475569;
  background: #f8fafc; border-radius: 8px; padding: 8px 10px;
}
.dag-card-foot { display: flex; justify-content: space-between; align-items: center; padding-top: 8px; border-top: 1px solid #f1f5f9; }
.dag-card-ops { display: flex; gap: 4px; }
.dag-crumb { display: flex; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.cat-scroll { flex: 1; overflow-y: auto; padding-right: 2px; }

.ddag-shell { flex: 1; min-height: 620px; display: grid; grid-template-columns: 270px minmax(0, 1fr); gap: 12px; }
.left-col { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.box { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px; }
.box-title { font-size: 13px; font-weight: 700; margin-bottom: 8px; }
.box-title-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.cat-section-head {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 12px; font-weight: 700; color: #334155;
  padding: 4px 2px 6px; border-bottom: 1px solid #f1f5f9; margin-bottom: 8px;
}
.cat-cnt { font-size: 11px; font-weight: 400; color: #94a3b8; }
.group-card {
  padding: 10px 11px; margin-bottom: 8px; border: 1px solid #e2e8f0; border-left: 4px solid #059669;
  border-radius: 8px; background: #fff; cursor: pointer; transition: all .15s ease;
}
.group-card.sync { border-left-color: #2563eb; }
.group-card:hover { border-color: #3b82f6; background: #f8fafc; box-shadow: 0 3px 10px rgba(37, 99, 235, 0.08); }
.gc-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 6px; }
.gc-name { font-size: 13px; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gc-foot { display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: #64748b; }
.gc-arrow { color: #2563eb; font-weight: 600; }
.drill-head {
  display: flex; flex-direction: column; gap: 6px;
  padding: 8px 10px; margin-bottom: 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;
}
.drill-title { display: flex; align-items: center; gap: 6px; font-size: 13px; color: #0f172a; }
.drill-title strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.folder-block { margin-bottom: 10px; }
.folder-sub { font-size: 11px; font-weight: 600; color: #475569; margin: 0 0 6px 2px; }
.cat-item-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.cat-pill {
  flex-shrink: 0; font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 4px;
  background: #e2e8f0; color: #334155;
}
.cat-pill.hive { background: #fef3c7; color: #b45309; }
.cat-pill.doris { background: #d1fae5; color: #047857; }
.cat-pill.mysql { background: #dbeafe; color: #1d4ed8; }
.cat-pill.sync { background: #dbeafe; color: #1d4ed8; }
.dag-list { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow: auto; }
.dag-item { padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; background: #fff; }
.dag-item.active { border-color: #1d6fd8; background: #eff6ff; }
.di-name { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.di-sub { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--muted); }
.cat-sub { font-size: 11px; font-weight: 700; color: #64748b; margin-bottom: 6px; }
.cat-item { padding: 7px 9px; margin-bottom: 6px; border: 1px solid #e2e8f0; border-left: 3px solid #2563eb; border-radius: 7px; background: #fff; cursor: grab; font-size: 12px; }
.cat-item.dev { border-left-color: #059669; }
.cat-item strong {
  display: block; font-size: 12px; line-height: 1.35; color: #0f172a;
  word-break: break-word; overflow-wrap: anywhere;
}
.cat-item-top strong { flex: 1; min-width: 0; }
.cat-meta { margin-top: 3px; font-size: 11px; color: #64748b; line-height: 1.35; word-break: break-word; }
.cat-meta { font-size: 11px; color: #64748b; margin-top: 2px; }
.right-col { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.name-label { font-size: 12px; font-weight: 600; color: #334155; white-space: nowrap; }
.name-label em { color: #dc2626; font-style: normal; margin-left: 2px; }
.ds-bar {
  font-size: 12px; padding: 8px 10px; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 6px; color: #065f46;
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
}
.ds-bar-left { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ds-bar-ops { display: flex; align-items: center; gap: 6px; }
.dag-stage { flex: 1; position: relative; border: 1px dashed #cbd5e1; border-radius: 8px; background: radial-gradient(#e2e8f0 1px, transparent 1px) 0 0 / 18px 18px #fff; min-height: 260px; overflow: hidden; cursor: grab; user-select: none; transition: border-color 0.15s, background-color 0.15s; }
.dag-stage.panning { cursor: grabbing; }
.dag-stage.drag-over { border-color: #1d6fd8; background-color: #eff6ff; }
.zoom-bar { position: absolute; top: 8px; right: 10px; z-index: 20; display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.92); border: 1px solid #cbd5e1; border-radius: 6px; padding: 3px 6px; }
.z-btn { border: none; background: #f1f5f9; color: #334155; font-size: 12px; padding: 2px 7px; border-radius: 4px; cursor: pointer; }
.z-btn:hover { background: #e2e8f0; }
.z-pct { font-size: 12px; color: #334155; min-width: 40px; text-align: center; }
.dag-viewport { position: absolute; top: 0; left: 0; width: 3200px; height: 2400px; transform-origin: 0 0; }
.stage-empty { position: absolute; inset: 0; display: grid; place-items: center; color: #94a3b8; font-size: 13px; pointer-events: none; padding: 20px; text-align: center; }
.edge-svg { position: absolute; top: 0; left: 0; pointer-events: none; }
.edge-group { cursor: pointer; pointer-events: stroke; }
.edge-hit { stroke: transparent; stroke-width: 14; }
.edge-line { stroke: #475569; stroke-width: 2; transition: stroke 0.12s, stroke-width 0.12s; }
.edge-group:hover .edge-line { stroke: #dc2626; stroke-width: 2.6; }
.edge-draft { stroke: #2563eb; stroke-width: 2; stroke-dasharray: 5 4; pointer-events: none; }
.dag-node { position: absolute; width: 228px; min-height: 96px; background: #fff; border: 1px solid #cbd5e1; border-top: 3px solid #2563eb; border-radius: 8px; padding: 8px 10px; cursor: move; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06); user-select: none; }
.dag-node.dev { border-top-color: #059669; }
.dag-node.linking { border-color: #f59e0b; box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.25); }
.dag-node.link-target:hover { border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.22); }
.port { position: absolute; top: 50%; width: 12px; height: 12px; margin-top: -6px; border-radius: 50%; background: #fff; border: 2px solid #64748b; transition: transform 0.12s, border-color 0.12s, background-color 0.12s; z-index: 5; }
.port-in { left: -7px; cursor: crosshair; }
.port-out { right: -7px; cursor: crosshair; border-color: #2563eb; }
.port-out:hover, .dag-node.link-target:hover .port-in { transform: scale(1.28); background: #2563eb; border-color: #2563eb; }
.dn-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 6px; margin-bottom: 6px; }
.dn-tags { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
.dn-ops { display: flex; gap: 4px; flex-shrink: 0; }
.dn-btn { border: none; background: #f1f5f9; color: #475569; font-size: 10px; padding: 1px 6px; border-radius: 4px; cursor: pointer; }
.dn-btn.danger:hover { background: #fee2e2; color: #dc2626; }
.dn-title {
  font-size: 12px; font-weight: 650; color: #0f172a; line-height: 1.35;
  word-break: break-word; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden;
}
.dn-sub {
  font-size: 10px; color: #64748b; margin-top: 4px; line-height: 1.3;
  word-break: break-all; overflow: hidden; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
}
.layer-inline {
  display: inline-block; margin-right: 4px; padding: 0 5px; border-radius: 4px;
  background: #eff6ff; color: #1d4ed8; font-size: 10px; font-weight: 600;
}
.runs-panel { flex: none; }
.state-chips { display: flex; flex-wrap: wrap; gap: 4px; }
.muted { font-size: 12px; color: var(--muted); }
</style>
