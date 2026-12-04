<template>
  <div>
    <div class="page-header">
      <div>
        <h1>{{ caseMeta.title || "用例编辑器" }} <el-tag size="small">v{{ caseMeta.current_version }}</el-tag></h1>
        <p class="sub">可视化拖拽步骤表单 ↔ MobileDSL YAML 实时双向同步，支持真机实时快照取点与版本 Diff 回滚</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="router.push('/cases')">返回列表</el-button>
        <el-button @click="openHistory">版本历史</el-button>
        <el-button @click="openPicker">真机快照取点</el-button>
        <el-button type="warning" plain @click="openEditorDebug">调试运行</el-button>
        <el-button type="success" plain @click="showResultDrawer = true">最新结果/日志</el-button>
        <el-button type="primary" :loading="saving" @click="saveCase">保存新版本</el-button>
      </div>
    </div>

    <div class="editor-grid">
      <!-- 左侧：可视化拖拽步骤列表 -->
      <section class="surface-card">
        <div class="card-top">
          <h3>可视化步骤编排 ({{ formSteps.length }} 步)</h3>
          <el-button size="small" type="primary" plain @click="addStep">+ 添加步骤</el-button>
        </div>

        <el-form inline size="small" style="margin-bottom: 10px">
          <el-form-item label="标题"><el-input v-model="caseMeta.title" style="width: 170px" @change="syncFormToYaml" /></el-form-item>
          <el-form-item label="包名"><el-input v-model="caseMeta.app_id_str" style="width: 150px" @change="syncFormToYaml" /></el-form-item>
          <el-form-item label="优先级">
            <el-select v-model="caseMeta.priority" style="width: 75px">
              <el-option label="P0" value="P0" />
              <el-option label="P1" value="P1" />
              <el-option label="P2" value="P2" />
            </el-select>
          </el-form-item>
        </el-form>

        <draggable v-model="formSteps" item-key="id" handle=".drag-handle" @end="syncFormToYaml">
          <template #item="{ element, index }">
            <div class="step-card">
              <div class="step-head">
                <span class="drag-handle">⋮⋮</span>
                <el-tag size="small" type="info">{{ element.id }}</el-tag>
                <el-select v-model="element.action" size="small" style="width: 150px" @change="syncFormToYaml">
                  <el-option v-for="a in actionOptions" :key="a" :label="a" :value="a" />
                </el-select>
                <el-input v-model="element.desc" size="small" placeholder="步骤说明" style="flex: 1" @change="syncFormToYaml" />
                <el-button size="small" text type="danger" @click="removeStep(index)">删除</el-button>
              </div>
              <div v-if="needsLocator(element.action)" class="step-loc">
                <span class="loc-lbl">定位器：</span>
                <el-select v-model="element._locBy" size="small" style="width: 120px" @change="applyPrimaryLocator(element)">
                  <el-option label="id" value="id" />
                  <el-option label="text" value="text" />
                  <el-option label="text_contains" value="text_contains" />
                  <el-option label="desc" value="desc" />
                  <el-option label="ocr_text" value="ocr_text" />
                </el-select>
                <el-input v-model="element._locVal" size="small" placeholder="定位值" style="flex: 1" @change="applyPrimaryLocator(element)" />
              </div>
              <div v-if="element.action === 'INPUT_TEXT'" class="step-loc">
                <span class="loc-lbl">输入内容：</span>
                <el-input v-model="element.text" size="small" placeholder="支持 {{account.alias.username}}" @change="syncFormToYaml" />
              </div>
              <div v-if="element.action === 'ASSERT_TEXT'" class="step-loc">
                <span class="loc-lbl">期望文本：</span>
                <el-input v-model="element._expectVal" size="small" placeholder="期望包含文本" @change="applyExpect(element)" />
              </div>
              <div v-if="element.action === 'AI_ASSERT'" class="step-loc">
                <span class="loc-lbl">语义断言：</span>
                <el-input v-model="element.prompt" size="small" placeholder="例如：页面顶部显示支付成功且金额为 ¥99" @change="syncFormToYaml" />
              </div>
            </div>
          </template>
        </draggable>
      </section>

      <!-- 右侧：YAML 源码与实时行级校验 -->
      <section class="surface-card">
        <div class="card-top">
          <h3>MobileDSL YAML 源码</h3>
          <div style="display: flex; gap: 8px; align-items: center">
            <el-tag v-if="validation.valid" size="small" type="success">语法与静态校验通过</el-tag>
            <el-tag v-else size="small" type="danger">{{ validation.errors.length }} 处错误（已保护左侧表单）</el-tag>
            <el-button size="small" @click="validateYaml">立即校验</el-button>
          </div>
        </div>

        <el-input v-model="yamlText" type="textarea" :rows="22" class="yaml-box" @input="onYamlInput" />

        <div v-if="validation.errors.length || validation.warnings.length" class="diag-list">
          <div v-for="(err, idx) in validation.errors" :key="`e-${idx}`" class="diag-err">
            第 {{ err.line || "?" }} 行 [{{ err.code }}]：{{ err.message }}
          </div>
          <div v-for="(w, idx) in validation.warnings" :key="`w-${idx}`" class="diag-warn">
            第 {{ w.line || "?" }} 行 [{{ w.code }}]：{{ w.message }}
          </div>
        </div>
      </section>
    </div>

    <!-- 版本历史与 Diff 抽屉 -->
    <el-drawer v-model="showHistory" title="版本历史与 Diff 对比" size="560px">
      <el-table :data="versions" size="small">
        <el-table-column prop="version" label="版本" width="70">
          <template #default="{ row }">v{{ row.version }}</template>
        </el-table-column>
        <el-table-column prop="change_note" label="变更说明" />
        <el-table-column label="操作" width="140">
          <template #default="{ row }">
            <el-button size="small" text @click="diffWithCurrent(row.version)">Diff</el-button>
            <el-button size="small" text type="warning" @click="rollbackVersion(row.version)">回滚</el-button>
          </template>
        </el-table-column>
      </el-table>
      <pre v-if="diffText" class="diff-pre">{{ diffText }}</pre>
    </el-drawer>

    <!-- 真机快照控件树取点弹窗 -->
    <el-dialog v-model="showPicker" title="真机快照控件树取点" width="760px">
      <div style="display: flex; gap: 8px; margin-bottom: 10px">
        <el-select v-model="pickerDeviceId" filterable placeholder="选择在线空闲设备" style="flex: 1">
          <el-option v-for="d in idleDevices" :key="d.id" :label="formatDeviceOptionLabel(d, false)" :value="d.id">
            <div style="line-height: 1.35; padding: 2px 0">
              <b>{{ formatDeviceTitle(d) }}</b>
              <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ d.serial }}</span>
              <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
            </div>
          </el-option>
        </el-select>
        <el-button type="primary" :loading="snapLoading" @click="fetchSnapshot">抓取当前屏幕快照</el-button>
      </div>
      <div v-if="snapshot" class="picker-grid">
        <img :src="`data:image/jpeg;base64,${snapshot.screenshot_b64}`" class="snap-img" />
        <div class="node-list">
          <div v-for="(n, idx) in flatNodes" :key="idx" class="node-row" @click="pickNode(n)">
            <div><b>{{ n.text || n.desc || n.id || n.cls }}</b></div>
            <div class="sub-cell">id: {{ n.id || "—" }} · clickable: {{ n.clickable }}</div>
          </div>
        </div>
      </div>
    </el-dialog>

    <!-- 编辑器内单条调试运行弹窗 -->
    <el-dialog v-model="showDebugDialog" title="单条调试运行" width="480px">
      <el-form label-width="96px">
        <el-form-item label="目标设备" required>
          <el-select v-model="debugDeviceId" filterable style="width: 100%" placeholder="选择在线设备">
            <el-option v-for="d in allDevices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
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
        <el-button @click="showDebugDialog = false">取消</el-button>
        <el-button type="primary" :loading="debugRunning" @click="confirmEditorDebug">立即调试</el-button>
      </template>
    </el-dialog>

    <!-- 用例最新执行结果、步骤截图与日志抽屉 -->
    <CaseRunResultDrawer
      v-model="showResultDrawer"
      mode="case"
      :target-id="caseId"
      :title="caseMeta.title"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import draggable from "vuedraggable";
import * as yaml from "js-yaml";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { useAppStore } from "../stores/app";
import CaseRunResultDrawer from "../components/CaseRunResultDrawer.vue";
import {
  formatDeviceConfigSummary,
  formatDeviceOptionLabel,
  formatDeviceTitle,
} from "../utils/device";

const route = useRoute();
const router = useRouter();
const store = useAppStore();
const caseId = String(route.params.id);

const caseMeta = reactive<any>({
  case_key: "",
  title: "",
  app_id_str: "com.example.app",
  priority: "P1",
  status: "DRAFT",
  current_version: 1,
  dataset_id: null,
});
const yamlText = ref("");
const formSteps = ref<any[]>([]);
const saving = ref(false);
const validation = reactive<{ valid: boolean; errors: any[]; warnings: any[] }>({
  valid: true,
  errors: [],
  warnings: [],
});

const showHistory = ref(false);
const versions = ref<any[]>([]);
const diffText = ref("");

const showPicker = ref(false);
const idleDevices = ref<any[]>([]);
const pickerDeviceId = ref("");
const snapLoading = ref(false);
const snapshot = ref<any>(null);
const flatNodes = ref<any[]>([]);

const showResultDrawer = ref(false);
const showDebugDialog = ref(false);
const allDevices = ref<any[]>([]);
const debugDeviceId = ref("");
const debugRunning = ref(false);

async function openEditorDebug() {
  showDebugDialog.value = true;
  const dRes = await apiRequest("/api/v1/devices");
  allDevices.value = dRes.items || [];
  const idle = allDevices.value.find((d) => d.status === "IDLE") || allDevices.value[0];
  if (idle && !debugDeviceId.value) debugDeviceId.value = idle.id;
}

async function confirmEditorDebug() {
  if (!debugDeviceId.value) {
    ElMessage.warning("请选择目标设备");
    return;
  }
  debugRunning.value = true;
  try {
    await apiRequest(`/api/v1/cases/${caseId}/debug-run`, {
      method: "POST",
      body: { device_id: debugDeviceId.value },
    });
    showDebugDialog.value = false;
    ElMessage.success("调试运行已派发至设备");
    showResultDrawer.value = true;
  } catch (err: any) {
    ElMessage.error(err?.message || "调试派发失败");
  } finally {
    debugRunning.value = false;
  }
}

const actionOptions = [
  "LAUNCH_APP",
  "STOP_APP",
  "TAP",
  "DOUBLE_TAP",
  "LONG_PRESS",
  "INPUT_TEXT",
  "CLEAR_TEXT",
  "SWIPE",
  "PRESS_KEY",
  "WAIT",
  "WAIT_FOR",
  "WAIT_GONE",
  "TAP_IF_EXISTS",
  "EXTRACT_TEXT",
  "ASSERT_EXISTS",
  "ASSERT_NOT_EXISTS",
  "ASSERT_TEXT",
  "ASSERT_PAGE",
  "AI_ASSERT",
];

function needsLocator(action: string) {
  return [
    "TAP",
    "DOUBLE_TAP",
    "LONG_PRESS",
    "INPUT_TEXT",
    "WAIT_FOR",
    "WAIT_GONE",
    "TAP_IF_EXISTS",
    "EXTRACT_TEXT",
    "ASSERT_EXISTS",
    "ASSERT_NOT_EXISTS",
    "ASSERT_TEXT",
  ].includes(action);
}

function hydrateFormFromYaml(raw: string) {
  try {
    const doc: any = yaml.load(raw);
    if (!doc || typeof doc !== "object") return;
    caseMeta.app_id_str = doc.app_id || caseMeta.app_id_str;
    const steps: any[] = Array.isArray(doc.steps) ? doc.steps : [];
    formSteps.value = steps.map((s: any, idx: number) => {
      const firstLoc = Array.isArray(s.locators) && s.locators[0] ? s.locators[0] : { by: "text", value: "" };
      return {
        ...s,
        id: s.id || `s${idx + 1}`,
        _locBy: firstLoc.by || "text",
        _locVal: firstLoc.value ?? "",
        _expectVal: s.expect?.value ?? "",
      };
    });
  } catch {
    // Keep existing left-hand form intact when YAML is invalid (FR-F05-03)
  }
}

function syncFormToYaml() {
  const cleanSteps = formSteps.value.map((s) => {
    const out: any = { id: s.id, action: s.action, desc: s.desc || "" };
    if (needsLocator(s.action) && s._locVal) {
      out.locators = [{ by: s._locBy || "text", value: s._locVal }];
    } else if (Array.isArray(s.locators) && s.locators.length) {
      out.locators = s.locators;
    }
    if (s.text !== undefined && s.action === "INPUT_TEXT") out.text = s.text;
    if (s.action === "ASSERT_TEXT") out.expect = { mode: "contains", value: s._expectVal || "" };
    if (s.action === "AI_ASSERT") out.prompt = s.prompt || s.desc || "验证页面状态";
    if (s.duration_ms) out.duration_ms = s.duration_ms;
    return out;
  });
  const doc = {
    dsl_version: "1.0",
    case_id: caseMeta.case_key || caseId,
    title: caseMeta.title || "未命名用例",
    app_id: caseMeta.app_id_str || "com.example.app",
    steps: cleanSteps,
  };
  yamlText.value = yaml.dump(doc, { noRefs: true, lineWidth: 120 });
  void validateYaml();
}

function applyPrimaryLocator(step: any) {
  step.locators = step._locVal ? [{ by: step._locBy, value: step._locVal }] : [];
  syncFormToYaml();
}

function applyExpect(step: any) {
  step.expect = { mode: "contains", value: step._expectVal };
  syncFormToYaml();
}

function addStep() {
  formSteps.value.push({
    id: `s${formSteps.value.length + 1}`,
    action: "TAP",
    desc: "点击按钮",
    _locBy: "text",
    _locVal: "",
    _expectVal: "",
  });
  syncFormToYaml();
}

function removeStep(idx: number) {
  formSteps.value.splice(idx, 1);
  syncFormToYaml();
}

let validateTimer: number | null = null;
function onYamlInput() {
  if (validateTimer) window.clearTimeout(validateTimer);
  validateTimer = window.setTimeout(() => void validateYaml(), 400);
}

async function validateYaml() {
  const res = await apiRequest("/api/v1/dsl/validate", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      yaml_text: yamlText.value,
      case_id: caseId,
      dataset_id: caseMeta.dataset_id,
    },
  });
  validation.valid = res.valid;
  validation.errors = res.errors || [];
  validation.warnings = res.warnings || [];
  if (res.valid) {
    hydrateFormFromYaml(yamlText.value);
  }
}

async function loadCase() {
  const res = await apiRequest(`/api/v1/cases/${caseId}`);
  Object.assign(caseMeta, res);
  yamlText.value = res.yaml_text || "";
  hydrateFormFromYaml(yamlText.value);
  await validateYaml();
}

async function saveCase() {
  saving.value = true;
  try {
    const res = await apiRequest(`/api/v1/cases/${caseId}`, {
      method: "PUT",
      body: {
        title: caseMeta.title,
        app_id_str: caseMeta.app_id_str,
        priority: caseMeta.priority,
        status: caseMeta.status,
        dataset_id: caseMeta.dataset_id,
        yaml_text: yamlText.value,
        change_note: "编辑器保存",
      },
    });
    caseMeta.current_version = res.current_version;
    ElMessage.success(`已保存至 v${res.current_version}`);
  } catch (err: any) {
    ElMessage.error(err?.message || "保存失败");
  } finally {
    saving.value = false;
  }
}

async function openHistory() {
  showHistory.value = true;
  diffText.value = "";
  const res = await apiRequest(`/api/v1/cases/${caseId}/versions`);
  versions.value = res.items || [];
}

async function diffWithCurrent(v: number) {
  const res = await apiRequest(`/api/v1/cases/${caseId}/versions/diff`, {
    query: { from_version: v, to_version: caseMeta.current_version },
  });
  diffText.value = res.unified_diff || "两个版本内容完全一致";
}

async function rollbackVersion(v: number) {
  const res = await apiRequest(`/api/v1/cases/${caseId}/rollback`, {
    method: "POST",
    body: { target_version: v },
  });
  ElMessage.success(`已回滚 v${v} 并生成 v${res.current_version}`);
  showHistory.value = false;
  await loadCase();
}

async function openPicker() {
  showPicker.value = true;
  const res = await apiRequest("/api/v1/devices");
  idleDevices.value = (res.items || []).filter((d: any) => d.status === "IDLE");
  if (idleDevices.value.length && !pickerDeviceId.value) {
    pickerDeviceId.value = idleDevices.value[0].id;
  }
}

function flatten(node: any, acc: any[] = []) {
  if (!node) return acc;
  if (node.visible !== false && (node.text || node.id || node.desc)) acc.push(node);
  for (const ch of node.children || []) flatten(ch, acc);
  return acc;
}

async function fetchSnapshot() {
  if (!pickerDeviceId.value) return;
  snapLoading.value = true;
  try {
    snapshot.value = await apiRequest(`/api/v1/devices/${pickerDeviceId.value}/snapshot`);
    flatNodes.value = flatten(snapshot.value.hierarchy).slice(0, 80);
  } catch (err: any) {
    ElMessage.error(err?.message || "抓取快照失败");
  } finally {
    snapLoading.value = false;
  }
}

function pickNode(node: any) {
  const by = node.id ? "id" : node.text ? "text" : "desc";
  const val = node.id || node.text || node.desc;
  formSteps.value.push({
    id: `s${formSteps.value.length + 1}`,
    action: "TAP",
    desc: `点击 ${node.text || node.id || "控件"}`,
    _locBy: by,
    _locVal: val,
    _expectVal: "",
  });
  syncFormToYaml();
  showPicker.value = false;
  ElMessage.success(`已追加步骤：${by}=${val}`);
}

onMounted(() => void loadCase());
</script>

<style scoped>
.editor-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.card-top h3 {
  margin: 0;
  font-size: 14.5px;
}
.step-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
  background: #fff;
}
.step-head {
  display: flex;
  align-items: center;
  gap: 6px;
}
.drag-handle {
  cursor: grab;
  color: var(--ink-tertiary);
  user-select: none;
}
.step-loc {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}
.loc-lbl {
  font-size: 12px;
  color: var(--ink-secondary);
  width: 64px;
}
.yaml-box :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12.5px;
}
.diag-list {
  margin-top: 10px;
  font-size: 12px;
}
.diag-err {
  color: #dc2626;
  padding: 3px 0;
}
.diag-warn {
  color: #d97706;
  padding: 3px 0;
}
.diff-pre {
  margin-top: 12px;
  background: #0f172a;
  color: #e2e8f0;
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
  overflow-x: auto;
}
.picker-grid {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: 14px;
}
.snap-img {
  width: 100%;
  border-radius: 8px;
  border: 1px solid var(--border);
}
.node-list {
  max-height: 440px;
  overflow-y: auto;
}
.node-row {
  padding: 8px;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
}
.node-row:hover {
  background: #f8fafc;
}
.sub-cell {
  font-size: 11.5px;
  color: var(--ink-tertiary);
}
</style>
