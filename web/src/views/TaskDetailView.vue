<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ task?.name || "任务详情" }} <el-tag size="small" :type="statusTag(task?.status)">{{ task?.status }}</el-tag></h1>
        <p class="sub">多维筛选、折叠式数据集矩阵与三栏步级证据排查（±1s 精确时间窗日志）</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="router.push('/tasks')">返回任务列表</el-button>
        <el-button v-if="task?.status === 'PENDING' || task?.status === 'RUNNING'" type="danger" plain @click="cancelTask">
          取消任务
        </el-button>
        <el-button type="primary" @click="loadAll">刷新</el-button>
      </div>
    </div>

    <!-- 顶部质量指标卡 -->
    <div class="kpi-grid">
      <div class="surface-card">
        <div class="kpi-lbl">质量分 / 发版风险</div>
        <div class="kpi-val">{{ task?.stats_json?.score ?? "—" }}</div>
        <div class="kpi-sub">风险等级：{{ task?.stats_json?.risk_level || "待评估" }}</div>
      </div>
      <div class="surface-card">
        <div class="kpi-lbl">有效通过率</div>
        <div class="kpi-val">
          {{ task?.stats_json?.pass_rate != null ? `${Math.round(task.stats_json.pass_rate * 100)}%` : "—" }}
        </div>
        <div class="kpi-sub">
          通过 {{ task?.stats_json?.passed ?? 0 }} · 失败 {{ task?.stats_json?.failed ?? 0 }} · 跳过 {{ task?.stats_json?.skipped ?? 0 }}
        </div>
      </div>
      <div class="surface-card">
        <div class="kpi-lbl">P0 严重缺陷</div>
        <div class="kpi-val" :style="{ color: (task?.stats_json?.p0_bugs || 0) > 0 ? '#dc2626' : '#059669' }">
          {{ task?.stats_json?.p0_bugs ?? 0 }}
        </div>
        <div class="kpi-sub">规则决定结果 · AI 仅给建议</div>
      </div>
      <div class="surface-card">
        <div class="kpi-lbl">LLM 调用与成本</div>
        <div class="kpi-val">{{ task?.ai_calls ?? 0 }} 次</div>
        <div class="kpi-sub">Token {{ task?.token_total ?? 0 }} · ¥{{ (task?.cost_total ?? 0).toFixed(4) }}</div>
      </div>
    </div>

    <!-- 规则聚类提示 -->
    <section v-if="clusters.length" class="surface-card" style="margin-bottom: 14px">
      <div class="card-top"><h3>失败规则聚类</h3></div>
      <div style="display: flex; flex-wrap: wrap; gap: 8px">
        <el-tag
          v-for="(cl, idx) in clusters"
          :key="idx"
          type="danger"
          effect="plain"
          style="cursor: pointer"
          @click="filter.category = cl.category; loadCaseRuns()"
        >
          {{ cl.title }}
        </el-tag>
      </div>
    </section>

    <!-- 视图切换：列表 vs 折叠数据集矩阵 (Q7) -->
    <el-tabs v-model="viewMode" class="surface-card">
      <el-tab-pane label="用例执行列表（七维筛选）" name="list">
        <div class="toolbar">
          <el-select v-model="filter.status" placeholder="结果状态" clearable style="width: 140px" @change="loadCaseRuns">
            <el-option v-for="s in ['PASSED', 'HEALED_PASS', 'FAILED', 'BLOCKED', 'SKIPPED', 'RUNNING', 'QUEUED']" :key="s" :label="s" :value="s" />
          </el-select>
          <el-select v-model="filter.category" placeholder="归因类别" clearable style="width: 150px" @change="loadCaseRuns">
            <el-option v-for="c in ['PRODUCT_BUG', 'SCRIPT_OUTDATED', 'ENV_ISSUE', 'DATA_ISSUE', 'UNKNOWN']" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="filter.device_id" filterable placeholder="设备" clearable style="width: 260px" @change="loadCaseRuns">
            <el-option v-for="d in matrixDevices" :key="d.id" :label="d.model" :value="d.id" />
          </el-select>
          <el-checkbox v-model="filter.flaky_only" @change="loadCaseRuns">仅看 Flaky</el-checkbox>
        </div>

        <el-table :data="caseRuns" size="small" empty-text="暂无用例执行记录">
          <el-table-column label="用例" min-width="200">
            <template #default="{ row }">
              <el-link type="primary" @click="openInspector(row)">{{ row.case_title || row.case_key }}</el-link>
              <el-tag v-if="row.is_suite_setup" size="small" type="info" style="margin-left: 6px">前置</el-tag>
              <el-tag v-if="row.data_row_index != null" size="small" style="margin-left: 6px">
                行 #{{ row.data_row_index + 1 }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="device_model" label="设备与配置" min-width="220" />
          <el-table-column prop="status" label="状态" width="120">
            <template #default="{ row }">
              <el-tag size="small" :type="caseTag(row.status)">{{ row.status }}</el-tag>
              <el-tag v-if="row.is_flaky" size="small" type="warning" style="margin-left: 4px">Flaky</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="归因" width="155">
            <template #default="{ row }">
              <el-select
                v-if="row.status === 'FAILED' || row.status === 'BLOCKED'"
                :model-value="row.category"
                size="small"
                placeholder="归因"
                @change="(v: string) => changeCategory(row.id, v)"
              >
                <el-option v-for="c in ['PRODUCT_BUG', 'SCRIPT_OUTDATED', 'ENV_ISSUE', 'DATA_ISSUE', 'UNKNOWN']" :key="c" :label="c" :value="c" />
              </el-select>
              <span v-else class="kpi-sub">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="ai_conclusion" label="结论 / 原因" min-width="220" />
          <el-table-column label="操作" width="240" fixed="right">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="openInspector(row)">三栏排查</el-button>
              <template v-if="row.status === 'HEALED_PASS'">
                <el-button size="small" text type="success" @click="reviewHealed(row, 'ACCEPT')">确认自愈</el-button>
                <el-button size="small" text type="danger" @click="reviewHealed(row, 'REJECT')">判缺陷</el-button>
              </template>
              <el-button v-if="row.status === 'FAILED'" size="small" text type="warning" @click="rerunSingle(row)">
                单条重跑
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="用例 × 设备矩阵（数据集折叠 Q7）" name="matrix">
        <div style="overflow-x: auto">
          <table class="matrix-tbl">
            <thead>
              <tr>
                <th>用例</th>
                <th v-for="d in matrixDevices" :key="d.id">{{ d.model }}</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="row in matrixRows" :key="row.case_id">
                <tr>
                  <td>
                    <button v-if="rowHasFolded(row)" class="exp-btn" @click="toggleExpand(row.case_id)">
                      {{ expandedCases[row.case_id] ? "▾" : "▸" }}
                    </button>
                    <b>{{ row.case_title || row.case_key }}</b>
                    <el-tag v-if="rowHasFolded(row)" size="small" type="info" style="margin-left: 6px">参数化</el-tag>
                  </td>
                  <td v-for="d in matrixDevices" :key="d.id">
                    <div
                      v-if="row.cells[d.id]"
                      class="cell-chip"
                      :class="cellSummaryStatus(row.cells[d.id]).toLowerCase()"
                      @click="onMatrixCellClick(row, row.cells[d.id])"
                    >
                      {{ cellSummaryStatus(row.cells[d.id]) }}
                      <span v-if="row.cells[d.id].row_count > 1">
                        ({{ row.cells[d.id].summary_counts?.PASSED || 0 }}/{{ row.cells[d.id].row_count }})
                      </span>
                    </div>
                  </td>
                </tr>
                <template v-if="rowHasFolded(row) && expandedCases[row.case_id]">
                  <tr v-for="idx in maxDatasetRowCount(row)" :key="`${row.case_id}-r-${idx}`" class="sub-row">
                    <td style="padding-left: 28px">数据集行 #{{ idx }}</td>
                    <td v-for="d in matrixDevices" :key="d.id">
                      <el-link
                        v-if="row.cells[d.id]?.runs[idx - 1]"
                        type="primary"
                        @click="openInspectorById(row.cells[d.id].runs[idx - 1].case_run_id)"
                      >
                        {{ row.cells[d.id].runs[idx - 1].status }}
                      </el-link>
                    </td>
                  </tr>
                </template>
              </template>
            </tbody>
          </table>
        </div>
      </el-tab-pane>

      <el-tab-pane :label="`全流程与 Agent 日志 (${task?.log_total ?? 0})`" name="logs">
        <LogStreamPanel :task-id="taskId" />
      </el-tab-pane>
    </el-tabs>

    <!-- 三栏步级证据排查抽屉 (PRD 6.6 / F09) -->
    <el-drawer v-model="showInspector" :title="`三栏排查 · ${activeCaseRun?.case_title || ''}`" size="88%">
      <div class="tri-grid">
        <div class="tri-col">
          <h4>步骤时间轴 ({{ stepRuns.length }})</h4>
          <div
            v-for="s in stepRuns"
            :key="s.id"
            class="step-item"
            :class="{ active: activeStep?.id === s.id }"
            @click="selectStep(s)"
          >
            <div style="display: flex; justify-content: space-between; align-items: center">
              <span><b>#{{ s.step_order }}</b> {{ s.action }}</span>
              <el-tag size="small" :type="caseTag(s.status)">{{ s.status }}</el-tag>
            </div>
            <div class="kpi-sub">{{ s.desc_text || s.step_id }} · {{ s.duration_ms }}ms</div>
            <div v-if="s.locator_tier" class="kpi-sub">定位：{{ s.locator_tier }} ({{ s.locator_used }})</div>
          </div>
        </div>

        <div class="tri-col">
          <h4>截图与定位证据</h4>
          <template v-if="activeStep">
            <div class="shots-row">
              <div class="shot-box">
                <div class="kpi-sub">动作前</div>
                <img v-if="activeStep.screenshot_before_url" :src="activeStep.screenshot_before_url" class="shot-img" />
                <div v-else class="kpi-sub">无截图</div>
              </div>
              <div class="shot-box">
                <div class="kpi-sub">动作后</div>
                <img v-if="activeStep.screenshot_after_url" :src="activeStep.screenshot_after_url" class="shot-img" />
                <div v-else class="kpi-sub">无截图</div>
              </div>
            </div>
            <div v-if="activeStep.som_image_url" class="diag-block">
              <b>SoM 标注图（Tier 5 / L2）：</b>
              <img :src="activeStep.som_image_url" class="shot-img" style="max-width: 240px; display: block" />
            </div>
            <div v-if="activeStep.heal_suggestion_json" class="diag-block warn">
              <b>Tier 5 自愈建议（置信度 {{ activeStep.heal_suggestion_json.confidence }}）：</b>
              <pre>{{ JSON.stringify(activeStep.heal_suggestion_json.suggested_locators || activeStep.heal_suggestion_json, null, 2) }}</pre>
            </div>
            <div v-if="activeStep.ai_assert_result_json" class="diag-block">
              <b>AI_ASSERT 判定（永不缓存）：</b>
              <div>结果：{{ activeStep.ai_assert_result_json.passed ? "通过" : "失败" }} · 置信度 {{ activeStep.ai_assert_result_json.confidence }}</div>
              <div>{{ activeStep.ai_assert_result_json.reason }}</div>
            </div>
            <div v-if="(activeStep.warnings_json || []).length" class="diag-block warn">
              <b>告警：</b>{{ activeStep.warnings_json.join("；") }}
            </div>
            <div v-if="(activeStep.l1_signals_json || []).length" class="diag-block err">
              <b>L1 检测信号：</b>
              <pre>{{ JSON.stringify(activeStep.l1_signals_json, null, 2) }}</pre>
            </div>
            <div v-if="(activeStep.locator_attempts_json || []).length" class="diag-block">
              <b>定位尝试记录：</b>
              <pre>{{ JSON.stringify(activeStep.locator_attempts_json, null, 2) }}</pre>
            </div>
          </template>
        </div>

        <div class="tri-col">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px">
            <h4 style="margin: 0">日志与控件树</h4>
            <el-radio-group v-model="rightTab" size="small">
              <el-radio-button value="logcat">±1s Logcat</el-radio-button>
              <el-radio-button value="hierarchy">控件树</el-radio-button>
              <el-radio-button value="exec_logs">用例/Agent日志</el-radio-button>
            </el-radio-group>
          </div>
          <pre v-if="rightTab === 'logcat'" class="log-pre">{{ stepLogcat.join("\n") || "当前步骤时间窗内无匹配日志" }}</pre>
          <pre v-else-if="rightTab === 'hierarchy'" class="log-pre">{{ stepHierarchy || "暂无控件树快照" }}</pre>
          <LogStreamPanel v-else :case-run-id="activeCaseRun?.id" compact />
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import LogStreamPanel from "../components/LogStreamPanel.vue";

const route = useRoute();
const router = useRouter();
const taskId = String(route.params.id);

const task = ref<any>(null);
const clusters = ref<any[]>([]);
const caseRuns = ref<any[]>([]);
const matrixDevices = ref<any[]>([]);
const matrixRows = ref<any[]>([]);
const expandedCases = reactive<Record<string, boolean>>({});
const viewMode = ref("list");
const filter = reactive({ status: "", category: "", device_id: "", flaky_only: false });

const showInspector = ref(false);
const activeCaseRun = ref<any>(null);
const stepRuns = ref<any[]>([]);
const activeStep = ref<any>(null);
const rightTab = ref<"logcat" | "hierarchy" | "exec_logs">("logcat");
const stepLogcat = ref<string[]>([]);
const stepHierarchy = ref("");

let unsubWs: (() => void) | null = null;

function statusTag(s?: string): "success" | "warning" | "danger" | "info" {
  if (s === "FINISHED") return "success";
  if (s === "RUNNING" || s === "PENDING") return "warning";
  if (s === "CANCELLED") return "info";
  return "danger";
}

function caseTag(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "PASSED") return "success";
  if (s === "HEALED_PASS" || s === "HEALED" || s === "BLOCKED") return "warning";
  if (s === "FAILED") return "danger";
  return "info";
}

function rowHasFolded(row: any): boolean {
  return Object.values<any>(row.cells || {}).some((c) => c.folded);
}

function cellSummaryStatus(cell: any): string {
  const sc = cell.summary_counts || {};
  if (sc.FAILED) return "FAILED";
  if (sc.BLOCKED) return "BLOCKED";
  if (sc.HEALED_PASS) return "HEALED_PASS";
  if (sc.RUNNING) return "RUNNING";
  if (sc.PASSED) return "PASSED";
  if (sc.SKIPPED) return "SKIPPED";
  return "QUEUED";
}

async function loadCaseRuns() {
  const res = await apiRequest(`/api/v1/tasks/${taskId}/case-runs`, {
    query: {
      status: filter.status || undefined,
      category: filter.category || undefined,
      device_id: filter.device_id || undefined,
      is_flaky: filter.flaky_only ? true : undefined,
    },
  });
  caseRuns.value = res.items || [];
}

async function loadAll() {
  const [tRes, mRes] = await Promise.all([
    apiRequest(`/api/v1/tasks/${taskId}`),
    apiRequest(`/api/v1/tasks/${taskId}/matrix`),
  ]);
  task.value = tRes;
  clusters.value = tRes.summary_json?.clusters || [];
  matrixDevices.value = mRes.devices || [];
  matrixRows.value = mRes.rows || [];
  await loadCaseRuns();
}

function toggleExpand(caseId: string) {
  expandedCases[caseId] = !expandedCases[caseId];
}

function maxDatasetRowCount(row: any): number {
  let mx = 0;
  for (const cell of Object.values<any>(row.cells || {})) {
    mx = Math.max(mx, (cell.runs || []).length);
  }
  return mx;
}

function onMatrixCellClick(row: any, cell: any) {
  if (cell.folded) {
    toggleExpand(row.case_id);
  } else if (cell.runs?.[0]?.case_run_id) {
    void openInspectorById(cell.runs[0].case_run_id);
  }
}

async function openInspectorById(caseRunId: string) {
  const found = caseRuns.value.find((c) => c.id === caseRunId) || { id: caseRunId, case_title: caseRunId };
  await openInspector(found);
}

async function openInspector(cr: any) {
  activeCaseRun.value = cr;
  showInspector.value = true;
  const res = await apiRequest(`/api/v1/case-runs/${cr.id}/step-runs`);
  stepRuns.value = res.items || [];
  if (stepRuns.value.length) {
    await selectStep(stepRuns.value[0]);
  } else {
    activeStep.value = null;
    stepLogcat.value = [];
    stepHierarchy.value = "";
  }
}

async function selectStep(s: any) {
  activeStep.value = s;
  const [logRes, hRes] = await Promise.all([
    apiRequest(`/api/v1/step-runs/${s.id}/logcat`),
    apiRequest(`/api/v1/step-runs/${s.id}/hierarchy`),
  ]);
  stepLogcat.value = logRes.lines || [];
  stepHierarchy.value = typeof hRes.content === "string" ? hRes.content : JSON.stringify(hRes, null, 2);
}

async function changeCategory(caseRunId: string, category: string) {
  await apiRequest(`/api/v1/case-runs/${caseRunId}/category`, {
    method: "PATCH",
    body: { category, note: "任务详情人工调整归因" },
  });
  ElMessage.success("归因类别已更新并写入审计日志");
  await loadCaseRuns();
}

async function rerunSingle(row: any) {
  try {
    await apiRequest(`/api/v1/case-runs/${row.id}/rerun`, { method: "POST" });
    ElMessage.success("该失败用例已重新入队重跑");
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "重跑失败");
  }
}

async function reviewHealed(row: any, decision: "ACCEPT" | "REJECT") {
  try {
    const res = await apiRequest(`/api/v1/case-runs/${row.id}/review`, {
      method: "POST",
      body: { decision, note: decision === "ACCEPT" ? "人工确认正常改版" : "人工判定为产品缺陷" },
    });
    if (decision === "ACCEPT") {
      ElMessage.success(
        res.new_case_version
          ? `已确认自愈通过，并生成用例新版本 v${res.new_case_version}`
          : "已确认自愈通过",
      );
    } else {
      ElMessage.warning("已判定为缺陷并自动写入 Bug 缺陷池");
    }
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "复核失败");
  }
}

async function cancelTask() {
  await apiRequest(`/api/v1/tasks/${taskId}/cancel`, { method: "POST" });
  ElMessage.success("任务已取消，剩余用例记为 SKIPPED");
  await loadAll();
}

onMounted(() => {
  void loadAll();
  unsubWs = uiWs.subscribe((msg) => {
    if ((msg.type?.startsWith("task.") || msg.type === "step.completed") && msg.data?.task_id === taskId) {
      void loadAll();
    }
  });
});
onUnmounted(() => unsubWs?.());
</script>

<style scoped>
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}
.kpi-lbl {
  font-size: 12px;
  color: var(--ink-secondary);
}
.kpi-val {
  font-size: 26px;
  font-weight: 700;
  margin: 4px 0;
}
.kpi-sub {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.card-top h3 {
  margin: 0 0 8px;
  font-size: 14px;
}
.matrix-tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.matrix-tbl th,
.matrix-tbl td {
  border: 1px solid var(--border);
  padding: 8px 10px;
  text-align: left;
}
.exp-btn {
  border: 0;
  background: transparent;
  cursor: pointer;
  font-size: 14px;
  margin-right: 4px;
}
.cell-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.cell-chip.passed {
  background: #dcfce7;
  color: #166534;
}
.cell-chip.failed {
  background: #fee2e2;
  color: #991b1b;
}
.cell-chip.blocked,
.cell-chip.healed_pass {
  background: #fef3c7;
  color: #92400e;
}
.cell-chip.skipped,
.cell-chip.queued,
.cell-chip.running {
  background: #f1f5f9;
  color: #475569;
}
.sub-row td {
  background: #f8fafc;
  font-size: 12px;
}
.tri-grid {
  display: grid;
  grid-template-columns: 280px 1fr 1fr;
  gap: 14px;
  height: calc(100vh - 110px);
}
.tri-col {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  overflow-y: auto;
}
.step-item {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px;
  margin-bottom: 8px;
  cursor: pointer;
}
.step-item.active {
  border-color: var(--brand);
  background: rgba(13, 122, 114, 0.06);
}
.shots-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 10px;
}
.shot-img {
  width: 100%;
  border-radius: 6px;
  border: 1px solid var(--border);
  margin-top: 4px;
}
.diag-block {
  font-size: 12px;
  padding: 8px;
  border-radius: 6px;
  background: #f8fafc;
  margin-bottom: 8px;
}
.diag-block.warn {
  background: #fffbeb;
  color: #92400e;
}
.diag-block.err {
  background: #fef2f2;
  color: #991b1b;
}
.log-pre {
  background: #0f172a;
  color: #cbd5e1;
  padding: 10px;
  border-radius: 6px;
  font-size: 11.5px;
  max-height: calc(100vh - 190px);
  overflow: auto;
  white-space: pre-wrap;
}
</style>
