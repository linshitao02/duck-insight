<template>
  <div class="dev-page">
    <div class="page-head">
      <div>
        <h2>数据开发任务</h2>
        <p>
          先创建开发大类并绑定数据源（MySQL / Hive / Doris），再在大类下通过目录树管理画布拖拽与 SQL 脚本任务，支持试跑预览、正式落表与 DAG 编排。
        </p>
      </div>
      <div class="head-ops">
        <el-button size="small" @click="openWsDialog()">+ 新建开发大类</el-button>
        <el-button size="small" :disabled="!activeWsId" @click="openFolderDialog(null)">+ 新建目录</el-button>
        <el-button type="primary" size="small" :disabled="!activeWsId" @click="newTask('canvas', null)">+ 新建画布任务</el-button>
        <el-button size="small" :disabled="!activeWsId" @click="newTask('sql', null)">+ 新建 SQL 脚本</el-button>
      </div>
    </div>

    <div class="dev-shell">
      <!-- 左侧：开发大类 + 二级目录与任务树（可独立滚动） -->
      <aside class="left-sidebar">
        <!-- 1. 开发大类列表 -->
        <div class="ws-section">
          <div class="sec-head">
            <span>开发大类（{{ workspaces.length }}）</span>
            <el-button link type="primary" size="small" @click="openWsDialog()">+ 大类</el-button>
          </div>
          <div class="ws-list">
            <div v-if="!workspaces.length" class="muted">请先新建开发大类并绑定数据源</div>
            <div
              v-for="ws in workspaces"
              :key="ws.id"
              class="ws-item"
              :class="{ active: activeWsId === ws.id }"
              @click="selectWorkspace(ws)"
            >
              <div class="ws-top">
                <el-tag size="small" :type="engineTag(ws.engine)" effect="dark">{{ (ws.engine || 'doris').toUpperCase() }}</el-tag>
                <strong class="ws-name" :title="ws.name">{{ ws.name }}</strong>
                <div class="ws-ops" @click.stop>
                  <button class="mini-btn" title="编辑大类" @click="openWsDialog(ws)">✎</button>
                  <button class="mini-btn danger" title="删除大类" @click="onDeleteWs(ws)">×</button>
                </div>
              </div>
              <div class="ws-sub">
                <span>{{ ws.source_name }} · {{ ws.database_name || '默认库' }}</span>
                <span>{{ ws.task_count || 0 }} 任务</span>
              </div>
            </div>
          </div>
        </div>

        <!-- 2. 当前大类下的目录树 + 任务列表 -->
        <div class="tree-section">
          <div class="sec-head">
            <span>{{ activeWs ? `${activeWs.name} · 目录与任务` : '目录与任务' }}</span>
            <el-button v-if="activeWsId" link type="primary" size="small" @click="openFolderDialog(null)">+ 目录</el-button>
          </div>
          <div class="tree-scroll">
            <div v-if="!activeWsId" class="muted">请先在上方选择一个开发大类</div>
            <template v-else>
              <!-- 递归目录节点（支持一级与二级目录） -->
              <template v-for="folder in rootFolders" :key="'f-' + folder.id">
                <div class="folder-row" @click="toggleFolder(folder.id)">
                  <span class="caret">{{ collapsedFolders[folder.id] ? '▸' : '▾' }}</span>
                  <span class="f-icon">📁</span>
                  <span class="f-name" :title="folder.name">{{ folder.name }}</span>
                  <div class="row-ops" @click.stop>
                    <button class="mini-btn" title="新建子目录" @click="openFolderDialog(folder.id)">+📁</button>
                    <button class="mini-btn" title="在此目录下新建 SQL" @click="newTask('sql', folder.id)">+SQL</button>
                    <button class="mini-btn" title="重命名" @click="openFolderDialog(folder.parent_id, folder)">✎</button>
                    <button class="mini-btn danger" title="删除目录" @click="onDeleteFolder(folder)">×</button>
                  </div>
                </div>
                <div v-show="!collapsedFolders[folder.id]" class="folder-children">
                  <!-- 二级子目录 -->
                  <template v-for="sub in childFoldersOf(folder.id)" :key="'sf-' + sub.id">
                    <div class="folder-row sub" @click="toggleFolder(sub.id)">
                      <span class="caret">{{ collapsedFolders[sub.id] ? '▸' : '▾' }}</span>
                      <span class="f-icon">📂</span>
                      <span class="f-name" :title="sub.name">{{ sub.name }}</span>
                      <div class="row-ops" @click.stop>
                        <button class="mini-btn" title="在此目录下新建 SQL" @click="newTask('sql', sub.id)">+SQL</button>
                        <button class="mini-btn" title="重命名" @click="openFolderDialog(sub.parent_id, sub)">✎</button>
                        <button class="mini-btn danger" title="删除目录" @click="onDeleteFolder(sub)">×</button>
                      </div>
                    </div>
                    <div v-show="!collapsedFolders[sub.id]" class="folder-children">
                      <div
                        v-for="t in tasksInFolder(sub.id)"
                        :key="'t-' + t.id"
                        class="task-row"
                        :class="{ active: current.id === t.id }"
                        @click="selectTask(t)"
                      >
                        <span class="t-badge" :class="t.edit_mode">{{ t.edit_mode === 'canvas' ? '画布' : 'SQL' }}</span>
                        <span class="t-name" :title="t.name">{{ t.name }}</span>
                        <el-tag size="small" :type="statusTag(t.last_status)">{{ t.last_status || 'IDLE' }}</el-tag>
                      </div>
                    </div>
                  </template>
                  <!-- 一级目录下的任务 -->
                  <div
                    v-for="t in tasksInFolder(folder.id)"
                    :key="'t-' + t.id"
                    class="task-row"
                    :class="{ active: current.id === t.id }"
                    @click="selectTask(t)"
                  >
                    <span class="t-badge" :class="t.edit_mode">{{ t.edit_mode === 'canvas' ? '画布' : 'SQL' }}</span>
                    <span class="t-name" :title="t.name">{{ t.name }}</span>
                    <el-tag size="small" :type="statusTag(t.last_status)">{{ t.last_status || 'IDLE' }}</el-tag>
                  </div>
                </div>
              </template>

              <!-- 直接放在大类根目录下的任务（不放在任何目录下） -->
              <div v-if="rootTasks.length" class="root-tasks-label">未归类任务（直接位于大类下）</div>
              <div
                v-for="t in rootTasks"
                :key="'rt-' + t.id"
                class="task-row root"
                :class="{ active: current.id === t.id }"
                @click="selectTask(t)"
              >
                <span class="t-badge" :class="t.edit_mode">{{ t.edit_mode === 'canvas' ? '画布' : 'SQL' }}</span>
                <span class="t-name" :title="t.name">{{ t.name }}</span>
                <el-tag size="small" :type="statusTag(t.last_status)">{{ t.last_status || 'IDLE' }}</el-tag>
              </div>

              <div v-if="!folders.length && !tasks.length" class="muted" style="margin-top:8px">
                当前大类暂无目录或任务，点击右上角新建
              </div>
            </template>
          </div>
        </div>
      </aside>

      <!-- 右侧编辑器 -->
      <section class="editor-panel">
        <div class="editor-bar">
          <el-tag v-if="activeWs" size="small" :type="engineTag(activeWs.engine)" effect="plain">
            {{ (activeWs.engine || 'doris').toUpperCase() }} · {{ activeWs.database_name || '默认库' }}
          </el-tag>
          <el-input v-model="current.name" size="small" placeholder="任务名称（如：订单明细汇总）" style="width:190px" />
          <el-select v-model="current.folder_id" size="small" clearable placeholder="所属目录（根目录）" style="width:150px">
            <el-option :value="null" label="（大类根目录）" />
            <el-option v-for="f in flatFolderOptions" :key="f.id" :label="f.label" :value="f.id" />
          </el-select>
          <el-input v-model="current.target_table" size="small" placeholder="目标落表名（可选）" style="width:170px" />
          <el-radio-group v-model="current.edit_mode" size="small">
            <el-radio-button value="canvas">画布拖拽</el-radio-button>
            <el-radio-button value="sql">SQL 脚本</el-radio-button>
          </el-radio-group>
          <div style="flex:1" />
          <el-button v-if="current.edit_mode === 'canvas'" size="small" @click="onCompile">编译 SQL</el-button>
          <el-button size="small" type="primary" :disabled="!activeWsId" @click="onSave">保存</el-button>
          <el-button v-if="current.id" size="small" :loading="running" @click="onRun(true)">试跑预览</el-button>
          <el-button v-if="current.id" size="small" type="success" :loading="running" @click="onRun(false)">执行落表</el-button>
          <el-button v-if="current.id" size="small" type="danger" plain @click="onDelete">删除</el-button>
        </div>

        <!-- 模式 1：画布组件拖拽（支持滚轮缩放 + 左键拖拽画布平移） -->
        <div v-if="current.edit_mode === 'canvas'" class="canvas-workspace">
          <!-- 算子组件库（9 大 ETL 算子，可滚动） -->
          <div class="palette">
            <div class="pal-title">算子组件库（{{ OPERATORS.length }}）</div>
            <div class="pal-list">
              <div
                v-for="op in OPERATORS"
                :key="op.type"
                class="pal-item"
                draggable="true"
                @dragstart="onPaletteDragStart($event, op)"
              >
                <span class="op-dot" :style="{ background: op.color }" />
                <div>
                  <strong>{{ op.label }}</strong>
                  <div class="op-desc">{{ op.desc }}</div>
                </div>
              </div>
            </div>
            <div class="pal-hint">滚轮缩放画布 · 空白处按住左键拖动画布 · 拖入算子后点「连线」串联</div>
          </div>

          <!-- 画布区 -->
          <div
            ref="canvasRef"
            class="canvas-stage"
            :class="{ 'drag-over': isDragOver, panning: isPanning }"
            @dragover.prevent="isDragOver = true"
            @dragleave="isDragOver = false"
            @drop="onCanvasDrop"
            @wheel.prevent="onCanvasWheel"
            @mousedown="onStageMouseDown"
            @mousemove="onStageMouseMove"
            @mouseup="onStageMouseUp"
            @mouseleave="onStageMouseUp"
          >
            <!-- 缩放工具条 -->
            <div class="zoom-bar" @mousedown.stop>
              <button class="z-btn" title="缩小" @click="adjustZoom(-0.15)">−</button>
              <span class="z-pct">{{ Math.round(viewport.scale * 100) }}%</span>
              <button class="z-btn" title="放大" @click="adjustZoom(0.15)">+</button>
              <button class="z-btn" title="重置视图" @click="resetViewport">重置</button>
            </div>

            <!-- 视口变换层：SVG 连线与节点统一缩放平移 -->
            <div
              class="canvas-viewport"
              :style="{ transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.scale})` }"
            >
              <svg class="edge-svg" width="3200" height="2400">
                <defs>
                  <marker id="dev-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L8,3 z" fill="#64748b" />
                  </marker>
                </defs>
                <g v-for="(e, idx) in current.canvas.edges" :key="idx" @click.stop="removeEdge(idx)" style="cursor:pointer">
                  <line
                    :x1="nodeCenter(e.source).x"
                    :y1="nodeCenter(e.source).y"
                    :x2="nodeCenter(e.target).x"
                    :y2="nodeCenter(e.target).y"
                    stroke="#64748b"
                    stroke-width="2"
                    marker-end="url(#dev-arrow)"
                  />
                </g>
              </svg>

              <div
                v-for="n in current.canvas.nodes"
                :key="n.id"
                class="canvas-node"
                :class="{ selected: selectedNode?.id === n.id, linking: linkFromId === n.id }"
                :style="{ left: n.x + 'px', top: n.y + 'px', borderTopColor: opColor(n.type) }"
                @mousedown.stop="startMoveNode($event, n)"
                @click.stop="onNodeClick(n)"
              >
                <div class="cn-head">
                  <span class="cn-type">{{ opLabel(n.type) }}</span>
                  <div class="cn-ops">
                    <button class="cn-btn" title="连线到下一节点" @click.stop="toggleLink(n.id)">连线</button>
                    <button class="cn-btn danger" title="删除节点" @click.stop="removeNode(n.id)">×</button>
                  </div>
                </div>
                <div class="cn-body">{{ nodeSummary(n) }}</div>
              </div>
            </div>
          </div>

          <!-- 右侧节点属性配置 -->
          <div class="prop-panel">
            <div class="pal-title">算子属性</div>
            <div v-if="!selectedNode" class="muted">点击画布中的算子节点进行配置</div>
            <el-form v-else label-position="top" size="small">
              <el-form-item label="算子类型">
                <el-tag>{{ opLabel(selectedNode.type) }}</el-tag>
              </el-form-item>

              <template v-if="selectedNode.type === 'source'">
                <el-form-item :label="`源表（${(activeWs?.engine || 'doris').toUpperCase()}）`">
                  <el-select v-model="selectedNode.config.table" filterable allow-create style="width:100%" @change="loadTableCols">
                    <el-option v-for="t in engineTables" :key="t.table_name" :label="t.table_name" :value="t.table_name" />
                  </el-select>
                </el-form-item>
                <div v-if="tableCols.length" class="col-chips">
                  <div class="chips-title">源表字段参考：</div>
                  <el-tag v-for="c in tableCols" :key="c.name" size="small" type="info" effect="plain" style="margin:2px">
                    {{ c.name }} ({{ c.data_type }})
                  </el-tag>
                </div>
              </template>

              <template v-else-if="selectedNode.type === 'filter'">
                <el-form-item label="过滤条件（WHERE）">
                  <el-input v-model="selectedNode.config.condition" type="textarea" :rows="3" placeholder="如：t0.status = 'paid' AND t0.pay_amount > 0" />
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'distinct'">
                <el-form-item label="去重列（逗号分隔，留空按全列去重）">
                  <el-input
                    :model-value="(selectedNode.config.columns || []).join(', ')"
                    placeholder="如：t0.order_id, t0.channel"
                    @update:model-value="v => selectedNode.config.columns = v.split(',').map(s => s.trim()).filter(Boolean)"
                  />
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'join'">
                <el-form-item label="关联表">
                  <el-select v-model="selectedNode.config.right_table" filterable allow-create style="width:100%">
                    <el-option v-for="t in engineTables" :key="t.table_name" :label="t.table_name" :value="t.table_name" />
                  </el-select>
                </el-form-item>
                <el-form-item label="JOIN 类型">
                  <el-select v-model="selectedNode.config.join_type" style="width:100%">
                    <el-option label="LEFT JOIN" value="LEFT" />
                    <el-option label="INNER JOIN" value="INNER" />
                    <el-option label="RIGHT JOIN" value="RIGHT" />
                    <el-option label="FULL JOIN" value="FULL" />
                  </el-select>
                </el-form-item>
                <el-form-item label="左表键 / 右表键">
                  <div style="display:flex;gap:6px">
                    <el-input v-model="selectedNode.config.left_col" placeholder="order_item_id" />
                    <el-input v-model="selectedNode.config.right_col" placeholder="order_item_id" />
                  </div>
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'select'">
                <el-form-item label="输出字段与表达式">
                  <div v-for="(f, i) in selectedNode.config.fields" :key="i" class="kv-row">
                    <el-input v-model="f.expr" placeholder="表达式如 t0.channel" />
                    <el-input v-model="f.alias" placeholder="别名" style="width:90px" />
                    <el-button link type="danger" @click="selectedNode.config.fields.splice(i, 1)">×</el-button>
                  </div>
                  <el-button size="small" text type="primary" @click="selectedNode.config.fields.push({ expr: '', alias: '' })">+ 添加字段</el-button>
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'agg'">
                <el-form-item label="分组维度（逗号分隔）">
                  <el-input
                    :model-value="(selectedNode.config.group_by || []).join(', ')"
                    placeholder="如：t0.channel"
                    @update:model-value="v => selectedNode.config.group_by = v.split(',').map(s => s.trim()).filter(Boolean)"
                  />
                </el-form-item>
                <el-form-item label="聚合指标">
                  <div v-for="(m, i) in selectedNode.config.metrics" :key="i" class="kv-row">
                    <el-select v-model="m.func" style="width:82px">
                      <el-option v-for="fn in ['SUM', 'COUNT', 'AVG', 'MAX', 'MIN', 'COUNT_DISTINCT']" :key="fn" :label="fn" :value="fn" />
                    </el-select>
                    <el-input v-model="m.field" placeholder="字段如 t0.pay_amount" />
                    <el-input v-model="m.alias" placeholder="别名" style="width:78px" />
                    <el-button link type="danger" @click="selectedNode.config.metrics.splice(i, 1)">×</el-button>
                  </div>
                  <el-button size="small" text type="primary" @click="selectedNode.config.metrics.push({ func: 'SUM', field: '', alias: '' })">+ 添加指标</el-button>
                </el-form-item>
                <el-form-item label="HAVING 过滤（可选）">
                  <el-input v-model="selectedNode.config.having" placeholder="如：COUNT(*) > 5" />
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'union'">
                <el-form-item label="合并方式">
                  <el-select v-model="selectedNode.config.union_type" style="width:100%">
                    <el-option label="UNION ALL（保留重复）" value="UNION ALL" />
                    <el-option label="UNION（自动去重）" value="UNION" />
                  </el-select>
                </el-form-item>
                <el-form-item label="合并表名">
                  <el-select v-model="selectedNode.config.table" filterable allow-create style="width:100%">
                    <el-option v-for="t in engineTables" :key="t.table_name" :label="t.table_name" :value="t.table_name" />
                  </el-select>
                </el-form-item>
                <el-form-item label="选择列（默认 *）">
                  <el-input v-model="selectedNode.config.columns" placeholder="* 或 col1, col2" />
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'sort'">
                <el-form-item label="排序表达式（ORDER BY）">
                  <el-input v-model="selectedNode.config.order_by" placeholder="如：total_amt DESC" />
                </el-form-item>
                <el-form-item label="TopN 条数限制（LIMIT）">
                  <el-input-number v-model="selectedNode.config.limit" :min="1" :max="100000" style="width:100%" />
                </el-form-item>
              </template>

              <template v-else-if="selectedNode.type === 'sink'">
                <el-form-item label="目标落表名">
                  <el-input v-model="selectedNode.config.table" placeholder="如：dws_channel_summary" @input="v => current.target_table = v" />
                </el-form-item>
                <el-form-item label="写入模式">
                  <el-select v-model="selectedNode.config.write_mode" style="width:100%">
                    <el-option label="覆盖重建（DROP + CTAS）" value="overwrite" />
                    <el-option label="创建/替换视图（VIEW）" value="view" />
                    <el-option label="追加写入（INSERT INTO）" value="insert" />
                  </el-select>
                </el-form-item>
              </template>
            </el-form>
          </div>
        </div>

        <!-- 模式 2：SQL 脚本 -->
        <div v-else class="sql-workspace">
          <div class="sql-head">
            <span>SQL 开发脚本（引擎：{{ (activeWs?.engine || 'doris').toUpperCase() }}，支持多语句分号分隔）</span>
            <div class="sql-tables-bar">
              <span class="muted">当前库表：</span>
              <el-tag
                v-for="t in engineTables.slice(0, 12)"
                :key="t.table_name"
                size="small"
                effect="plain"
                style="cursor:pointer"
                @click="insertTableName(t.table_name)"
              >
                {{ t.table_name }}
              </el-tag>
            </div>
          </div>
          <el-input
            v-model="current.sql_text"
            type="textarea"
            :rows="15"
            class="mono-input"
            placeholder="编写 SELECT 或 CREATE TABLE ... AS SELECT 语句..."
          />
        </div>

        <!-- 编译 SQL 预览 & 执行结果 -->
        <div v-if="compiledSql || lastRun" class="result-panel">
          <el-tabs v-model="resTab">
            <el-tab-pane v-if="compiledSql" label="编译生成 SQL" name="sql">
              <pre class="code-pre">{{ compiledSql }}</pre>
            </el-tab-pane>
            <el-tab-pane v-if="lastRun" :label="`运行结果（${lastRun.status} · ${lastRun.affected_rows || 0} 行 · ${lastRun.elapsed_ms || 0} ms）`" name="run">
              <el-alert v-if="lastRun.error_msg" :title="lastRun.error_msg" type="error" :closable="false" style="margin-bottom:8px" />
              <el-table v-if="lastRun.preview?.length" :data="lastRun.preview" size="small" border max-height="240">
                <el-table-column v-for="col in previewCols" :key="col" :prop="col" :label="col" min-width="120" show-overflow-tooltip />
              </el-table>
              <div v-else-if="lastRun.status === 'SUCCESS'" class="muted">执行成功（无结果集返回）</div>
            </el-tab-pane>
          </el-tabs>
        </div>
      </section>
    </div>

    <!-- 弹窗：新建 / 编辑开发大类 -->
    <el-dialog v-model="wsDlg.visible" :title="wsDlg.id ? '编辑开发大类' : '新建开发大类'" width="480px" destroy-on-close>
      <el-form :model="wsDlg.form" label-width="96px" size="small">
        <el-form-item label="大类名称" required>
          <el-input v-model="wsDlg.form.name" placeholder="如：Hive 离线数仓 / MySQL 业务分析" />
        </el-form-item>
        <el-form-item label="绑定数据源" required>
          <el-select v-model="wsDlg.form.source_id" style="width:100%" placeholder="选择数据源" @change="onWsSourceChange">
            <el-option :value="null" label="内置 Apache Doris (doris)" />
            <el-option
              v-for="s in devSources"
              :key="s.id"
              :label="`${s.name} (${s.engine})`"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="默认数据库">
          <el-select v-model="wsDlg.form.database_name" filterable allow-create style="width:100%" placeholder="选择或输入库名">
            <el-option v-for="db in wsDbOptions" :key="db" :label="db" :value="db" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="wsDlg.form.description" type="textarea" :rows="2" placeholder="可选，描述该大类的业务域或用途" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="wsDlg.visible = false">取消</el-button>
        <el-button size="small" type="primary" @click="onSaveWs">保存</el-button>
      </template>
    </el-dialog>

    <!-- 弹窗：新建 / 编辑目录 -->
    <el-dialog v-model="folderDlg.visible" :title="folderDlg.id ? '编辑目录' : '新建目录'" width="400px" destroy-on-close>
      <el-form :model="folderDlg.form" label-width="84px" size="small">
        <el-form-item label="目录名称" required>
          <el-input v-model="folderDlg.form.name" placeholder="如：订单主题 / 用户标签" />
        </el-form-item>
        <el-form-item label="上级目录">
          <el-select v-model="folderDlg.form.parent_id" clearable style="width:100%" placeholder="无（一级目录）">
            <el-option :value="null" label="无（一级目录）" />
            <el-option
              v-for="f in rootFolders.filter(x => x.id !== folderDlg.id)"
              :key="f.id"
              :label="f.name"
              :value="f.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="folderDlg.visible = false">取消</el-button>
        <el-button size="small" type="primary" @click="onSaveFolder">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listDataSources,
  listDevWorkspaces, saveDevWorkspace, deleteDevWorkspace,
  listDevFolders, saveDevFolder, deleteDevFolder,
  listDevDatabases, listDevTables, getDevTableColumns,
  compileDevCanvas, listDevTasks, saveDevTask, deleteDevTask, runDevTask,
} from '@/api'

// 9 大常用 ETL 算子（对齐 Taier / DataWorks）
const OPERATORS = [
  { type: 'source', label: '源表输入', desc: '读取当前大类数据源表', color: '#2563eb' },
  { type: 'filter', label: '条件过滤', desc: 'WHERE 条件筛选记录', color: '#f59e0b' },
  { type: 'select', label: '字段映射', desc: '列裁剪、表达式、重命名', color: '#0ea5e9' },
  { type: 'distinct', label: '数据去重', desc: 'SELECT DISTINCT 去重', color: '#14b8a6' },
  { type: 'join', label: '多表关联', desc: 'LEFT / INNER / FULL JOIN', color: '#8b5cf6' },
  { type: 'agg', label: '分组聚合', desc: 'GROUP BY / 汇总 / HAVING', color: '#10b981' },
  { type: 'union', label: '上下合并', desc: 'UNION / UNION ALL 合并', color: '#ec4899' },
  { type: 'sort', label: '排序 TopN', desc: 'ORDER BY 与 LIMIT', color: '#6366f1' },
  { type: 'sink', label: '目标落表', desc: '覆盖重建 / 追加 / 视图', color: '#dc2626' },
]

const opLabel = (t) => OPERATORS.find(o => o.type === t)?.label || t
const opColor = (t) => OPERATORS.find(o => o.type === t)?.color || '#3b82f6'
const engineTag = (e) => ({ hive: 'warning', mysql: 'primary', doris: 'success' }[(e || '').toLowerCase()] || 'info')
const statusTag = (s) => ({ SUCCESS: 'success', RUNNING: 'warning', FAILED: 'danger' }[s] || 'info')

const allSources = ref([])
const devSources = computed(() =>
  allSources.value.filter(s => ['mysql', 'mariadb', 'hive', 'doris'].includes((s.engine || '').toLowerCase()))
)

const workspaces = ref([])
const activeWsId = ref(null)
const activeWs = computed(() => workspaces.value.find(w => w.id === activeWsId.value) || null)

const folders = ref([])
const collapsedFolders = reactive({})
const tasks = ref([])
const engineTables = ref([])
const tableCols = ref([])

const rootFolders = computed(() => folders.value.filter(f => !f.parent_id))
const childFoldersOf = (pid) => folders.value.filter(f => f.parent_id === pid)
const tasksInFolder = (fid) => tasks.value.filter(t => t.folder_id === fid)
const rootTasks = computed(() => tasks.value.filter(t => !t.folder_id))
const flatFolderOptions = computed(() => {
  const out = []
  for (const rf of rootFolders.value) {
    out.push({ id: rf.id, label: `📁 ${rf.name}` })
    for (const sf of childFoldersOf(rf.id)) {
      out.push({ id: sf.id, label: `　└ 📂 ${sf.name}` })
    }
  }
  return out
})

const running = ref(false)
const compiledSql = ref('')
const lastRun = ref(null)
const resTab = ref('run')
const isDragOver = ref(false)
const selectedNode = ref(null)
const linkFromId = ref(null)
const canvasRef = ref(null)

// 画布缩放 + 左键平移视口状态
const viewport = reactive({ x: 0, y: 0, scale: 1 })
const isPanning = ref(false)
let panStart = { mx: 0, my: 0, vx: 0, vy: 0 }
let draggingNode = null
let dragOffset = { x: 0, y: 0 }

const current = reactive({
  id: null,
  workspace_id: null,
  folder_id: null,
  name: '',
  target_table: '',
  edit_mode: 'canvas',
  sql_text: '',
  canvas: { nodes: [], edges: [] },
})

const previewCols = computed(() => {
  const rows = lastRun.value?.preview || []
  return rows.length ? Object.keys(rows[0]) : []
})

// ---- 开发大类弹窗 ----
const wsDlg = reactive({
  visible: false,
  id: null,
  form: { name: '', source_id: null, database_name: '', description: '' },
})
const wsDbOptions = ref([])

const onWsSourceChange = async (sid) => {
  wsDbOptions.value = []
  try {
    const res = await listDevDatabases(sid ? { source_id: sid } : {})
    wsDbOptions.value = res.data || []
    if (!wsDlg.form.database_name && wsDbOptions.value.length) {
      wsDlg.form.database_name = wsDbOptions.value[0]
    }
  } catch (e) {
    wsDbOptions.value = []
  }
}

const openWsDialog = async (ws = null) => {
  wsDlg.id = ws?.id || null
  wsDlg.form = {
    name: ws?.name || '',
    source_id: ws ? (ws.source_id ?? null) : null,
    database_name: ws?.database_name || '',
    description: ws?.description || '',
  }
  wsDlg.visible = true
  await onWsSourceChange(wsDlg.form.source_id)
}

const onSaveWs = async () => {
  if (!wsDlg.form.name.trim()) return ElMessage.warning('请填写大类名称')
  const res = await saveDevWorkspace(wsDlg.form, wsDlg.id)
  ElMessage.success(wsDlg.id ? '已更新开发大类' : '已创建开发大类')
  wsDlg.visible = false
  await loadWorkspaces(res.data?.id)
}

const onDeleteWs = async (ws) => {
  await ElMessageBox.confirm(`确认删除开发大类「${ws.name}」及其下所有目录和任务？`, '确认删除', { type: 'warning' })
  await deleteDevWorkspace(ws.id)
  ElMessage.success('已删除开发大类')
  if (activeWsId.value === ws.id) activeWsId.value = null
  await loadWorkspaces()
}

// ---- 目录弹窗 ----
const folderDlg = reactive({
  visible: false,
  id: null,
  form: { name: '', parent_id: null },
})

const openFolderDialog = (parentId = null, folder = null) => {
  folderDlg.id = folder?.id || null
  folderDlg.form = {
    name: folder?.name || '',
    parent_id: folder ? (folder.parent_id ?? null) : (parentId ?? null),
  }
  folderDlg.visible = true
}

const onSaveFolder = async () => {
  if (!folderDlg.form.name.trim()) return ElMessage.warning('请填写目录名称')
  await saveDevFolder({ ...folderDlg.form, workspace_id: activeWsId.value }, folderDlg.id)
  ElMessage.success(folderDlg.id ? '已更新目录' : '已创建目录')
  folderDlg.visible = false
  await loadWorkspaceContent()
}

const onDeleteFolder = async (folder) => {
  await ElMessageBox.confirm(`确认删除目录「${folder.name}」？（目录下任务会自动移至上级，不会丢失）`, '删除目录', { type: 'warning' })
  await deleteDevFolder(folder.id)
  ElMessage.success('已删除目录')
  await loadWorkspaceContent()
}

const toggleFolder = (fid) => {
  collapsedFolders[fid] = !collapsedFolders[fid]
}

// ---- 加载数据 ----
const loadWorkspaces = async (preferId = null) => {
  const res = await listDevWorkspaces()
  workspaces.value = res.data || []
  const target = preferId
    ? workspaces.value.find(w => w.id === preferId)
    : (workspaces.value.find(w => w.id === activeWsId.value) || workspaces.value[0])
  if (target) {
    await selectWorkspace(target)
  } else {
    activeWsId.value = null
    folders.value = []
    tasks.value = []
    engineTables.value = []
  }
}

const selectWorkspace = async (ws) => {
  activeWsId.value = ws.id
  await loadWorkspaceContent()
  if (tasks.value.length) {
    selectTask(tasks.value[0])
  } else {
    newTask('canvas', null)
  }
}

const loadWorkspaceContent = async () => {
  if (!activeWsId.value || !activeWs.value) return
  const [fRes, tRes] = await Promise.all([
    listDevFolders(activeWsId.value),
    listDevTasks({ workspace_id: activeWsId.value }),
  ])
  folders.value = fRes.data || []
  tasks.value = tRes.data || []
  // 拉取该大类绑定数据源的表列表
  try {
    const params = {}
    if (activeWs.value.source_id) params.source_id = activeWs.value.source_id
    if (activeWs.value.database_name) params.database = activeWs.value.database_name
    const tblRes = await listDevTables(params)
    engineTables.value = tblRes.data || []
  } catch (e) {
    engineTables.value = []
  }
}

const loadTableCols = async (tbl) => {
  tableCols.value = []
  if (!tbl || !activeWs.value) return
  try {
    const params = {}
    if (activeWs.value.source_id) params.source_id = activeWs.value.source_id
    if (activeWs.value.database_name) params.database = activeWs.value.database_name
    const res = await getDevTableColumns(tbl, params)
    tableCols.value = res.data || []
  } catch (e) {
    tableCols.value = []
  }
}

const selectTask = (t) => {
  Object.assign(current, {
    id: t.id,
    workspace_id: t.workspace_id || activeWsId.value,
    folder_id: t.folder_id ?? null,
    name: t.name,
    target_table: t.target_table || '',
    edit_mode: t.edit_mode || 'canvas',
    sql_text: t.sql_text || '',
    canvas: JSON.parse(JSON.stringify(t.canvas || { nodes: [], edges: [] })),
  })
  selectedNode.value = null
  linkFromId.value = null
  compiledSql.value = ''
  lastRun.value = null
  resetViewport()
}

const newTask = (mode = 'canvas', folderId = null) => {
  const defaultTbl = engineTables.value[0]?.table_name || ''
  Object.assign(current, {
    id: null,
    workspace_id: activeWsId.value,
    folder_id: folderId ?? null,
    name: '',
    target_table: '',
    edit_mode: mode,
    sql_text: mode === 'sql' && defaultTbl ? `SELECT * FROM \`${defaultTbl}\` LIMIT 20` : '',
    canvas: { nodes: [], edges: [] },
  })
  selectedNode.value = null
  linkFromId.value = null
  compiledSql.value = ''
  lastRun.value = null
  resetViewport()
}

const insertTableName = (tname) => {
  current.sql_text = (current.sql_text || '') + (current.sql_text ? ' ' : '') + `\`${tname}\``
}

// ---- 画布缩放 & 左键拖拽平移 ----
const adjustZoom = (delta) => {
  viewport.scale = Math.min(2, Math.max(0.4, +(viewport.scale + delta).toFixed(2)))
}

const resetViewport = () => {
  viewport.x = 0
  viewport.y = 0
  viewport.scale = 1
}

const onCanvasWheel = (e) => {
  const rect = canvasRef.value?.getBoundingClientRect()
  if (!rect) return
  const oldScale = viewport.scale
  const factor = e.deltaY < 0 ? 1.1 : 0.9
  const newScale = Math.min(2, Math.max(0.4, +(oldScale * factor).toFixed(3)))
  // 以鼠标位置为中心缩放
  const mx = e.clientX - rect.left
  const my = e.clientY - rect.top
  viewport.x = mx - ((mx - viewport.x) / oldScale) * newScale
  viewport.y = my - ((my - viewport.y) / oldScale) * newScale
  viewport.scale = newScale
}

const onStageMouseDown = (e) => {
  if (e.button !== 0) return
  // 空白处左键按下开始拖动画布
  selectedNode.value = null
  isPanning.value = true
  panStart = { mx: e.clientX, my: e.clientY, vx: viewport.x, vy: viewport.y }
}

const onStageMouseMove = (e) => {
  if (draggingNode) {
    const rect = canvasRef.value.getBoundingClientRect()
    const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
    const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
    draggingNode.x = Math.max(10, Math.round(wx - dragOffset.x))
    draggingNode.y = Math.max(10, Math.round(wy - dragOffset.y))
    return
  }
  if (isPanning.value) {
    viewport.x = panStart.vx + (e.clientX - panStart.mx)
    viewport.y = panStart.vy + (e.clientY - panStart.my)
  }
}

const onStageMouseUp = () => {
  draggingNode = null
  isPanning.value = false
}

// ---- 画布算子拖拽与连线 ----
const onPaletteDragStart = (e, op) => {
  e.dataTransfer.setData('dev-op-type', op.type)
}

const defaultConfigFor = (type) => {
  const firstTbl = engineTables.value[0]?.table_name || ''
  if (type === 'source') return { table: firstTbl }
  if (type === 'filter') return { condition: '' }
  if (type === 'select') return { fields: [{ expr: 't0.*', alias: '' }] }
  if (type === 'distinct') return { columns: [] }
  if (type === 'join') return { right_table: '', join_type: 'LEFT', left_col: 'id', right_col: 'id' }
  if (type === 'agg') return { group_by: [], metrics: [{ func: 'COUNT', field: '*', alias: 'cnt' }], having: '' }
  if (type === 'union') return { union_type: 'UNION ALL', table: '', columns: '*' }
  if (type === 'sort') return { order_by: '', limit: 100 }
  if (type === 'sink') return { table: current.target_table || '', write_mode: 'overwrite' }
  return {}
}

const onCanvasDrop = (e) => {
  isDragOver.value = false
  const type = e.dataTransfer.getData('dev-op-type')
  if (!type) return
  const rect = canvasRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  const node = {
    id: 'n_' + Date.now() + '_' + Math.floor(Math.random() * 100),
    type,
    x: Math.max(16, Math.round(wx - 85)),
    y: Math.max(16, Math.round(wy - 28)),
    config: defaultConfigFor(type),
  }
  current.canvas.nodes.push(node)
  selectedNode.value = node
  if (type === 'source' && node.config.table) loadTableCols(node.config.table)
}

const startMoveNode = (e, n) => {
  if (e.button !== 0) return
  const rect = canvasRef.value.getBoundingClientRect()
  const wx = (e.clientX - rect.left - viewport.x) / viewport.scale
  const wy = (e.clientY - rect.top - viewport.y) / viewport.scale
  draggingNode = n
  dragOffset = { x: wx - n.x, y: wy - n.y }
}

const onNodeClick = (n) => {
  if (linkFromId.value && linkFromId.value !== n.id) {
    const exists = current.canvas.edges.some(e => e.source === linkFromId.value && e.target === n.id)
    if (!exists) current.canvas.edges.push({ source: linkFromId.value, target: n.id })
    linkFromId.value = null
    return
  }
  selectedNode.value = n
  if (n.type === 'source' && n.config?.table) loadTableCols(n.config.table)
}

const toggleLink = (nid) => {
  linkFromId.value = linkFromId.value === nid ? null : nid
}

const removeNode = (nid) => {
  current.canvas.nodes = current.canvas.nodes.filter(n => n.id !== nid)
  current.canvas.edges = current.canvas.edges.filter(e => e.source !== nid && e.target !== nid)
  if (selectedNode.value?.id === nid) selectedNode.value = null
}

const removeEdge = (idx) => {
  current.canvas.edges.splice(idx, 1)
}

const nodeCenter = (nid) => {
  const n = current.canvas.nodes.find(x => x.id === nid)
  return n ? { x: n.x + 88, y: n.y + 32 } : { x: 0, y: 0 }
}

const nodeSummary = (n) => {
  const c = n.config || {}
  if (n.type === 'source') return c.table || '选择源表'
  if (n.type === 'filter') return c.condition || '配置 WHERE 条件'
  if (n.type === 'distinct') return (c.columns || []).length ? `按 ${c.columns.join(',')} 去重` : '全列去重'
  if (n.type === 'join') return c.right_table ? `${c.join_type || 'LEFT'} ${c.right_table}` : '配置关联表'
  if (n.type === 'select') return `${(c.fields || []).length} 个输出字段`
  if (n.type === 'agg') return `${(c.group_by || []).join(',') || '全局'} · ${(c.metrics || []).length} 指标`
  if (n.type === 'union') return c.table ? `${c.union_type || 'UNION ALL'} ${c.table}` : '配置合并表'
  if (n.type === 'sort') return `${c.order_by || '排序'} ${c.limit ? 'LIMIT ' + c.limit : ''}`
  if (n.type === 'sink') return `${c.table || '目标表'} (${c.write_mode || 'overwrite'})`
  return ''
}

// ---- 编译 / 保存 / 执行 ----
const onCompile = async () => {
  const res = await compileDevCanvas({
    canvas: current.canvas,
    target_table: current.target_table,
    engine: activeWs.value?.engine || 'doris',
    database_name: activeWs.value?.database_name || '',
  })
  compiledSql.value = res.data?.sql || ''
  current.sql_text = compiledSql.value
  resTab.value = 'sql'
  ElMessage.success('已编译生成 SQL')
}

const onSave = async () => {
  if (!activeWsId.value) return ElMessage.warning('请先选择开发大类')
  if (!current.name.trim()) return ElMessage.warning('请填写任务名称')
  const payload = {
    workspace_id: activeWsId.value,
    folder_id: current.folder_id ?? null,
    name: current.name.trim(),
    target_table: current.target_table,
    edit_mode: current.edit_mode,
    canvas: current.canvas,
    sql_text: current.sql_text,
  }
  const res = await saveDevTask(payload, current.id)
  ElMessage.success('已保存开发任务')
  await loadWorkspaces(activeWsId.value)
  if (res.data) selectTask(res.data)
}

const onRun = async (dryRun) => {
  if (!current.id) return ElMessage.warning('请先保存任务')
  running.value = true
  try {
    const res = await runDevTask(current.id, { dry_run: dryRun })
    lastRun.value = res.data
    resTab.value = 'run'
    if (res.data?.status === 'SUCCESS') {
      ElMessage.success(dryRun ? `试跑预览返回 ${res.data.affected_rows} 行` : `落表成功，共 ${res.data.affected_rows} 行`)
    } else {
      ElMessage.error(res.data?.error_msg || '执行失败')
    }
    await loadWorkspaceContent()
  } finally {
    running.value = false
  }
}

const onDelete = async () => {
  if (!current.id) return
  await ElMessageBox.confirm(`确认删除开发任务「${current.name}」？`, '删除任务', { type: 'warning' })
  await deleteDevTask(current.id)
  ElMessage.success('已删除')
  await loadWorkspaces(activeWsId.value)
}

onMounted(async () => {
  const dsRes = await listDataSources()
  allSources.value = dsRes.data || []
  await loadWorkspaces()
})
</script>

<style scoped>
.dev-page { display: flex; flex-direction: column; gap: 12px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #64748b; font-size: 13px; }
.head-ops { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }

.dev-shell { display: grid; grid-template-columns: 270px 1fr; gap: 12px; min-height: 660px; }

/* 左侧大类 + 目录树 */
.left-sidebar { display: flex; flex-direction: column; gap: 10px; max-height: 760px; }
.ws-section, .tree-section {
  background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px;
  display: flex; flex-direction: column; overflow: hidden;
}
.ws-section { max-height: 250px; }
.tree-section { flex: 1; min-height: 360px; }
.sec-head { display: flex; justify-content: space-between; align-items: center; font-weight: 600; font-size: 13px; margin-bottom: 8px; color: #0f172a; }
.ws-list, .tree-scroll { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; padding-right: 2px; }
.ws-item {
  border: 1px solid #e2e8f0; border-radius: 8px; padding: 7px 9px; cursor: pointer; transition: all .15s;
}
.ws-item:hover { border-color: #93c5fd; background: #f8fafc; }
.ws-item.active { border-color: #2563eb; background: #eff6ff; }
.ws-top { display: flex; align-items: center; gap: 6px; }
.ws-name { flex: 1; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ws-ops { display: flex; gap: 2px; }
.ws-sub { display: flex; justify-content: space-between; font-size: 11px; color: #64748b; margin-top: 4px; }

.folder-row {
  display: flex; align-items: center; gap: 4px; padding: 5px 6px; border-radius: 6px;
  cursor: pointer; font-size: 13px; color: #1e293b; background: #f8fafc;
}
.folder-row:hover { background: #eff6ff; }
.folder-row.sub { background: #fff; border: 1px dashed #e2e8f0; }
.caret { width: 12px; color: #64748b; font-size: 11px; }
.f-name { flex: 1; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.folder-children { padding-left: 14px; display: flex; flex-direction: column; gap: 4px; margin-top: 3px; }
.row-ops { display: flex; gap: 2px; }
.mini-btn {
  border: none; background: transparent; color: #64748b; cursor: pointer;
  font-size: 11px; padding: 1px 3px; border-radius: 3px;
}
.mini-btn:hover { background: #e2e8f0; color: #0f172a; }
.mini-btn.danger:hover { background: #fee2e2; color: #dc2626; }

.root-tasks-label { font-size: 11px; color: #94a3b8; margin: 6px 0 2px; padding-left: 4px; }
.task-row {
  display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-radius: 6px;
  border: 1px solid #e2e8f0; cursor: pointer; font-size: 12px; background: #fff;
}
.task-row:hover { border-color: #93c5fd; }
.task-row.active { border-color: #2563eb; background: #eff6ff; }
.t-badge { font-size: 10px; padding: 1px 5px; border-radius: 4px; font-weight: 600; flex-shrink: 0; }
.t-badge.canvas { background: #dbeafe; color: #1d4ed8; }
.t-badge.sql { background: #f3e8ff; color: #7e22ce; }
.t-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 右侧编辑器 */
.editor-panel { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.editor-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.canvas-workspace { display: grid; grid-template-columns: 185px 1fr 245px; gap: 10px; height: 500px; }
.palette, .prop-panel { border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; display: flex; flex-direction: column; overflow: hidden; }
.prop-panel { overflow-y: auto; }
.pal-title { font-weight: 600; font-size: 12px; color: #334155; margin-bottom: 8px; }
.pal-list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; padding-right: 2px; }
.pal-item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid #e2e8f0; border-radius: 6px; cursor: grab; background: #f8fafc; font-size: 12px; }
.pal-item:hover { border-color: #3b82f6; background: #eff6ff; }
.op-dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
.op-desc { font-size: 11px; color: #64748b; }
.pal-hint { font-size: 11px; color: #64748b; line-height: 1.4; margin-top: 8px; padding-top: 6px; border-top: 1px solid #f1f5f9; }

.canvas-stage {
  position: relative; border: 1px dashed #cbd5e1; border-radius: 8px; overflow: hidden;
  background-color: #f8fafc;
  background-image: radial-gradient(#cbd5e1 1px, transparent 1px);
  background-size: 18px 18px;
  cursor: grab;
  user-select: none;
}
.canvas-stage.panning { cursor: grabbing; }
.canvas-stage.drag-over { border-color: #2563eb; background-color: #eff6ff; }

.zoom-bar {
  position: absolute; top: 8px; right: 10px; z-index: 20;
  display: flex; align-items: center; gap: 4px;
  background: rgba(255, 255, 255, 0.92); border: 1px solid #cbd5e1; border-radius: 6px; padding: 3px 6px;
  box-shadow: 0 2px 6px rgba(15, 23, 42, .06);
}
.z-btn { border: none; background: #f1f5f9; color: #334155; font-size: 12px; padding: 2px 7px; border-radius: 4px; cursor: pointer; }
.z-btn:hover { background: #e2e8f0; }
.z-pct { font-size: 12px; color: #334155; min-width: 40px; text-align: center; font-variant-numeric: tabular-nums; }

.canvas-viewport {
  position: absolute; top: 0; left: 0; width: 3200px; height: 2400px;
  transform-origin: 0 0;
}
.edge-svg { position: absolute; top: 0; left: 0; pointer-events: none; }
.edge-svg g { pointer-events: stroke; }

.canvas-node {
  position: absolute; width: 176px; background: #fff; border: 1px solid #cbd5e1; border-top: 3px solid #3b82f6;
  border-radius: 8px; padding: 8px; cursor: move; box-shadow: 0 2px 6px rgba(15, 23, 42, .06);
}
.canvas-node.selected { box-shadow: 0 0 0 2px #2563eb; }
.canvas-node.linking { box-shadow: 0 0 0 2px #f59e0b; }
.cn-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.cn-type { font-weight: 600; font-size: 12px; color: #0f172a; }
.cn-ops { display: flex; gap: 3px; }
.cn-btn { border: none; background: #f1f5f9; color: #334155; font-size: 11px; padding: 1px 5px; border-radius: 4px; cursor: pointer; }
.cn-btn:hover { background: #e2e8f0; }
.cn-btn.danger:hover { background: #fee2e2; color: #dc2626; }
.cn-body { font-size: 11px; color: #475569; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.col-chips { margin-top: 6px; padding-top: 6px; border-top: 1px dashed #e2e8f0; }
.chips-title { font-size: 11px; color: #64748b; margin-bottom: 4px; }
.kv-row { display: flex; gap: 4px; align-items: center; margin-bottom: 6px; }
.sql-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #475569; margin-bottom: 6px; }
.sql-tables-bar { display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
.mono-input :deep(textarea) { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.code-pre { background: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 6px; font-size: 12px; overflow: auto; max-height: 220px; margin: 0; }
.muted { color: #94a3b8; font-size: 12px; }
</style>
