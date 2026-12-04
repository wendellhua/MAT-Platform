<template>
  <div>
    <div class="page-header">
      <div>
        <h1>智能建模</h1>
        <p class="sub">主动探索被测应用、构建 Vue Flow 页面状态图（合并/拆分与连选路径）并沉淀用例草稿</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadAll">刷新</el-button>
        <el-button type="primary" @click="openNewDialog">发起智能建模</el-button>
      </div>
    </div>

    <!-- FR-F12-07 醒目人工接管横幅 -->
    <div v-if="activeExp?.status === 'WAITING_TAKEOVER'" class="takeover-banner">
      <div>
        <b>需要人工接管（{{ activeExp.name }}）：</b>
        <span>{{ activeExp.takeover_reason || "遇到登录、验证码或阻塞界面，请前往远控处理后继续" }}</span>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button size="small" type="warning" @click="router.push('/devices')">前往设备中心远控</el-button>
        <el-button size="small" type="success" @click="sendControl('RESUME')">我已处理，继续探索</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <!-- 1. 探索列表与双图实时监控 -->
      <el-tab-pane label="探索列表与实时监控" name="monitor">
        <div class="exp-layout">
          <div>
            <h4 style="margin: 0 0 10px">探索会话 ({{ explorations.length }})</h4>
            <div v-if="!explorations.length" class="sub-cell">暂无探索记录，点击右上角「发起智能探索」</div>
            <div
              v-for="e in explorations"
              :key="e.id"
              class="exp-item"
              :class="{ active: e.id === activeExpId }"
              @click="selectExp(e.id)"
            >
              <div class="between">
                <b>{{ e.name }}</b>
                <div style="display: flex; align-items: center; gap: 2px">
                  <el-button
                    v-if="canRetryExploration(e.status)"
                    size="small"
                    text
                    type="primary"
                    :loading="retryingExpId === e.id"
                    @click.stop="retryExploration(e)"
                  >
                    重试
                  </el-button>
                  <el-tag size="small" :type="expTag(e.status)">{{ e.status }}</el-tag>
                </div>
              </div>
              <div class="sub-cell">{{ e.app_id_str }} · {{ e.test_intent || "自由探索" }}</div>
              <div class="sub-cell">
                页面 {{ e.pages_covered }} · 步数 {{ e.steps_executed }} · Bug {{ e.bugs_found }} · Token {{ e.token_used }}
              </div>
            </div>
          </div>

          <div v-if="activeExp">
            <div class="between" style="margin-bottom: 10px">
              <h3 style="margin: 0">{{ activeExp.name }}</h3>
              <div style="display: flex; gap: 6px">
                <el-button
                  v-if="canRetryExploration(activeExp.status)"
                  size="small"
                  type="primary"
                  plain
                  :loading="retryingExpId === activeExp.id"
                  @click="retryExploration(activeExp)"
                >
                  重试
                </el-button>
                <el-button v-if="activeExp.status === 'RUNNING'" size="small" @click="sendControl('PAUSE')">暂停</el-button>
                <el-button v-if="activeExp.status === 'PAUSED' || activeExp.status === 'WAITING_TAKEOVER'" size="small" type="success" @click="sendControl('RESUME')">
                  继续
                </el-button>
                <el-button v-if="['RUNNING', 'PAUSED', 'WAITING_TAKEOVER'].includes(activeExp.status)" size="small" type="danger" plain @click="sendControl('STOP')">
                  停止
                </el-button>
              </div>
            </div>

            <!-- 专属 4 指标 + 失败原因横幅（Bug #8） -->
            <el-alert
              v-if="activeExp.status === 'FAILED'"
              type="error"
              :closable="false"
              style="margin-bottom: 10px"
              :title="`探索失败：${activeExp.takeover_reason || '请查看下方智能建模日志排查具体原因'}`"
            />
            <div class="kpi-4">
              <div class="kpi-box"><div class="sub-cell">覆盖页面数</div><div class="kpi-num">{{ activeExp.pages_covered }}</div></div>
              <div class="kpi-box"><div class="sub-cell">已执行步数</div><div class="kpi-num">{{ activeExp.steps_executed }} / {{ activeExp.config_json?.max_steps || 80 }}</div></div>
              <div class="kpi-box"><div class="sub-cell">Token / LLM 调用</div><div class="kpi-num">{{ activeExp.token_used }} <span class="sub-cell">({{ activeExp.llm_calls }}次)</span></div></div>
              <div class="kpi-box"><div class="sub-cell">发现 Bug</div><div class="kpi-num" :style="{ color: activeExp.bugs_found > 0 ? '#dc2626' : '#059669' }">{{ activeExp.bugs_found }}</div></div>
            </div>

            <!-- FR-F12-09 双图对比实时监控 -->
            <div class="dual-img">
              <div class="img-panel">
                <div class="sub-cell">干净原图</div>
                <img v-if="liveStep?.clean_b64" :src="`data:image/jpeg;base64,${liveStep.clean_b64}`" class="live-img" />
                <div v-else class="img-empty">等待实时探索画面推送…</div>
              </div>
              <div class="img-panel">
                <div class="sub-cell">SoM 标注图（含盲区补点）</div>
                <img v-if="liveStep?.som_b64" :src="`data:image/jpeg;base64,${liveStep.som_b64}`" class="live-img" />
                <div v-else class="img-empty">首次进入新页面时生成 SoM 规划图</div>
              </div>
            </div>

            <div style="margin-top: 14px">
              <h4 style="margin: 0 0 8px">智能建模与 Explorer Agent 实时日志</h4>
              <LogStreamPanel :exploration-id="activeExpId" compact />
            </div>
          </div>
        </div>
      </el-tab-pane>

      <!-- 2. 页面状态图 (Vue Flow, FR-F12-08) -->
      <el-tab-pane label="页面状态图 (Vue Flow)" name="graph">
        <div class="toolbar">
          <el-button
            size="small"
            type="success"
            :loading="autoGenerating"
            :disabled="!activeExpId"
            @click="autoGenerateAllDrafts"
          >
            ✨ 一键智能生成全量用例（全分支覆盖 + 去重）
          </el-button>
          <span class="sub-cell" style="margin-left: 6px">已按序选中节点：{{ selectedNodeIds.length }} 个</span>
          <el-button size="small" :disabled="selectedNodeIds.length < 2" type="primary" plain @click="generateDraftFromSelection">
            沿选中路径生成
          </el-button>
          <el-button size="small" :disabled="selectedNodeIds.length !== 2" type="warning" plain @click="mergeSelectedNodes">
            合并选中的 2 个页面节点
          </el-button>
          <el-button size="small" :disabled="selectedNodeIds.length !== 2" type="info" plain @click="stitchSelectedNodes">
            连线补边 (2节点)
          </el-button>
          <el-button size="small" @click="clearNodeSelection">清空选择</el-button>
          <el-button size="small" @click="loadGraph">刷新图谱</el-button>
        </div>

        <!-- Opt 5: 状态图健康体检与一键修复条 -->
        <div v-if="graphDiagnostics" class="graph-health-bar">
          <div class="health-tags">
            <span class="sub-cell">图谱体检：</span>
            <el-tag size="small" :type="graphDiagnostics.component_count <= 1 ? 'success' : 'warning'">
              连通分量 {{ graphDiagnostics.component_count }} 个
            </el-tag>
            <el-tag size="small" :type="graphDiagnostics.unreachable_node_ids.length === 0 ? 'success' : 'danger'">
              孤岛节点 {{ graphDiagnostics.unreachable_node_ids.length }} 个
            </el-tag>
            <el-tag size="small" :type="graphDiagnostics.duplicate_groups.length === 0 ? 'success' : 'warning'">
              同名重复 {{ graphDiagnostics.duplicate_groups.length }} 组
            </el-tag>
            <el-tag size="small" :type="graphDiagnostics.fragile_point_edge_count === 0 ? 'success' : 'info'">
              纯坐标边 {{ graphDiagnostics.fragile_point_edge_count }} 条
            </el-tag>
          </div>
          <div style="display: flex; gap: 6px">
            <el-button
              v-if="graphDiagnostics.unreachable_node_ids.length > 0"
              size="small"
              :type="highlightUnreachable ? 'danger' : 'default'"
              plain
              @click="toggleHighlightUnreachable"
            >
              {{ highlightUnreachable ? "取消高亮孤岛" : "高亮孤岛节点" }}
            </el-button>
            <el-button
              v-if="graphDiagnostics.duplicate_groups.length > 0"
              size="small"
              type="warning"
              :loading="autoMergingDups"
              @click="autoMergeDuplicateNodes"
            >
              一键合并重复节点 ({{ graphDiagnostics.duplicate_groups.length }}组)
            </el-button>
          </div>
        </div>
        <el-alert
          v-if="lastAutoGenSummary"
          type="success"
          closable
          style="margin-bottom: 10px"
          :title="lastAutoGenSummary"
          @close="lastAutoGenSummary = ''"
        />

        <div class="flow-wrap">
          <VueFlow
            v-model:nodes="flowNodes"
            v-model:edges="flowEdges"
            fit-view-on-init
            @node-click="onFlowNodeClick"
          >
            <Background />
            <Controls />
          </VueFlow>
        </div>

        <div v-if="lastSelectedNode" class="node-preview-card">
          <img v-if="lastSelectedNode.thumbnail_url" :src="lastSelectedNode.thumbnail_url" class="node-thumb" />
          <div style="flex: 1">
            <div>
              <b>{{ lastSelectedNode.page_name }}</b>
              <el-tag size="small" style="margin-left: 6px">已尝试 {{ lastSelectedNode.controls_tried }}/{{ lastSelectedNode.controls_total }}</el-tag>
              <el-tag v-if="lastSelectedNode.is_guard_skipped" size="small" type="warning" style="margin-left: 6px">含高危拦截</el-tag>
            </div>
            <div class="sub-cell" style="margin: 4px 0">{{ lastSelectedNode.activity }} · SimHash: {{ lastSelectedNode.structure_simhash }}</div>
            <div style="font-size: 13px">{{ lastSelectedNode.page_summary || "暂无摘要" }}</div>
            <div v-if="lastSelectedNode.skip_reason" class="sub-cell" style="color: #b45309; margin-top: 4px">
              高危拦截：{{ lastSelectedNode.skip_reason }}
            </div>
          </div>
        </div>

        <div v-if="mergedNodes.length" style="margin-top: 10px">
          <span class="sub-cell" style="margin-right: 8px">已合并别名节点：</span>
          <el-tag
            v-for="mn in mergedNodes"
            :key="mn.id"
            size="small"
            closable
            style="margin-right: 6px"
            @close="splitMergedNode(mn.id)"
          >
            {{ mn.page_name || mn.id.slice(0, 8) }}
          </el-tag>
        </div>
      </el-tab-pane>

      <!-- 3. 用例草稿池 (F13) -->
      <el-tab-pane label="用例草稿池" name="drafts">
        <div class="toolbar">
          <el-button
            size="small"
            type="success"
            :loading="autoGenerating"
            :disabled="!activeExpId"
            @click="autoGenerateAllDrafts"
          >
            ✨ 一键智能生成全量用例（增量去重）
          </el-button>
          <el-button
            size="small"
            type="primary"
            :disabled="selectedAdoptableDrafts.length === 0"
            @click="openBatchAdoptDialog"
          >
            批量采纳启用 ({{ selectedAdoptableDrafts.length }})
          </el-button>
          <el-button size="small" :disabled="selectedDraftIds.length < 2" @click="mergeSelectedDrafts">
            合并选中草稿 ({{ selectedDraftIds.length }})
          </el-button>
          <el-button size="small" @click="loadDrafts">刷新草稿</el-button>
        </div>
        <el-table ref="draftTableRef" :data="drafts" size="small" empty-text="暂无用例草稿，点击上方「一键智能生成全量用例」自动覆盖全部分支" @selection-change="onDraftSelection">
          <el-table-column type="selection" width="42" />
          <el-table-column prop="title" label="草稿标题" min-width="220" />
          <el-table-column prop="step_count" label="步骤数" width="80" />
          <el-table-column label="断言数" width="95">
            <template #default="{ row }">
              <el-tag :type="row.assert_count >= 1 ? 'success' : 'danger'" size="small">
                {{ row.assert_count }} 条
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="最新试跑结果" width="135">
            <template #default="{ row }">
              <el-tag
                v-if="row.last_trial_status"
                :type="trialStatusTag(row.last_trial_status)"
                size="small"
                style="cursor: pointer"
                @click="openDraftResult(row)"
              >
                {{ row.last_trial_status }}
              </el-tag>
              <span v-else class="sub-cell">未试跑</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="row.status === 'ADOPTED' ? 'success' : 'info'" size="small">
                {{ row.status === "ADOPTED" ? "已采纳" : row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="365" fixed="right">
            <template #default="{ row }">
              <div class="op-row">
                <el-button size="small" text @click="openDraftPreview(row)">预览/编辑</el-button>
                <el-button size="small" text type="warning" @click="openTrialDialog(row)">试运行</el-button>
                <el-button size="small" text type="success" @click="openDraftResult(row)">结果/日志</el-button>
                <el-button v-if="row.status !== 'ADOPTED'" size="small" text type="primary" @click="openAdoptDialog(row)">
                  采纳启用
                </el-button>
                <el-button v-if="row.status !== 'ADOPTED'" size="small" text type="danger" @click="deleteDraft(row.id)">
                  删除
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- 发起智能建模弹窗（支持包库 APK / 远程 URL / 设备已装应用三种来源） -->
    <el-dialog v-model="showNewDialog" title="发起智能建模（有界自主探索）" width="620px">
      <el-form :model="newForm" label-width="118px">
        <el-form-item label="探索名称"><el-input v-model="newForm.name" /></el-form-item>
        <el-form-item label="目标设备">
          <el-select v-model="newForm.device_id" filterable style="width: 100%" placeholder="选择在线设备" @change="onExploreDeviceChanged">
            <el-option v-for="d in devices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; line-height: 1.35; padding: 2px 0">
                <div>
                  <b>{{ formatDeviceTitle(d) }}</b>
                  <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ deviceConnLabel(d.connection_type) }} · {{ d.serial }}</span>
                  <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
                </div>
                <el-tag size="small" :type="d.status === 'IDLE' ? 'success' : d.status === 'ERROR' ? 'danger' : 'warning'">{{ d.status }}</el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item label="被测包来源">
          <el-radio-group v-model="newForm.source_type" @change="onSourceTypeChanged">
            <el-radio-button value="REPO">应用中心包库</el-radio-button>
            <el-radio-button value="URL">远程 APK URL</el-radio-button>
            <el-radio-button value="INSTALLED">设备已装应用</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <!-- 来源 1：应用中心安装包 -->
        <template v-if="newForm.source_type === 'REPO'">
          <el-form-item label="选择安装包">
            <div style="display: flex; gap: 8px; width: 100%">
              <el-select
                v-model="newForm.package_id"
                filterable
                clearable
                style="flex: 1"
                placeholder="从应用中心选择已上传的 APK 版本"
                @change="onRepoPackageSelected"
              >
                <el-option
                  v-for="p in repoPackages"
                  :key="p.id"
                  :label="`${p.app_name} (${p.app_id}) · v${p.version_name || '未知'}`"
                  :value="p.id"
                />
              </el-select>
              <el-button size="small" text type="primary" @click="router.push('/apps'); showNewDialog = false">
                去上传
              </el-button>
            </div>
          </el-form-item>
          <el-form-item label="安装策略">
            <el-radio-group v-model="newForm.install_strategy">
              <el-radio value="UPGRADE_INSTALL">覆盖安装</el-radio>
              <el-radio value="CLEAN_INSTALL">卸载重装</el-radio>
              <el-radio value="LAUNCH_ONLY">仅启动</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>

        <!-- 来源 2：远程 APK URL -->
        <template v-else-if="newForm.source_type === 'URL'">
          <el-form-item label="APK 下载 URL">
            <el-input v-model="newForm.package_url" placeholder="https://ci.example.com/builds/app-release.apk" />
          </el-form-item>
          <el-form-item label="安装策略">
            <el-radio-group v-model="newForm.install_strategy">
              <el-radio value="UPGRADE_INSTALL">覆盖安装</el-radio>
              <el-radio value="CLEAN_INSTALL">卸载重装</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>

        <!-- 来源 3：设备已装应用（自动拉取设备第三方应用 + 支持手填） -->
        <template v-else>
          <el-form-item label="已装应用包名">
            <div style="display: flex; gap: 8px; width: 100%">
              <el-select
                v-model="newForm.app_id_str"
                filterable
                allow-create
                default-first-option
                clearable
                style="flex: 1"
                placeholder="从设备已装应用选择，或直接输入包名"
                :loading="loadingInstalledPkgs"
              >
                <el-option-group v-if="installedPackages.third_party.length" label="设备已装第三方应用">
                  <el-option v-for="pkg in installedPackages.third_party" :key="pkg" :label="pkg" :value="pkg" />
                </el-option-group>
                <el-option-group label="常用系统应用">
                  <el-option v-for="pkg in installedPackages.common" :key="pkg" :label="pkg" :value="pkg" />
                </el-option-group>
              </el-select>
              <el-button size="small" :loading="loadingInstalledPkgs" @click="loadDeviceInstalledPackages">
                读取设备应用
              </el-button>
            </div>
          </el-form-item>
        </template>

        <el-form-item label="测试意图（可选）">
          <el-input v-model="newForm.test_intent" type="textarea" :rows="2" placeholder="留空按 UI 布局自由探索；填写则按意图定向遍历" />
        </el-form-item>
        <el-form-item label="前置登录用例">
          <el-select v-model="newForm.login_case_id" clearable filterable style="width: 100%" placeholder="可选：探索前先执行登录子用例">
            <el-option v-for="c in projectCases" :key="c.id" :label="`${c.title} (${c.case_key})`" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="动态账号池">
          <div style="display: flex; gap: 8px; width: 100%">
            <el-select
              v-model="newForm.account_id"
              clearable
              filterable
              style="flex: 1"
              placeholder="默认自动从动态账号池领取空闲测试账号（遇登录页自动填充）"
            >
              <el-option
                v-for="a in projectAccounts"
                :key="a.id"
                :label="`${a.alias} (${a.username})${a.occupied_by_task_run_id ? ' [占用中]' : ' [空闲]'}`"
                :value="a.id"
                :disabled="Boolean(a.occupied_by_task_run_id)"
              />
            </el-select>
            <el-button size="small" text type="primary" @click="router.push('/cases'); showNewDialog = false">
              去配置账号池
            </el-button>
          </div>
        </el-form-item>
        <el-form-item label="白名单凭证">
          <el-select v-model="newForm.env_credential_id" clearable style="width: 100%" placeholder="可选：绑定测试环境白名单账号与固定验证码">
            <el-option v-for="e in projectEnvCreds" :key="e.id" :label="`${e.name} (${e.whitelist_account})`" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="最大步数 / 分钟">
          <div style="display: flex; gap: 8px">
            <el-input-number v-model="newForm.max_steps" :min="5" :max="300" />
            <el-input-number v-model="newForm.max_duration_min" :min="1" :max="120" />
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showNewDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingExp" @click="createExploration">开始智能建模</el-button>
      </template>
    </el-dialog>

    <!-- 草稿预览编辑抽屉 -->
    <el-drawer v-model="showDraftDrawer" :title="`编辑草稿 · ${editingDraft?.title || ''}`" size="560px">
      <template v-if="editingDraft">
        <el-form label-position="top">
          <el-form-item label="草稿标题"><el-input v-model="editingDraft.title" /></el-form-item>
          <el-form-item label="MobileDSL JSON（至少含 1 个断言才能采纳）">
            <el-input v-model="editingDslText" type="textarea" :rows="18" class="mono-area" />
          </el-form-item>
          <el-button type="primary" @click="saveDraft">保存草稿</el-button>
        </el-form>
      </template>
    </el-drawer>

    <!-- 采纳为正式用例弹窗 -->
    <el-dialog v-model="showAdoptDialog" title="采纳草稿为正式启用用例 (ACTIVE)" width="460px">
      <el-form :model="adoptForm" label-width="96px">
        <el-form-item label="用例 Key"><el-input v-model="adoptForm.case_key" placeholder="explore_search_01" /></el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="adoptForm.priority" style="width: 100%">
            <el-option label="P0" value="P0" />
            <el-option label="P1" value="P1" />
            <el-option label="P2" value="P2" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAdoptDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmAdopt">确认采纳</el-button>
      </template>
    </el-dialog>

    <!-- 批量采纳为正式用例弹窗 -->
    <el-dialog v-model="showBatchAdoptDialog" title="批量采纳草稿为正式启用用例 (ACTIVE)" width="500px">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        :title="`已勾选 ${selectedDraftRows.length} 条草稿，其中 ${selectedAdoptableDrafts.length} 条待采纳将转为 ACTIVE 用例，已采纳或无断言草稿将自动跳过。`"
      />
      <el-form :model="batchAdoptForm" label-width="105px">
        <el-form-item label="用例 Key 前缀" required>
          <el-input v-model="batchAdoptForm.key_prefix" placeholder="如 exp_case（自动编号为 exp_case_001、002...）" />
        </el-form-item>
        <el-form-item label="统一优先级">
          <el-select v-model="batchAdoptForm.priority" style="width: 100%">
            <el-option label="P0（核心主干）" value="P0" />
            <el-option label="P1（重要功能）" value="P1" />
            <el-option label="P2（一般回归）" value="P2" />
          </el-select>
        </el-form-item>
        <el-form-item label="统一标签">
          <el-input v-model="batchAdoptForm.tagsText" placeholder="可选，逗号分隔（如：智能建模,冒烟）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showBatchAdoptDialog = false">取消</el-button>
        <el-button type="primary" :loading="batchAdopting" @click="confirmBatchAdopt">
          确认批量采纳 ({{ selectedAdoptableDrafts.length }} 条)
        </el-button>
      </template>
    </el-dialog>

    <!-- 草稿真机试运行弹窗 (FR-F13-03) -->
    <el-dialog v-model="showRetryDeviceDialog" title="选择空闲设备后重试" width="480px">
      <p class="sub-cell" style="margin-top: 0">
        原设备当前忙碌或离线。将沿用该次探索的应用、意图和步数上限，在所选空闲设备上重新启动。
      </p>
      <el-select v-model="retryDeviceId" filterable style="width: 100%" placeholder="选择空闲设备">
        <el-option v-for="d in idleRetryDevices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id" />
      </el-select>
      <template #footer>
        <el-button @click="showRetryDeviceDialog = false">取消</el-button>
        <el-button type="primary" :disabled="!retryDeviceId" :loading="Boolean(retryingExpId)" @click="confirmRetryWithDevice">
          开始重试
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showTrialDialog" title="草稿真机试运行" width="440px">
      <el-form label-width="90px">
        <el-form-item label="选择设备">
          <el-select v-model="trialDeviceId" filterable style="width: 100%">
            <el-option v-for="d in devices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; line-height: 1.35; padding: 2px 0">
                <div>
                  <b>{{ formatDeviceTitle(d) }}</b>
                  <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ d.serial }}</span>
                  <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
                </div>
                <el-tag size="small" :type="d.status === 'IDLE' ? 'success' : 'warning'">{{ d.status }}</el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showTrialDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmTrialRun">开始试跑</el-button>
      </template>
    </el-dialog>

    <!-- 草稿最新试跑结果、步骤截图与日志抽屉 (需求3) -->
    <CaseRunResultDrawer
      v-model="showDraftResultDrawer"
      mode="draft"
      :target-id="resultDraftId"
      :title="resultDraftTitle"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { MarkerType, VueFlow } from "@vue-flow/core";
import { Background } from "@vue-flow/background";
import { Controls } from "@vue-flow/controls";
import "@vue-flow/core/dist/style.css";
import "@vue-flow/controls/dist/style.css";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import { useAppStore } from "../stores/app";
import LogStreamPanel from "../components/LogStreamPanel.vue";
import CaseRunResultDrawer from "../components/CaseRunResultDrawer.vue";
import {
  deviceConnLabel,
  formatDeviceConfigSummary,
  formatDeviceOptionLabel,
  formatDeviceTitle,
} from "../utils/device";

const router = useRouter();
const store = useAppStore();

const activeTab = ref("monitor");
const explorations = ref<any[]>([]);
const activeExpId = ref("");
const liveStep = ref<any>(null);
const flowNodes = ref<any[]>([]);
const flowEdges = ref<any[]>([]);
const rawGraphNodes = ref<any[]>([]);
const mergedNodes = ref<any[]>([]);
const graphDiagnostics = ref<any>(null);
const highlightUnreachable = ref(false);
const autoMergingDups = ref(false);
const selectedNodeIds = ref<string[]>([]);
const lastSelectedNode = computed(() => {
  const lastId = selectedNodeIds.value[selectedNodeIds.value.length - 1];
  return lastId ? rawGraphNodes.value.find((n) => n.id === lastId) || null : null;
});

const drafts = ref<any[]>([]);
const draftTableRef = ref<any>(null);
const selectedDraftRows = ref<any[]>([]);
const selectedDraftIds = computed(() => selectedDraftRows.value.map((r) => r.id));
const selectedAdoptableDrafts = computed(() =>
  selectedDraftRows.value.filter((r) => r.status !== "ADOPTED"),
);
const autoGenerating = ref(false);
const lastAutoGenSummary = ref("");
const showDraftResultDrawer = ref(false);
const resultDraftId = ref("");
const resultDraftTitle = ref("");
const showDraftDrawer = ref(false);
const editingDraft = ref<any>(null);
const editingDslText = ref("");

const showAdoptDialog = ref(false);
const adoptDraftId = ref("");
const adoptForm = reactive({ case_key: "", priority: "P1" });

const showBatchAdoptDialog = ref(false);
const batchAdopting = ref(false);
const batchAdoptForm = reactive({ key_prefix: "exp_case", priority: "P1", tagsText: "智能建模" });

const showTrialDialog = ref(false);
const trialDraftId = ref("");
const trialDeviceId = ref("");

const retryingExpId = ref("");
const showRetryDeviceDialog = ref(false);
const retryTargetExp = ref<any>(null);
const retryDeviceId = ref("");

const showNewDialog = ref(false);
const creatingExp = ref(false);
const loadingInstalledPkgs = ref(false);
const devices = ref<any[]>([]);
const idleRetryDevices = computed(() => devices.value.filter((d) => d.status === "IDLE"));
const repoPackages = ref<any[]>([]);
const projectCases = ref<any[]>([]);
const projectEnvCreds = ref<any[]>([]);
const projectAccounts = ref<any[]>([]);
const installedPackages = reactive<{ third_party: string[]; common: string[] }>({
  third_party: [],
  common: ["com.android.settings", "com.android.chrome"],
});
const newForm = reactive({
  name: "",
  device_id: "",
  source_type: "INSTALLED" as "REPO" | "URL" | "INSTALLED",
  package_id: "",
  package_url: "",
  install_strategy: "LAUNCH_ONLY" as "CLEAN_INSTALL" | "UPGRADE_INSTALL" | "LAUNCH_ONLY",
  app_id_str: "",
  test_intent: "",
  login_case_id: "",
  account_id: "",
  env_credential_id: "",
  max_steps: 80,
  max_duration_min: 20,
});

const activeExp = computed(() => explorations.value.find((e) => e.id === activeExpId.value) || null);
let unsubWs: (() => void) | null = null;

function expTag(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "FINISHED") return "success";
  if (s === "FAILED" || s === "WAITING_TAKEOVER") return "danger";
  if (s === "RUNNING" || s === "PAUSED") return "warning";
  return "info";
}

function canRetryExploration(status: string): boolean {
  return status === "FINISHED" || status === "FAILED" || status === "STOPPED" || status === "CANCELLED";
}

async function retryExploration(row: any, deviceId?: string) {
  if (!row?.id) return;
  retryingExpId.value = row.id;
  try {
    const created = await apiRequest(`/api/v1/explorations/${row.id}/retry`, {
      method: "POST",
      body: deviceId ? { device_id: deviceId } : {},
    });
    showRetryDeviceDialog.value = false;
    activeExpId.value = created.id;
    activeTab.value = "monitor";
    ElMessage.success("已按原配置重新启动探索");
    await loadAll();
  } catch (err: any) {
    if (err?.status === 409 && err?.code === "DEVICE_BUSY") {
      retryTargetExp.value = row;
      await openRetryDevicePicker();
    } else {
      ElMessage.error(err?.message || "重试探索失败");
    }
  } finally {
    retryingExpId.value = "";
  }
}

async function openRetryDevicePicker() {
  const dRes = await apiRequest("/api/v1/devices");
  devices.value = dRes.items || [];
  const idle = idleRetryDevices.value[0];
  retryDeviceId.value = idle?.id || "";
  showRetryDeviceDialog.value = true;
  if (!idle) {
    ElMessage.warning("当前没有空闲设备，请稍后再试");
  }
}

async function confirmRetryWithDevice() {
  if (!retryTargetExp.value || !retryDeviceId.value) {
    ElMessage.warning("请选择一台空闲设备");
    return;
  }
  await retryExploration(retryTargetExp.value, retryDeviceId.value);
}

async function loadExplorations() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/explorations", { query: { project_id: store.currentProjectId } });
  explorations.value = res.items || [];
  if (explorations.value.length && !explorations.value.some((e) => e.id === activeExpId.value)) {
    activeExpId.value = explorations.value[0].id;
  }
}

async function loadGraph() {
  if (!activeExpId.value) {
    flowNodes.value = [];
    flowEdges.value = [];
    return;
  }
  const g = await apiRequest(`/api/v1/explorations/${activeExpId.value}/graph`);
  rawGraphNodes.value = g.nodes || [];
  mergedNodes.value = g.merged_nodes || [];
  graphDiagnostics.value = g.diagnostics || null;
  const unreachSet = new Set<string>(g.diagnostics?.unreachable_node_ids || []);
  flowNodes.value = (g.nodes || []).map((n: any, idx: number) => ({
    id: n.id,
    position: { x: n.pos_x || (idx % 4) * 260, y: n.pos_y || Math.floor(idx / 4) * 160 },
    data: {
      label: `${n.page_name} (${n.controls_tried}/${n.controls_total})${n.is_guard_skipped ? " 🛡" : ""}`,
    },
    style: selectedNodeIds.value.includes(n.id)
      ? { border: "2px solid #0d7a72", background: "#f0fdfa", borderRadius: "8px", padding: "6px" }
      : highlightUnreachable.value && unreachSet.has(n.id)
        ? { border: "2px dashed #dc2626", background: "#fef2f2", borderRadius: "8px", padding: "6px" }
        : { border: "1px solid #cbd5e1", background: "#fff", borderRadius: "8px", padding: "6px" },
  }));
  flowEdges.value = (g.edges || []).map((e: any) => ({
    id: e.id,
    source: e.from_node_id,
    target: e.to_node_id,
    label: e.hit_count > 1 ? `${e.action_label} ×${e.hit_count}` : e.action_label,
    animated: e.is_reliable,
    markerEnd: MarkerType.ArrowClosed,
  }));
}

async function loadDrafts() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/drafts", {
    query: { project_id: store.currentProjectId, page: 1, size: 100 },
  });
  drafts.value = res.items || [];
}

async function loadAll() {
  await loadExplorations();
  await Promise.all([loadGraph(), loadDrafts()]);
}

function selectExp(id: string) {
  activeExpId.value = id;
  selectedNodeIds.value = [];
  void loadGraph();
}

function applyNodeSelectionStyles() {
  const unreachSet = new Set<string>(graphDiagnostics.value?.unreachable_node_ids || []);
  flowNodes.value = flowNodes.value.map((n: any) => ({
    ...n,
    style: selectedNodeIds.value.includes(n.id)
      ? { border: "2px solid #0d7a72", background: "#f0fdfa", borderRadius: "8px", padding: "6px" }
      : highlightUnreachable.value && unreachSet.has(n.id)
        ? { border: "2px dashed #dc2626", background: "#fef2f2", borderRadius: "8px", padding: "6px" }
        : { border: "1px solid #cbd5e1", background: "#fff", borderRadius: "8px", padding: "6px" },
  }));
}

function toggleHighlightUnreachable() {
  highlightUnreachable.value = !highlightUnreachable.value;
  applyNodeSelectionStyles();
}

async function autoMergeDuplicateNodes() {
  if (!activeExpId.value) return;
  autoMergingDups.value = true;
  try {
    const res = await apiRequest(
      `/api/v1/explorations/${activeExpId.value}/graph/auto-merge-duplicates`,
      { method: "POST" },
    );
    ElMessage.success(
      `已自动合并 ${res.merged_count} 个同名重复节点（${res.groups_merged} 组），当前剩余 ${res.remaining_nodes} 个有效节点`,
    );
    selectedNodeIds.value = [];
    await loadGraph();
  } catch (err: any) {
    ElMessage.error(err?.message || "自动合并失败");
  } finally {
    autoMergingDups.value = false;
  }
}

async function stitchSelectedNodes() {
  if (!activeExpId.value || selectedNodeIds.value.length !== 2) return;
  const [from_node_id, to_node_id] = selectedNodeIds.value;
  try {
    await apiRequest(`/api/v1/explorations/${activeExpId.value}/graph/add-edge`, {
      method: "POST",
      body: { from_node_id, to_node_id, action_label: "等待页面跳转", action: "WAIT", duration_ms: 1500 },
    });
    ElMessage.success("已手动补边连通选中的 2 个页面节点");
    selectedNodeIds.value = [];
    await loadGraph();
  } catch (err: any) {
    ElMessage.error(err?.message || "补边失败");
  }
}

function clearNodeSelection() {
  selectedNodeIds.value = [];
  applyNodeSelectionStyles();
}

function onFlowNodeClick(ev: any) {
  const id = String(ev?.node?.id || "");
  if (!id) return;
  const idx = selectedNodeIds.value.indexOf(id);
  if (idx >= 0) selectedNodeIds.value.splice(idx, 1);
  else selectedNodeIds.value.push(id);
  applyNodeSelectionStyles();
}

function trialStatusTag(s: string): "success" | "danger" | "warning" | "info" {
  if (s === "PASSED") return "success";
  if (s === "HEALED_PASS" || s === "RUNNING") return "warning";
  if (s === "FAILED") return "danger";
  return "info";
}

function openDraftResult(row: any) {
  resultDraftId.value = row.id;
  resultDraftTitle.value = row.title || "";
  showDraftResultDrawer.value = true;
}

async function autoGenerateAllDrafts() {
  if (!activeExpId.value) return;
  autoGenerating.value = true;
  try {
    const res = await apiRequest(`/api/v1/explorations/${activeExpId.value}/drafts/auto-generate`, {
      method: "POST",
    });
    const cov = res.coverage || {};
    const summary =
      `一键全分支覆盖完成：共提取 ${res.total_paths} 条独立业务路径，本次新增 ${res.created_count} 条草稿，` +
      `去重跳过 ${res.skipped_count} 条已存在路径（覆盖页面 ${cov.nodes_covered ?? 0}/${cov.nodes_total ?? 0}，覆盖分支 ${cov.edges_covered ?? 0}/${cov.edges_total ?? 0}）`;
    lastAutoGenSummary.value = summary;
    if (res.created_count > 0) {
      ElMessage.success(`新增 ${res.created_count} 条用例草稿（去重跳过 ${res.skipped_count} 条）`);
    } else if (res.total_paths > 0) {
      ElMessage.info(`全部 ${res.total_paths} 条路径均已存在，未重复生成`);
    } else {
      ElMessage.warning("当前状态图暂无有效连通路径，请先执行智能建模");
    }
    activeTab.value = "drafts";
    await loadDrafts();
  } catch (err: any) {
    ElMessage.error(err?.message || "一键生成全量用例失败");
  } finally {
    autoGenerating.value = false;
  }
}

async function generateDraftFromSelection() {
  if (!activeExpId.value || selectedNodeIds.value.length < 2) return;
  try {
    const res = await apiRequest(`/api/v1/explorations/${activeExpId.value}/drafts`, {
      method: "POST",
      body: { node_ids: selectedNodeIds.value },
    });
    ElMessage.success(res?.deduplicated ? "相同测试路径已存在，已自动复用已有草稿" : "已按所选路径生成用例草稿");
    clearNodeSelection();
    activeTab.value = "drafts";
    await loadDrafts();
  } catch (err: any) {
    ElMessage.error(err?.message || "生成草稿失败");
  }
}

async function mergeSelectedNodes() {
  if (!activeExpId.value || selectedNodeIds.value.length !== 2) return;
  const [target_node_id, source_node_id] = selectedNodeIds.value;
  await apiRequest(`/api/v1/explorations/${activeExpId.value}/graph/merge`, {
    method: "POST",
    body: { target_node_id, source_node_id },
  });
  ElMessage.success("已合并页面节点并记录指纹别名");
  selectedNodeIds.value = [];
  await loadGraph();
}

async function splitMergedNode(nodeId: string) {
  if (!activeExpId.value) return;
  await apiRequest(`/api/v1/explorations/${activeExpId.value}/graph/split`, {
    method: "POST",
    body: { node_id: nodeId },
  });
  ElMessage.success("已拆分恢复节点");
  await loadGraph();
}

async function sendControl(command: "PAUSE" | "RESUME" | "STOP") {
  if (!activeExpId.value) return;
  await apiRequest(`/api/v1/explorations/${activeExpId.value}/control`, {
    method: "POST",
    body: { command },
  });
  ElMessage.success(`已发送 ${command} 指令`);
  await loadExplorations();
}

async function loadDeviceInstalledPackages() {
  if (!newForm.device_id) return;
  loadingInstalledPkgs.value = true;
  try {
    const res = await apiRequest(`/api/v1/devices/${newForm.device_id}/actions/list_packages`, {
      method: "POST",
      body: {},
    });
    const d = res?.data || {};
    installedPackages.third_party = d.third_party || [];
    installedPackages.common = d.common || ["com.android.settings", "com.android.chrome"];
  } catch {
    // Device may be offline or busy; keep manual input available
  } finally {
    loadingInstalledPkgs.value = false;
  }
}

function onExploreDeviceChanged() {
  if (newForm.source_type === "INSTALLED") {
    void loadDeviceInstalledPackages();
  }
}

function onSourceTypeChanged(val: string) {
  if (val === "REPO") {
    newForm.install_strategy = "UPGRADE_INSTALL";
  } else if (val === "URL") {
    newForm.install_strategy = "UPGRADE_INSTALL";
  } else {
    newForm.install_strategy = "LAUNCH_ONLY";
    void loadDeviceInstalledPackages();
  }
}

function onRepoPackageSelected(pkgId: string) {
  const found = repoPackages.value.find((p) => p.id === pkgId);
  if (found) {
    newForm.app_id_str = found.app_id;
  }
}

async function openNewDialog() {
  showNewDialog.value = true;
  newForm.name = `智能建模 ${new Date().toLocaleTimeString()}`;
  const [dRes, aRes, cRes, eRes, accRes] = await Promise.all([
    apiRequest("/api/v1/devices"),
    apiRequest("/api/v1/apps", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/cases", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/env-credentials", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/accounts", { query: { project_id: store.currentProjectId } }),
  ]);
  devices.value = dRes.items || [];
  projectCases.value = cRes.items || [];
  projectEnvCreds.value = eRes.items || [];
  projectAccounts.value = accRes.items || [];

  const flatPkgs: any[] = [];
  for (const app of aRes.items || []) {
    for (const v of app.versions || []) {
      flatPkgs.push({
        id: v.id,
        app_name: app.name,
        app_id: app.app_id,
        version_name: v.version_name,
      });
    }
  }
  repoPackages.value = flatPkgs;

  const onlineIdle = devices.value.find((d) => d.status === "IDLE") || devices.value[0];
  if (onlineIdle && !newForm.device_id) newForm.device_id = onlineIdle.id;

  // Smart default: if project already has APK packages in 应用中心, default to REPO; otherwise INSTALLED & fetch device apps
  if (flatPkgs.length && !newForm.package_id && !newForm.app_id_str) {
    newForm.source_type = "REPO";
    newForm.package_id = flatPkgs[0].id;
    newForm.app_id_str = flatPkgs[0].app_id;
    newForm.install_strategy = "UPGRADE_INSTALL";
  } else if (newForm.source_type === "INSTALLED" && newForm.device_id) {
    void loadDeviceInstalledPackages();
  }
}

async function createExploration() {
  if (!newForm.device_id) {
    ElMessage.warning("请选择目标设备");
    return;
  }
  if (newForm.source_type === "REPO" && !newForm.package_id) {
    ElMessage.warning("请从应用中心选择被测安装包");
    return;
  }
  if (newForm.source_type === "URL" && !newForm.package_url.trim()) {
    ElMessage.warning("请填写远程 APK 下载 URL");
    return;
  }
  if (newForm.source_type === "INSTALLED" && !newForm.app_id_str.trim()) {
    ElMessage.warning("请选择或输入设备已装应用包名");
    return;
  }
  creatingExp.value = true;
  try {
    const created = await apiRequest("/api/v1/explorations", {
      method: "POST",
      body: {
        project_id: store.currentProjectId,
        device_id: newForm.device_id,
        name: newForm.name,
        source_type: newForm.source_type,
        package_id: newForm.source_type === "REPO" ? newForm.package_id : null,
        package_url: newForm.source_type === "URL" ? newForm.package_url.trim() : null,
        install_strategy: newForm.source_type === "INSTALLED" ? "LAUNCH_ONLY" : newForm.install_strategy,
        app_id_str: newForm.source_type === "INSTALLED" ? newForm.app_id_str.trim() : newForm.app_id_str,
        test_intent: newForm.test_intent,
        login_case_id: newForm.login_case_id || null,
        account_id: newForm.account_id || null,
        env_credential_id: newForm.env_credential_id || null,
        max_steps: newForm.max_steps,
        max_duration_min: newForm.max_duration_min,
      },
    });
    showNewDialog.value = false;
    activeExpId.value = created.id;
    ElMessage.success("智能建模探索任务已启动");
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "启动探索失败");
  } finally {
    creatingExp.value = false;
  }
}

function onDraftSelection(rows: any[]) {
  selectedDraftRows.value = rows;
}

function openBatchAdoptDialog() {
  if (!selectedAdoptableDrafts.value.length) {
    ElMessage.warning("请先勾选至少 1 条未采纳的草稿");
    return;
  }
  showBatchAdoptDialog.value = true;
}

async function confirmBatchAdopt() {
  const prefix = batchAdoptForm.key_prefix.trim();
  if (!/^[A-Za-z0-9_]{2,32}$/.test(prefix)) {
    ElMessage.warning("用例 Key 前缀需为 2-32 位字母、数字或下划线");
    return;
  }
  const ids = selectedAdoptableDrafts.value.map((r) => r.id);
  if (!ids.length) return;
  batchAdopting.value = true;
  try {
    const tags = batchAdoptForm.tagsText
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);
    const res = await apiRequest("/api/v1/drafts/batch-adopt", {
      method: "POST",
      body: {
        draft_ids: ids,
        key_prefix: prefix,
        priority: batchAdoptForm.priority,
        tags_json: tags,
      },
    });
    showBatchAdoptDialog.value = false;
    draftTableRef.value?.clearSelection?.();
    selectedDraftRows.value = [];
    if (res.adopted_count > 0) {
      ElMessage.success(
        `批量采纳成功：已启用 ${res.adopted_count} 条正式用例` +
          (res.skipped_count > 0 ? `（跳过 ${res.skipped_count} 条）` : "，可前往「用例中心」查看"),
      );
    } else {
      ElMessage.warning(`未能采纳任何草稿（跳过 ${res.skipped_count} 条，请检查是否缺少断言）`);
    }
    await loadDrafts();
  } catch (err: any) {
    ElMessage.error(err?.message || "批量采纳失败");
  } finally {
    batchAdopting.value = false;
  }
}

async function mergeSelectedDrafts() {
  await apiRequest("/api/v1/drafts/merge", {
    method: "POST",
    body: { draft_ids: selectedDraftIds.value, title: `合并草稿 ${new Date().toLocaleTimeString()}` },
  });
  ElMessage.success("草稿已合并");
  await loadDrafts();
}

function openDraftPreview(row: any) {
  editingDraft.value = { ...row };
  editingDslText.value = JSON.stringify(row.dsl_json, null, 2);
  showDraftDrawer.value = true;
}

async function saveDraft() {
  if (!editingDraft.value) return;
  try {
    const parsed = JSON.parse(editingDslText.value);
    await apiRequest(`/api/v1/drafts/${editingDraft.value.id}`, {
      method: "PATCH",
      body: { title: editingDraft.value.title, dsl_json: parsed },
    });
    ElMessage.success("草稿已更新");
    showDraftDrawer.value = false;
    await loadDrafts();
  } catch (err: any) {
    ElMessage.error(err?.message || "JSON 格式错误或保存失败");
  }
}

function openAdoptDialog(row: any) {
  adoptDraftId.value = row.id;
  adoptForm.case_key = `exp_case_${Date.now().toString().slice(-5)}`;
  adoptForm.priority = "P1";
  showAdoptDialog.value = true;
}

async function openTrialDialog(row: any) {
  trialDraftId.value = row.id;
  showTrialDialog.value = true;
  const dRes = await apiRequest("/api/v1/devices");
  devices.value = dRes.items || [];
  if (devices.value.length && !trialDeviceId.value) trialDeviceId.value = devices.value[0].id;
}

async function confirmTrialRun() {
  if (!trialDraftId.value || !trialDeviceId.value) return;
  await apiRequest(`/api/v1/drafts/${trialDraftId.value}/trial`, {
    method: "POST",
    body: { device_id: trialDeviceId.value },
  });
  showTrialDialog.value = false;
  ElMessage.success("草稿试运行已下发至设备");
  await loadDrafts();
}

async function confirmAdopt() {
  try {
    await apiRequest(`/api/v1/drafts/${adoptDraftId.value}/adopt`, {
      method: "POST",
      body: { case_key: adoptForm.case_key, priority: adoptForm.priority },
    });
    ElMessage.success("草稿已采纳为正式启用用例 (ACTIVE)");
    showAdoptDialog.value = false;
    await loadDrafts();
  } catch (err: any) {
    ElMessage.error(err?.message || "采纳失败");
  }
}

async function deleteDraft(id: string) {
  await apiRequest(`/api/v1/drafts/${id}`, { method: "DELETE" });
  ElMessage.success("草稿已删除");
  await loadDrafts();
}

let wsRefreshTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleWsRefresh(refreshGraph: boolean, refreshDrafts: boolean) {
  if (wsRefreshTimer) return;
  wsRefreshTimer = setTimeout(() => {
    wsRefreshTimer = null;
    void loadExplorations();
    if (refreshGraph && activeTab.value === "graph") void loadGraph();
    if (refreshDrafts) void loadDrafts();
  }, 1000);
}

watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => {
  void loadAll();
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type === "explore.step" || msg.type === "takeover.requested") {
      if (msg.data?.exploration_id === activeExpId.value && (msg.data?.clean_b64 || msg.data?.som_b64)) {
        liveStep.value = {
          ...(liveStep.value || {}),
          ...msg.data,
          clean_b64: msg.data.clean_b64 || liveStep.value?.clean_b64 || "",
          som_b64: msg.data.som_b64 || liveStep.value?.som_b64 || "",
        };
      }
      scheduleWsRefresh(true, false);
    } else if (msg.type === "case.finished" || msg.type === "task.finished") {
      scheduleWsRefresh(false, true);
    }
  });
});
onUnmounted(() => {
  unsubWs?.();
  if (wsRefreshTimer) clearTimeout(wsRefreshTimer);
});
</script>

<style scoped>
.takeover-banner {
  background: #fef3c7;
  border: 1px solid #f59e0b;
  color: #92400e;
  border-radius: 10px;
  padding: 12px 16px;
  margin-bottom: 14px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.exp-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 16px;
}
.exp-item {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
  cursor: pointer;
}
.exp-item.active {
  border-color: var(--brand);
  background: rgba(13, 122, 114, 0.06);
}
.between {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.kpi-4 {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.kpi-box {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
}
.kpi-num {
  font-size: 20px;
  font-weight: 700;
  margin-top: 4px;
}
.dual-img {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.img-panel {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
}
.live-img {
  width: 100%;
  max-height: 460px;
  object-fit: contain;
  margin-top: 6px;
}
.img-empty {
  height: 220px;
  display: grid;
  place-items: center;
  color: var(--ink-tertiary);
  font-size: 12.5px;
}
.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.graph-health-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid var(--border);
}
.health-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.flow-wrap {
  height: 520px;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.node-preview-card {
  margin-top: 10px;
  display: flex;
  gap: 14px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #f8fafc;
}
.node-thumb {
  width: 96px;
  border-radius: 6px;
  border: 1px solid var(--border);
  object-fit: cover;
}
.sub-cell {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.op-row {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 2px;
}
.op-row :deep(.el-button + .el-button) {
  margin-left: 0;
}
.mono-area :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
}
</style>
