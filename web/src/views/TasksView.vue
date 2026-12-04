<template>
  <div>
    <div class="page-header">
      <div>
        <h1>任务计划</h1>
        <p class="sub">创建多设备并发确定性回归任务与 Cron 定时计划，实时跟踪执行进度、质量分与发版风险</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadAll">刷新</el-button>
        <el-button v-if="activeTab === 'schedules'" type="primary" @click="openScheduleDialog">新建定时计划</el-button>
        <el-button v-else type="primary" @click="openWizard">新建回归任务</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <el-tab-pane label="执行任务列表" name="tasks">
      <el-table :data="tasks" size="small" empty-text="暂无任务，点击右上角「新建回归任务」发起首次回归">
        <el-table-column prop="name" label="任务名称" min-width="200">
          <template #default="{ row }">
            <el-link type="primary" @click="openTaskTarget(row)">{{ row.name }}</el-link>
            <el-tag v-if="row.type === 'EXPLORE'" size="small" type="info" style="margin-left: 6px">探索</el-tag>
            <div class="sub-cell">{{ row.trigger_type }} · {{ row.install_strategy }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="质量分 / 通过率" width="160">
          <template #default="{ row }">
            <template v-if="row.stats_json?.score != null">
              <b>{{ row.stats_json.score }} 分</b> · {{ Math.round((row.stats_json.pass_rate || 0) * 100) }}%
              <div class="sub-cell">风险：{{ row.stats_json.risk_level }}</div>
            </template>
            <span v-else class="sub-cell">统计中</span>
          </template>
        </el-table-column>
        <el-table-column label="用例分布" min-width="180">
          <template #default="{ row }">
            <span class="pill ok">✓ {{ row.stats_json?.passed ?? 0 }}</span>
            <span class="pill err">✕ {{ row.stats_json?.failed ?? 0 }}</span>
            <span class="pill warn">⊘ {{ row.stats_json?.blocked ?? 0 }}</span>
            <span class="pill skip">⏭ {{ row.stats_json?.skipped ?? 0 }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="ai_calls" label="LLM 调用" width="90" />
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="openTaskTarget(row)">
              {{ row.type === "EXPLORE" ? "智能建模" : "详情" }}
            </el-button>
            <el-button
              v-if="row.status === 'PENDING' || row.status === 'RUNNING'"
              size="small"
              text
              type="danger"
              @click="cancelTask(row)"
            >
              取消
            </el-button>
            <el-button size="small" text @click="rerunTask(row)">重跑</el-button>
          </template>
        </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="定时计划 (Cron)" name="schedules">
        <el-table :data="schedules" size="small" empty-text="暂无定时回归计划，支持 5 位 Cron 表达式与时区配置">
          <el-table-column prop="name" label="计划名称" min-width="180" />
          <el-table-column prop="cron_expr" label="Cron 表达式" width="140">
            <template #default="{ row }"><code>{{ row.cron_expr }}</code></template>
          </el-table-column>
          <el-table-column prop="timezone" label="时区" width="130" />
          <el-table-column prop="next_run_at" label="下次执行时间" min-width="180" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_enabled ? 'success' : 'info'" size="small">{{ row.is_enabled ? "启用" : "停用" }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="210">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="runScheduleNow(row.id)">立即执行</el-button>
              <el-button size="small" text @click="toggleSchedule(row.id)">{{ row.is_enabled ? "停用" : "启用" }}</el-button>
              <el-button size="small" text type="danger" @click="deleteSchedule(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="showSchedDialog" title="新建定时回归计划 (Cron)" width="520px">
      <el-form :model="schedForm" label-width="110px">
        <el-form-item label="计划名称"><el-input v-model="schedForm.name" placeholder="每日凌晨冒烟回归" /></el-form-item>
        <el-form-item label="Cron 表达式"><el-input v-model="schedForm.cron_expr" placeholder="0 2 * * *" /></el-form-item>
        <el-form-item label="时区"><el-input v-model="schedForm.timezone" placeholder="Asia/Shanghai" /></el-form-item>
        <el-form-item label="关联测试套件">
          <el-select v-model="schedForm.suite_id" style="width: 100%">
            <el-option v-for="s in suites" :key="s.id" :label="s.name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标设备">
          <el-select v-model="schedForm.device_ids" multiple filterable style="width: 100%">
            <el-option v-for="d in devices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; line-height: 1.35; padding: 2px 0">
                <div>
                  <b>{{ formatDeviceTitle(d) }}</b>
                  <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ deviceConnLabel(d.connection_type) }} · {{ d.serial }}</span>
                  <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
                </div>
                <el-tag size="small" :type="d.status === 'IDLE' ? 'success' : 'warning'">{{ d.status }}</el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showSchedDialog = false">取消</el-button>
        <el-button type="primary" @click="createSchedule">保存计划</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showWizard" title="新建确定性回归任务" width="620px">
      <el-form :model="form" label-width="120px">
        <el-form-item label="任务名称">
          <el-input v-model="form.name" placeholder="例如：v2.4.0 发版回归" />
        </el-form-item>
        <el-form-item label="安装包来源">
          <el-radio-group v-model="form.source_type">
            <el-radio value="INSTALLED">设备已装应用</el-radio>
            <el-radio value="REPO">包库 APK</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.source_type === 'REPO'" label="选择 APK">
          <el-select v-model="form.package_id" clearable style="width: 100%" placeholder="选择安装包">
            <el-option
              v-for="p in packages"
              :key="p.id"
              :label="`v${p.version_name || p.id} (${p.sha256.slice(0, 8)})`"
              :value="p.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="已装应用包名">
          <el-input v-model="form.installed_app_id" placeholder="如 com.example.shop" />
        </el-form-item>
        <el-form-item label="安装策略">
          <el-radio-group v-model="form.install_strategy">
            <el-radio value="LAUNCH_ONLY">仅启动</el-radio>
            <el-radio value="UPGRADE_INSTALL">覆盖安装</el-radio>
            <el-radio value="CLEAN_INSTALL">卸载重装</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="测试套件（可选）">
          <el-select v-model="form.suite_id" clearable style="width: 100%" placeholder="按套件执行（含单次前置用例）">
            <el-option v-for="s in suites" :key="s.id" :label="`${s.name} (${(s.case_ids_json || []).length} 条)`" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="!form.suite_id" label="或直接选用例">
          <el-select v-model="form.case_ids_json" multiple style="width: 100%">
            <el-option v-for="c in cases" :key="c.id" :label="c.title" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标并发设备">
          <el-select v-model="form.device_ids" multiple filterable style="width: 100%" placeholder="可多选设备并发执行">
            <el-option v-for="d in devices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; line-height: 1.35; padding: 2px 0">
                <div>
                  <b>{{ formatDeviceTitle(d) }}</b>
                  <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ deviceConnLabel(d.connection_type) }} · {{ d.serial }}</span>
                  <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
                </div>
                <el-tag size="small" :type="d.status === 'IDLE' ? 'success' : 'warning'">{{ d.status }}</el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item label="白名单凭证 (可选)">
          <el-select v-model="form.env_credential_id" clearable style="width: 100%" placeholder="绑定白名单手机号与固定验证码">
            <el-option v-for="e in envCreds" :key="e.id" :label="`${e.name} (${e.whitelist_account})`" :value="e.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showWizard = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitTask">创建并调度执行</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import { useAppStore } from "../stores/app";
import {
  deviceConnLabel,
  formatDeviceConfigSummary,
  formatDeviceOptionLabel,
  formatDeviceTitle,
} from "../utils/device";

const router = useRouter();
const store = useAppStore();
const activeTab = ref("tasks");
const tasks = ref<any[]>([]);
const schedules = ref<any[]>([]);
const showWizard = ref(false);
const showSchedDialog = ref(false);
const creating = ref(false);

const schedForm = reactive<{ name: string; cron_expr: string; timezone: string; suite_id: string; device_ids: string[] }>({
  name: "",
  cron_expr: "*/30 * * * *",
  timezone: "Asia/Shanghai",
  suite_id: "",
  device_ids: [],
});

const packages = ref<any[]>([]);
const suites = ref<any[]>([]);
const cases = ref<any[]>([]);
const devices = ref<any[]>([]);
const envCreds = ref<any[]>([]);

const form = reactive<{
  name: string;
  source_type: string;
  package_id: string;
  installed_app_id: string;
  install_strategy: string;
  suite_id: string;
  case_ids_json: string[];
  device_ids: string[];
  env_credential_id: string;
}>({
  name: "",
  source_type: "INSTALLED",
  package_id: "",
  installed_app_id: "",
  install_strategy: "LAUNCH_ONLY",
  suite_id: "",
  case_ids_json: [],
  device_ids: [],
  env_credential_id: "",
});

let unsubWs: (() => void) | null = null;

function openTaskTarget(row: any) {
  if (row.type === "EXPLORE") void router.push("/explore");
  else void router.push(`/tasks/${row.id}`);
}

function statusTag(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "FINISHED") return "success";
  if (s === "RUNNING" || s === "PENDING") return "warning";
  if (s === "CANCELLED") return "info";
  return "danger";
}

async function loadTasks() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/tasks", { query: { project_id: store.currentProjectId } });
  tasks.value = res.items || [];
}

async function loadSchedules() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/schedules", { query: { project_id: store.currentProjectId } });
  schedules.value = res.items || [];
}

async function loadAll() {
  await Promise.all([loadTasks(), loadSchedules()]);
}

async function openScheduleDialog() {
  showSchedDialog.value = true;
  const [sRes, dRes] = await Promise.all([
    apiRequest("/api/v1/suites", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/devices"),
  ]);
  suites.value = sRes.items || [];
  devices.value = dRes.items || [];
}

async function createSchedule() {
  await apiRequest("/api/v1/schedules", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      name: schedForm.name,
      cron_expr: schedForm.cron_expr,
      timezone: schedForm.timezone,
      task_template_json: {
        suite_id: schedForm.suite_id || null,
        device_ids: schedForm.device_ids,
      },
    },
  });
  showSchedDialog.value = false;
  ElMessage.success("定时计划已注册至 APScheduler");
  await loadSchedules();
}

async function toggleSchedule(id: string) {
  await apiRequest(`/api/v1/schedules/${id}/toggle`, { method: "POST" });
  await loadSchedules();
}

async function runScheduleNow(id: string) {
  const res = await apiRequest(`/api/v1/schedules/${id}/run-now`, { method: "POST" });
  ElMessage.success(res.task_id ? `已立即触发任务 ${res.task_id.slice(0, 8)}` : "暂无可用设备");
  await loadAll();
}

async function deleteSchedule(id: string) {
  await apiRequest(`/api/v1/schedules/${id}`, { method: "DELETE" });
  ElMessage.success("已删除");
  await loadSchedules();
}

async function openWizard() {
  showWizard.value = true;
  form.name = `回归任务 ${new Date().toLocaleTimeString()}`;
  const [pRes, sRes, cRes, dRes, eRes] = await Promise.all([
    apiRequest("/api/v1/packages", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/suites", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/cases", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/devices"),
    apiRequest("/api/v1/env-credentials", { query: { project_id: store.currentProjectId } }),
  ]);
  packages.value = pRes.items || [];
  suites.value = sRes.items || [];
  cases.value = cRes.items || [];
  devices.value = dRes.items || [];
  envCreds.value = eRes.items || [];
}

async function submitTask() {
  if (!form.device_ids.length) {
    ElMessage.warning("请至少选择一台目标设备");
    return;
  }
  creating.value = true;
  try {
    const created = await apiRequest("/api/v1/tasks", {
      method: "POST",
      body: {
        project_id: store.currentProjectId,
        name: form.name,
        source_type: form.source_type,
        package_id: form.source_type === "REPO" ? form.package_id || null : null,
        installed_app_id: form.installed_app_id,
        install_strategy: form.install_strategy,
        suite_id: form.suite_id || null,
        case_ids_json: form.suite_id ? [] : form.case_ids_json,
        device_ids: form.device_ids,
        env_credential_id: form.env_credential_id || null,
      },
    });
    showWizard.value = false;
    ElMessage.success("任务已提交调度");
    await router.push(`/tasks/${created.id}`);
  } catch (err: any) {
    ElMessage.error(err?.message || "创建任务失败");
  } finally {
    creating.value = false;
  }
}

async function cancelTask(row: any) {
  try {
    await ElMessageBox.confirm("取消后，当前执行中及剩余未执行用例均记为 SKIPPED（不算失败）。确认取消？", "取消任务", {
      type: "warning",
    });
    await apiRequest(`/api/v1/tasks/${row.id}/cancel`, { method: "POST" });
    ElMessage.success("已发送取消指令");
    await loadTasks();
  } catch {
    // cancelled
  }
}

async function rerunTask(row: any) {
  const created = await apiRequest(`/api/v1/tasks/${row.id}/rerun`, { method: "POST" });
  ElMessage.success("已发起重跑");
  await router.push(`/tasks/${created.id}`);
}

watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => {
  void loadAll();
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type?.startsWith("task.")) void loadTasks();
  });
});
onUnmounted(() => unsubWs?.());
</script>

<style scoped>
.sub-cell {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.pill {
  font-size: 12px;
  margin-right: 8px;
  font-weight: 600;
}
.pill.ok {
  color: #059669;
}
.pill.err {
  color: #dc2626;
}
.pill.warn {
  color: #d97706;
}
.pill.skip {
  color: #64748b;
}
</style>
