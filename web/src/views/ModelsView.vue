<template>
  <div>
    <div class="page-header">
      <div>
        <h1>AI 模型与调用成本 <el-tag size="small" type="primary">当前项目专属（跨项目隔离）</el-tag></h1>
        <p class="sub">管理当前项目专属的视觉大模型、坐标可视化校准、四 Agent 主备路由及调用成本账单</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadAll">刷新</el-button>
        <el-button type="primary" @click="openCreateDialog">+ 接入新模型供应商</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <!-- 1. 模型池与坐标校准 -->
      <el-tab-pane label="模型供应商与坐标校准" name="models">
        <div class="model-grid">
          <article v-for="m in models" :key="m.id" class="model-card">
            <div class="between">
              <b>{{ m.name }}</b>
              <div style="display: flex; gap: 4px">
                <el-tag :type="m.is_coord_verified ? 'success' : 'warning'" size="small">
                  {{ m.is_coord_verified ? "坐标已校准" : "未校准" }}
                </el-tag>
                <el-tag :type="m.last_check_ok === true ? 'success' : m.last_check_ok === false ? 'danger' : 'info'" size="small">
                  {{ m.last_check_ok === true ? `${m.last_latency_ms}ms` : m.last_check_ok === false ? "不可达" : "待测" }}
                </el-tag>
              </div>
            </div>
            <div class="mono meta">{{ m.model_name }} · {{ m.base_url }}</div>
            <div style="display: flex; gap: 6px; flex-wrap: wrap">
              <el-tag size="small" effect="plain">coord: {{ m.coord_mode }}</el-tag>
              <el-tag size="small" effect="plain">{{ m.is_local ? "本地模型" : "云端 API" }}</el-tag>
              <el-tag size="small" effect="plain">单价: ¥{{ m.input_price_per_1k }}/{{ m.output_price_per_1k }} /1K</el-tag>
            </div>
            <div class="between" style="margin-top: 8px">
              <div style="display: flex; gap: 6px; flex-wrap: wrap">
                <el-button size="small" type="primary" plain :loading="testingId === m.id" @click="testModel(m.id)">
                  连通性
                </el-button>
                <el-button size="small" plain @click="openEditDialog(m)">
                  编辑
                </el-button>
                <el-button size="small" type="warning" plain @click="openCoordDialog(m)">
                  坐标校准
                </el-button>
              </div>
              <el-button size="small" type="danger" text @click="deleteModel(m.id)">移除</el-button>
            </div>
          </article>
        </div>
      </el-tab-pane>

      <!-- 2. 四 Agent 路由配置 (主备切换 AC-F10-02，按项目隔离) -->
      <el-tab-pane label="四 Agent 项目主备路由" name="agents">
        <el-table :data="agents" size="small">
          <el-table-column prop="agent_name" label="Agent" width="160">
            <template #default="{ row }"><b>{{ row.agent_name }}</b></template>
          </el-table-column>
          <el-table-column label="主模型" min-width="200">
            <template #default="{ row }">
              <el-select v-model="row.primary_model_id" size="small" style="width: 100%" placeholder="选择主模型">
                <el-option v-for="m in models" :key="m.id" :label="`${m.name} (${m.model_name})`" :value="m.id" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="备用模型（主模型失败自动切换）" min-width="200">
            <template #default="{ row }">
              <el-select v-model="row.backup_model_id" clearable size="small" style="width: 100%" placeholder="可选备用模型">
                <el-option v-for="m in models" :key="m.id" :label="`${m.name} (${m.model_name})`" :value="m.id" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="温度" width="110">
            <template #default="{ row }">
              <el-input-number v-model="row.temperature" :min="0" :max="1" :step="0.1" size="small" controls-position="right" style="width: 86px" />
            </template>
          </el-table-column>
          <el-table-column label="Max Tokens" width="130">
            <template #default="{ row }">
              <el-input-number v-model="row.max_tokens" :min="128" :max="8192" :step="128" size="small" controls-position="right" style="width: 106px" />
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" type="primary" text @click="saveAgentRoute(row)">保存</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 3. 调用成本统计与日志明细 -->
      <el-tab-pane label="调用日志与成本统计" name="cost">
        <div class="toolbar">
          <el-radio-group v-model="statsGroupBy" size="small" @change="loadStats">
            <el-radio-button value="agent">按 Agent</el-radio-button>
            <el-radio-button value="model">按模型</el-radio-button>
            <el-radio-button value="date">按日期</el-radio-button>
            <el-radio-button value="task">按任务</el-radio-button>
          </el-radio-group>
          <div class="cost-summary" v-if="stats">
            <span>总调用 <b>{{ stats.total_calls }}</b> 次</span>
            <span>主备切换 <b>{{ stats.total_failovers }}</b> 次</span>
            <span>总 Token <b>{{ stats.total_tokens }}</b></span>
            <span>累计费用 <b>¥{{ stats.total_cost.toFixed(4) }}</b></span>
          </div>
        </div>

        <el-table :data="stats?.breakdown || []" size="small" style="margin-bottom: 16px">
          <el-table-column prop="key" label="分组维度" />
          <el-table-column prop="calls" label="调用次数" width="100" />
          <el-table-column prop="failovers" label="主备切换" width="100" />
          <el-table-column prop="input_tokens" label="输入 Token" width="120" />
          <el-table-column prop="output_tokens" label="输出 Token" width="120" />
          <el-table-column label="费用 (¥)" width="110">
            <template #default="{ row }">¥{{ row.cost.toFixed(4) }}</template>
          </el-table-column>
        </el-table>

        <h4 style="margin: 8px 0">最近调用明细</h4>
        <el-table :data="callLogs" size="small" empty-text="当前项目暂无模型调用记录（确定性回归无异常时为 0）">
          <el-table-column prop="agent_name" label="Agent" width="140" />
          <el-table-column prop="model_name" label="模型" width="150" />
          <el-table-column label="状态 / 切换" width="140">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : 'danger'">{{ row.status }}</el-tag>
              <el-tag v-if="row.is_failover" size="small" type="warning" style="margin-left: 4px">Failover</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="Token / 图片" width="150">
            <template #default="{ row }">{{ row.input_tokens }}+{{ row.output_tokens }} · {{ row.image_count }}图</template>
          </el-table-column>
          <el-table-column prop="latency_ms" label="耗时(ms)" width="95" />
          <el-table-column label="费用" width="95">
            <template #default="{ row }">¥{{ row.cost_amount.toFixed(4) }}</template>
          </el-table-column>
          <el-table-column prop="error_message" label="备注 / 错误" min-width="180" />
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- 新增 / 编辑模型弹窗（均支持提交前测试连通性） -->
    <el-dialog v-model="addOpen" :title="editingModelId ? '编辑模型供应商配置' : '接入模型供应商'" width="560px">
      <el-form label-width="110px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="HY 4 Flash" />
        </el-form-item>
        <el-form-item label="Base URL" required>
          <el-input v-model="form.base_url" placeholder="https://api.example.com/v1（兼容带 /chat/completions）" />
        </el-form-item>
        <el-form-item label="模型名" required>
          <el-input v-model="form.model_name" placeholder="hy4-flash" />
        </el-form-item>
        <el-form-item label="API Key">
          <el-input
            v-model="form.api_key"
            type="password"
            show-password
            :placeholder="editingModelId && editingHasApiKey ? '已加密保存（留空保持不变；输入新值则覆盖）' : 'AES-256-GCM 加密存储（本地模型可留空）'"
          />
        </el-form-item>
        <el-form-item label="坐标模式">
          <el-select v-model="form.coord_mode" style="width: 100%">
            <el-option label="normalized_1000 (0–1000)" value="normalized_1000" />
            <el-option label="normalized_1 (0–1)" value="normalized_1" />
            <el-option label="pixel_resized (缩放后像素)" value="pixel_resized" />
            <el-option label="mark_id_only (仅 SoM 编号)" value="mark_id_only" />
          </el-select>
        </el-form-item>
        <el-form-item label="输入/输出单价">
          <div style="display: flex; gap: 8px">
            <el-input-number v-model="form.input_price_per_1k" :min="0" :step="0.001" :precision="4" />
            <el-input-number v-model="form.output_price_per_1k" :min="0" :step="0.001" :precision="4" />
          </div>
        </el-form-item>
        <el-form-item v-if="!editingModelId" label="自动绑定路由">
          <el-checkbox v-model="form.auto_bind_agents">自动绑定为当前项目四 Agent 默认主模型</el-checkbox>
        </el-form-item>
        <el-form-item label="连通性验证">
          <div style="display: flex; flex-direction: column; gap: 8px; width: 100%">
            <div>
              <el-button size="small" type="success" plain :loading="formTesting" @click="testFormConfig">
                测试连通性
              </el-button>
              <span style="font-size: 12px; color: var(--ink-tertiary); margin-left: 8px">
                提交保存前可先验证 Base URL、模型名与 API Key 是否可用
              </span>
            </div>
            <el-alert
              v-if="formTestResult"
              :type="formTestResult.ok ? 'success' : 'error'"
              :closable="false"
              show-icon
              :title="
                formTestResult.ok
                  ? `连通成功 (${formTestResult.latency_ms}ms)：${formTestResult.reply_preview || '响应正常'}`
                  : `连通失败：${formTestResult.error || '请检查地址、模型名或 API Key'}`
              "
            />
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addOpen = false">取消</el-button>
        <el-button type="primary" :loading="savingModel" @click="saveModel">
          {{ editingModelId ? "保存修改" : "保存接入" }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 坐标可视化校准弹窗 (FR-F10-04 / AC-F10-01) -->
    <el-dialog v-model="coordOpen" :title="`坐标可视化校准 · ${coordModel?.name || ''}`" width="680px">
      <div style="display: flex; gap: 8px; margin-bottom: 12px">
        <el-select v-model="coordDeviceId" filterable placeholder="选择在线设备" style="width: 280px">
          <el-option v-for="d in onlineDevices" :key="d.id" :label="formatDeviceOptionLabel(d, false)" :value="d.id">
            <div style="line-height: 1.35; padding: 2px 0">
              <b>{{ formatDeviceTitle(d) }}</b>
              <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ d.serial }}</span>
              <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
            </div>
          </el-option>
        </el-select>
        <el-input v-model="coordPrompt" placeholder="输入页面上的目标元素描述（如：搜索框）" style="flex: 1" />
        <el-button type="primary" :loading="coordLoading" @click="runCoordCheck">定位测试</el-button>
      </div>
      <div v-if="coordResult" class="coord-result">
        <div class="coord-canvas-wrap">
          <img
            v-if="coordResult.screenshot_b64"
            :src="`data:image/jpeg;base64,${coordResult.screenshot_b64}`"
            class="coord-img"
          />
          <div v-if="coordBoxStyle" class="coord-box" :style="coordBoxStyle"></div>
        </div>
        <div style="flex: 1; font-size: 13px">
          <p><b>模型坐标模式：</b>{{ coordResult.coord_mode }}</p>
          <p><b>换算原图框：</b><code>{{ JSON.stringify(coordResult.orig_bbox) }}</code></p>
          <p><b>点击中心：</b><code>{{ JSON.stringify(coordResult.center) }}</code></p>
          <p><b>模型理由：</b>{{ coordResult.reason || coordResult.error }}</p>
          <el-button
            type="success"
            style="margin-top: 12px"
            @click="confirmCoordVerified"
          >
            确认坐标无误，标记已校准（解锁 Tier 5 自愈）
          </el-button>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { useAppStore } from "../stores/app";
import {
  formatDeviceConfigSummary,
  formatDeviceOptionLabel,
  formatDeviceTitle,
} from "../utils/device";

const store = useAppStore();
const activeTab = ref("models");
const models = ref<any[]>([]);
const agents = ref<any[]>([]);
const callLogs = ref<any[]>([]);
const stats = ref<any>(null);
const statsGroupBy = ref<"agent" | "model" | "date" | "task">("agent");

const testingId = ref("");
const addOpen = ref(false);
const editingModelId = ref("");
const editingHasApiKey = ref(false);
const savingModel = ref(false);
const formTesting = ref(false);
const formTestResult = ref<any>(null);
const form = ref({
  name: "",
  base_url: "",
  model_name: "",
  api_key: "",
  coord_mode: "normalized_1000",
  input_price_per_1k: 0.001,
  output_price_per_1k: 0.002,
  auto_bind_agents: true,
});

const coordOpen = ref(false);
const coordModel = ref<any>(null);
const onlineDevices = ref<any[]>([]);
const coordDeviceId = ref("");
const coordPrompt = ref("页面顶部标题或按钮");
const coordLoading = ref(false);
const coordResult = ref<any>(null);

const coordBoxStyle = computed(() => {
  const r = coordResult.value;
  if (!r?.orig_bbox || !r.orig_width || !r.orig_height) return null;
  const [x1, y1, x2, y2] = r.orig_bbox;
  return {
    left: `${(x1 / r.orig_width) * 100}%`,
    top: `${(y1 / r.orig_height) * 100}%`,
    width: `${((x2 - x1) / r.orig_width) * 100}%`,
    height: `${((y2 - y1) / r.orig_height) * 100}%`,
  };
});

async function loadStats() {
  const [sRes, lRes] = await Promise.all([
    apiRequest("/api/v1/model-calls/stats", {
      query: { project_id: store.currentProjectId || undefined, group_by: statsGroupBy.value, days: 30 },
    }),
    apiRequest("/api/v1/model-calls", {
      query: { project_id: store.currentProjectId || undefined, page: 1, size: 30 },
    }),
  ]);
  stats.value = sRes;
  callLogs.value = lRes.items || [];
}

async function loadAll() {
  if (!store.currentProjectId) return;
  const [mRes, aRes] = await Promise.all([
    apiRequest<{ items: any[] }>("/api/v1/models", { query: { project_id: store.currentProjectId } }),
    apiRequest<{ items: any[] }>("/api/v1/agents", { query: { project_id: store.currentProjectId } }),
  ]);
  models.value = mRes.items;
  agents.value = aRes.items;
  await loadStats();
}

async function testModel(id: string) {
  testingId.value = id;
  try {
    const res = await apiRequest(`/api/v1/models/${id}/test`, {
      method: "POST",
      query: { project_id: store.currentProjectId },
    });
    if (res.ok) ElMessage.success(`连通成功 (${res.latency_ms}ms)：${res.reply_preview}`);
    else ElMessage.error({ message: `连通失败：${res.error}`, duration: 6000, showClose: true });
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "测试失败");
  } finally {
    testingId.value = "";
  }
}

function openCreateDialog() {
  editingModelId.value = "";
  editingHasApiKey.value = false;
  formTestResult.value = null;
  form.value = {
    name: "",
    base_url: "",
    model_name: "",
    api_key: "",
    coord_mode: "normalized_1000",
    input_price_per_1k: 0.001,
    output_price_per_1k: 0.002,
    auto_bind_agents: true,
  };
  addOpen.value = true;
}

function openEditDialog(m: any) {
  editingModelId.value = m.id;
  editingHasApiKey.value = !!m.has_api_key;
  formTestResult.value = null;
  form.value = {
    name: m.name || "",
    base_url: m.base_url || "",
    model_name: m.model_name || "",
    api_key: "",
    coord_mode: m.coord_mode || "normalized_1000",
    input_price_per_1k: Number(m.input_price_per_1k ?? 0),
    output_price_per_1k: Number(m.output_price_per_1k ?? 0),
    auto_bind_agents: false,
  };
  addOpen.value = true;
}

async function testFormConfig() {
  if (!form.value.base_url.trim() || !form.value.model_name.trim()) {
    ElMessage.warning("请先填写 Base URL 和模型名");
    return;
  }
  formTesting.value = true;
  formTestResult.value = null;
  try {
    const res = await apiRequest("/api/v1/models/test-config", {
      method: "POST",
      body: {
        base_url: form.value.base_url.trim(),
        model_name: form.value.model_name.trim(),
        api_key: form.value.api_key,
        model_id: editingModelId.value || null,
        project_id: store.currentProjectId || null,
      },
    });
    formTestResult.value = res;
    if (res.ok) ElMessage.success(`连通成功 (${res.latency_ms}ms)`);
    else ElMessage.error(`连通失败：${res.error}`);
  } catch (err: any) {
    formTestResult.value = { ok: false, error: err?.message || "测试请求失败" };
    ElMessage.error(err?.message || "测试失败");
  } finally {
    formTesting.value = false;
  }
}

async function saveModel() {
  if (!form.value.name.trim() || !form.value.base_url.trim() || !form.value.model_name.trim()) {
    ElMessage.warning("请填写名称、Base URL 和模型名");
    return;
  }
  savingModel.value = true;
  try {
    if (editingModelId.value) {
      const patchBody: Record<string, any> = {
        name: form.value.name.trim(),
        base_url: form.value.base_url.trim(),
        model_name: form.value.model_name.trim(),
        coord_mode: form.value.coord_mode,
        input_price_per_1k: form.value.input_price_per_1k,
        output_price_per_1k: form.value.output_price_per_1k,
      };
      if (form.value.api_key) {
        patchBody.api_key = form.value.api_key;
      }
      if (formTestResult.value) {
        patchBody.last_check_ok = !!formTestResult.value.ok;
        patchBody.last_latency_ms = formTestResult.value.latency_ms ?? null;
      }
      await apiRequest(`/api/v1/models/${editingModelId.value}`, {
        method: "PATCH",
        body: patchBody,
      });
      ElMessage.success("模型供应商配置已更新");
    } else {
      await apiRequest("/api/v1/models", {
        method: "POST",
        body: { ...form.value, project_id: store.currentProjectId },
      });
      ElMessage.success("当前项目专属模型供应商已加密保存");
    }
    addOpen.value = false;
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "保存失败");
  } finally {
    savingModel.value = false;
  }
}

async function deleteModel(id: string) {
  await apiRequest(`/api/v1/models/${id}`, { method: "DELETE" });
  ElMessage.success("已移除");
  await loadAll();
}

async function saveAgentRoute(row: any) {
  if (!row.primary_model_id) {
    ElMessage.warning("请先选择主模型");
    return;
  }
  await apiRequest(`/api/v1/agents/${row.agent_name}`, {
    method: "PUT",
    body: {
      project_id: store.currentProjectId,
      primary_model_id: row.primary_model_id,
      backup_model_id: row.backup_model_id || null,
      temperature: row.temperature,
      max_tokens: row.max_tokens,
    },
  });
  ElMessage.success(`${row.agent_name} 项目专属路由已保存`);
}

async function openCoordDialog(m: any) {
  coordModel.value = m;
  coordResult.value = null;
  coordOpen.value = true;
  const dRes = await apiRequest("/api/v1/devices");
  onlineDevices.value = (dRes.items || []).filter((d: any) => d.status !== "OFFLINE");
  if (onlineDevices.value.length) coordDeviceId.value = onlineDevices.value[0].id;
}

async function runCoordCheck() {
  if (!coordModel.value || !coordDeviceId.value) {
    ElMessage.warning("请选择在线设备");
    return;
  }
  coordLoading.value = true;
  try {
    coordResult.value = await apiRequest(`/api/v1/models/${coordModel.value.id}/verify-coord`, {
      method: "POST",
      body: { device_id: coordDeviceId.value, prompt: coordPrompt.value, confirm_verified: false },
    });
  } catch (err: any) {
    ElMessage.error(err?.message || "校准请求失败");
  } finally {
    coordLoading.value = false;
  }
}

async function confirmCoordVerified() {
  if (!coordModel.value) return;
  await apiRequest(`/api/v1/models/${coordModel.value.id}/verify-coord`, {
    method: "POST",
    body: { confirm_verified: true, prompt: coordPrompt.value },
  });
  ElMessage.success("已标记坐标校准通过，该模型可用于 Tier 5 自愈");
  coordOpen.value = false;
  await loadAll();
}

watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => void loadAll());
</script>

<style scoped>
.model-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}
.model-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
}
.between {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.meta {
  font-size: 12px;
  color: var(--ink-tertiary);
  word-break: break-all;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  flex-wrap: wrap;
  gap: 10px;
}
.cost-summary {
  display: flex;
  gap: 14px;
  font-size: 13px;
}
.coord-result {
  display: flex;
  gap: 16px;
}
.coord-canvas-wrap {
  position: relative;
  width: 240px;
  flex-shrink: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
}
.coord-img {
  display: block;
  width: 100%;
}
.coord-box {
  position: absolute;
  border: 2px solid #ef4444;
  background: rgba(239, 68, 68, 0.16);
  pointer-events: none;
}
</style>
