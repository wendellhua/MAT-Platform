<template>
  <div>
    <div class="page-header">
      <div>
        <h1>平台设置、CI 接口与运维</h1>
        <p class="sub">管理项目 AI 护栏策略、CI API Token 签发吊销、分层产物清理及多项目空间</p>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <!-- 1. 项目策略护栏 -->
      <el-tab-pane label="项目 AI 策略与护栏" name="policy">
        <div v-if="settingsForm" style="max-width: 720px; display: flex; flex-direction: column; gap: 10px">
          <h3 style="margin: 0">当前项目：{{ store.currentProject?.name }}</h3>
          <el-checkbox v-model="settingsForm.heal_enabled">启用 Tier 5 AI 自愈（置信度 ≥ 0.80 且过高危词门禁）</el-checkbox>
          <el-checkbox v-model="settingsForm.l2_enabled">启用 L2 视觉二次确认</el-checkbox>
          <el-checkbox v-model="settingsForm.visual_patrol_enabled">开启关键页面首次视觉巡检</el-checkbox>
          <el-checkbox v-model="settingsForm.local_model_only">仅允许使用本地模型（拦截云端 API）</el-checkbox>
          <el-form label-position="top" style="margin-top: 8px">
            <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px">
              <el-form-item label="单任务 AI 调用上限">
                <el-input-number v-model="settingsForm.ai_call_cap" :min="0" :max="2000" style="width: 100%" />
              </el-form-item>
              <el-form-item label="自愈最低置信度">
                <el-input-number v-model="settingsForm.heal_min_confidence" :min="0.5" :max="1" :step="0.05" :precision="2" style="width: 100%" />
              </el-form-item>
              <el-form-item label="AI 断言最低置信度">
                <el-input-number v-model="settingsForm.assert_min_confidence" :min="0.5" :max="1" :step="0.05" :precision="2" style="width: 100%" />
              </el-form-item>
            </div>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px">
              <el-form-item label="通过用例截图保留天数">
                <el-input-number v-model="settingsForm.passed_artifact_days" :min="0" :max="365" style="width: 100%" />
              </el-form-item>
              <el-form-item label="失败/缺陷证据保留天数">
                <el-input-number v-model="settingsForm.issue_artifact_days" :min="1" :max="365" style="width: 100%" />
              </el-form-item>
            </div>
            <el-form-item label="高危操作护栏词（逗号分隔，自愈与探索命中即拦截）">
              <el-input v-model="highRiskText" placeholder="注销,删除账号,确认支付,立即支付,免密支付,退出登录" />
            </el-form-item>
          </el-form>
          <div>
            <el-button type="primary" @click="saveSettings">保存项目策略</el-button>
          </div>
        </div>
      </el-tab-pane>

      <!-- 2. CI API Token 与触发示例 (FR-F15-02/03) -->
      <el-tab-pane label="CI 接口与 API Token" name="ci">
        <div style="display: flex; gap: 8px; margin-bottom: 12px">
          <el-input v-model="newTokenName" placeholder="输入令牌用途（如：Jenkins-主干回归）" style="width: 280px" />
          <el-button type="primary" @click="createToken">签发新 Token</el-button>
        </div>

        <el-alert
          v-if="lastCreatedToken"
          type="success"
          :closable="true"
          style="margin-bottom: 12px"
          :title="`新签发明文 Token（仅展示这一次，请立即复制保存）：${lastCreatedToken}`"
        />

        <el-table :data="tokens" size="small" empty-text="当前项目暂无 CI API Token">
          <el-table-column prop="name" label="名称" />
          <el-table-column prop="token_prefix" label="前缀">
            <template #default="{ row }"><code>{{ row.token_prefix }}</code></template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="row.is_revoked ? 'danger' : 'success'" size="small">{{ row.is_revoked ? "已吊销" : "有效" }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="last_used_at" label="最近使用" width="180" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button v-if="!row.is_revoked" size="small" text type="danger" @click="revokeToken(row.id)">吊销</el-button>
            </template>
          </el-table-column>
        </el-table>

        <h4 style="margin: 16px 0 8px">CI 短等待 + 轮询脚本示例（PowerShell / Bash 位于 `scripts/ci/`）</h4>
        <pre class="code-pre">pwsh -File scripts/ci/trigger_and_poll.ps1 -ServerUrl "http://127.0.0.1:8000" -ApiToken "&lt;YOUR_TOKEN&gt;" -SuiteId "&lt;SUITE_ID&gt;"</pre>
      </el-tab-pane>

      <!-- 3. 产物分层清理 (FR-F15-04) -->
      <el-tab-pane label="分层产物清理" name="cleanup">
        <p class="sub">
          按项目配置的保留周期清理磁盘文件（仅删除过期截图与控件树压缩包，永久保留数据库 `step_runs` 记录及标记永久保留的 Bug/报告证据）。
        </p>
        <el-button type="warning" :loading="cleaning" @click="runCleanup">立即执行本项目分层清理</el-button>
        <div v-if="cleanupResult" class="clean-box">
          已释放文件 <b>{{ cleanupResult.files_deleted }}</b> 个 ·
          空间 <b>{{ (cleanupResult.bytes_freed / 1024).toFixed(1) }} KB</b> ·
          清理通过步骤 <b>{{ cleanupResult.passed_steps_cleaned }}</b> 条 ·
          清理问题步骤 <b>{{ cleanupResult.issue_steps_cleaned }}</b> 条
        </div>
      </el-tab-pane>

      <!-- 4. 项目管理 (需求4：新建项目必填名称 + 可选上传测试App + 可选大模型配置 + 多项目数据完全隔离) -->
      <el-tab-pane label="项目管理" name="projects">
        <div class="proj-toolbar">
          <div>
            <el-button type="primary" @click="openCreateProjectDialog">+ 新建项目</el-button>
          </div>
          <el-tag type="info" effect="plain">
            数据隔离策略：应用、用例、智能建模、任务、Bug、报告及 AI 模型配置按项目完全隔离；仅设备中心全局共享防资源冲突
          </el-tag>
        </div>
        <el-table :data="store.projects" size="small">
          <el-table-column label="项目名称" min-width="200">
            <template #default="{ row }">
              <b>{{ row.name }}</b>
              <el-tag
                v-if="row.id === store.currentProjectId"
                size="small"
                type="success"
                style="margin-left: 8px"
              >
                当前空间
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="description" label="简介" min-width="220">
            <template #default="{ row }">{{ row.description || "—" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="280" fixed="right">
            <template #default="{ row }">
              <el-button
                size="small"
                text
                type="primary"
                :disabled="row.id === store.currentProjectId"
                @click="switchProject(row.id)"
              >
                {{ row.id === store.currentProjectId ? "已选中" : "切换" }}
              </el-button>
              <el-button size="small" text type="success" @click="goProjectModels(row.id)">模型配置</el-button>
              <el-button size="small" text @click="openEditProjectDialog(row)">编辑</el-button>
              <el-button
                size="small"
                type="danger"
                text
                :disabled="store.projects.length <= 1"
                @click="deleteProject(row)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- 新建项目弹窗（项目名称必填 + 可选上传测试 App + 可选配置专属大模型） -->
    <el-dialog v-model="showProjectDialog" title="新建项目空间" width="600px" destroy-on-close>
      <el-form label-width="115px">
        <el-form-item label="项目名称" required>
          <el-input v-model="projectForm.name" placeholder="请输入项目名称（必填，如：电商 App v5.0）" maxlength="128" show-word-limit />
        </el-form-item>
        <el-form-item label="项目简介">
          <el-input v-model="projectForm.description" type="textarea" :rows="2" placeholder="可选：描述被测业务范围或版本目标" />
        </el-form-item>

        <el-divider content-position="left">可选：初始化被测应用安装包 (.apk)</el-divider>
        <el-form-item label="上传测试 App">
          <div style="display: flex; align-items: center; gap: 10px; width: 100%">
            <input
              ref="apkFileInputRef"
              type="file"
              accept=".apk"
              style="display: none"
              @change="onProjectApkPicked"
            />
            <el-button size="small" @click="apkFileInputRef?.click()">选择 APK 文件</el-button>
            <span v-if="projectApkFile" class="apk-picked">
              {{ projectApkFile.name }} ({{ (projectApkFile.size / 1024 / 1024).toFixed(2) }} MB)
              <el-button size="small" text type="danger" @click="projectApkFile = null">清除</el-button>
            </span>
            <span v-else class="sub">可选填；创建项目后自动上传至该项目专属「应用中心」</span>
          </div>
        </el-form-item>

        <el-divider content-position="left">可选：初始化项目专属大模型配置</el-divider>
        <el-form-item label="启用大模型配置">
          <el-switch v-model="projectForm.enableModel" />
          <span class="sub" style="margin-left: 10px">开启后将为本项目创建独立模型供应商并自动绑定四 Agent 路由</span>
        </el-form-item>
        <template v-if="projectForm.enableModel">
          <el-form-item label="供应商名称" required>
            <el-input v-model="projectForm.model.name" placeholder="如：HY 4 Flash / Qwen-VL" />
          </el-form-item>
          <el-form-item label="Base URL" required>
            <el-input v-model="projectForm.model.base_url" placeholder="https://api.example.com/v1" />
          </el-form-item>
          <el-form-item label="模型名称" required>
            <el-input v-model="projectForm.model.model_name" placeholder="如：hy4-flash / qwen2.5-vl-72b" />
          </el-form-item>
          <el-form-item label="API Key">
            <el-input v-model="projectForm.model.api_key" type="password" show-password placeholder="AES-256-GCM 加密存储（本地模型可留空）" />
          </el-form-item>
          <el-form-item label="坐标模式">
            <el-select v-model="projectForm.model.coord_mode" style="width: 100%">
              <el-option label="normalized_1000 (0–1000)" value="normalized_1000" />
              <el-option label="normalized_1 (0–1)" value="normalized_1" />
              <el-option label="pixel_resized (缩放后像素)" value="pixel_resized" />
              <el-option label="mark_id_only (仅 SoM 编号)" value="mark_id_only" />
            </el-select>
          </el-form-item>
          <el-form-item label="连通性验证">
            <div style="display: flex; flex-direction: column; gap: 8px; width: 100%">
              <div>
                <el-button size="small" type="success" plain :loading="testingProjectModel" @click="testProjectModelConfig">
                  测试连通性
                </el-button>
                <span class="sub" style="margin-left: 8px">创建项目前先验证大模型配置是否正确</span>
              </div>
              <el-alert
                v-if="projectModelTestResult"
                :type="projectModelTestResult.ok ? 'success' : 'error'"
                :closable="false"
                show-icon
                :title="
                  projectModelTestResult.ok
                    ? `连通成功 (${projectModelTestResult.latency_ms}ms)：${projectModelTestResult.reply_preview || '响应正常'}`
                    : `连通失败：${projectModelTestResult.error || '请检查地址、模型名或 API Key'}`
                "
              />
            </div>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="showProjectDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingProject" @click="createProject">创建并切换至该项目</el-button>
      </template>
    </el-dialog>

    <!-- 编辑项目弹窗 -->
    <el-dialog v-model="showEditProjectDialog" title="编辑项目信息" width="460px">
      <el-form label-width="96px">
        <el-form-item label="项目名称" required>
          <el-input v-model="editProjectForm.name" maxlength="128" />
        </el-form-item>
        <el-form-item label="项目简介">
          <el-input v-model="editProjectForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditProjectDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingProject" @click="saveEditProject">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { apiRequest } from "../api/client";
import { useAppStore } from "../stores/app";

const router = useRouter();
const store = useAppStore();
const activeTab = ref("policy");
const settingsForm = ref<Record<string, any> | null>(null);
const highRiskText = ref("");

const showProjectDialog = ref(false);
const creatingProject = ref(false);
const testingProjectModel = ref(false);
const projectModelTestResult = ref<any>(null);
const apkFileInputRef = ref<HTMLInputElement | null>(null);
const projectApkFile = ref<File | null>(null);
const projectForm = reactive({
  name: "",
  description: "",
  enableModel: false,
  model: {
    name: "",
    base_url: "",
    model_name: "",
    api_key: "",
    coord_mode: "normalized_1000",
  },
});

const showEditProjectDialog = ref(false);
const savingProject = ref(false);
const editProjectForm = reactive({ id: "", name: "", description: "" });

const tokens = ref<any[]>([]);
const newTokenName = ref("");
const lastCreatedToken = ref("");
const cleaning = ref(false);
const cleanupResult = ref<any>(null);

watch(
  () => store.currentProject,
  (proj) => {
    settingsForm.value = proj ? { ...(proj.settings_json || {}) } : null;
    highRiskText.value = (settingsForm.value?.high_risk_words || []).join(",");
  },
  { immediate: true },
);

async function loadTokens() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/api-tokens", { query: { project_id: store.currentProjectId } });
  tokens.value = res.items || [];
}

async function createToken() {
  if (!newTokenName.value.trim()) return;
  const res = await apiRequest("/api/v1/api-tokens", {
    method: "POST",
    body: { project_id: store.currentProjectId, name: newTokenName.value.trim() },
  });
  lastCreatedToken.value = res.token;
  newTokenName.value = "";
  ElMessage.success("CI Token 已签发");
  await loadTokens();
}

async function revokeToken(id: string) {
  await apiRequest(`/api/v1/api-tokens/${id}/revoke`, { method: "POST" });
  ElMessage.success("Token 已吊销");
  await loadTokens();
}

async function runCleanup() {
  cleaning.value = true;
  try {
    cleanupResult.value = await apiRequest("/api/v1/maintenance/cleanup", {
      method: "POST",
      body: { project_id: store.currentProjectId },
    });
    ElMessage.success("分层产物清理完成");
  } finally {
    cleaning.value = false;
  }
}

async function saveSettings() {
  if (!store.currentProjectId || !settingsForm.value) return;
  settingsForm.value.high_risk_words = highRiskText.value
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean);
  try {
    await apiRequest(`/api/v1/projects/${store.currentProjectId}`, {
      method: "PATCH",
      body: { settings_json: settingsForm.value },
    });
    await store.refreshProjects();
    ElMessage.success("项目策略已更新");
  } catch (err: any) {
    ElMessage.error(err?.message || "保存失败");
  }
}

function openCreateProjectDialog() {
  projectForm.name = "";
  projectForm.description = "";
  projectForm.enableModel = false;
  projectForm.model.name = "";
  projectForm.model.base_url = "";
  projectForm.model.model_name = "";
  projectForm.model.api_key = "";
  projectForm.model.coord_mode = "normalized_1000";
  projectApkFile.value = null;
  projectModelTestResult.value = null;
  showProjectDialog.value = true;
}

async function testProjectModelConfig() {
  if (!projectForm.model.base_url.trim() || !projectForm.model.model_name.trim()) {
    ElMessage.warning("请先填写 Base URL 和模型名称");
    return;
  }
  testingProjectModel.value = true;
  projectModelTestResult.value = null;
  try {
    const res = await apiRequest("/api/v1/models/test-config", {
      method: "POST",
      body: {
        base_url: projectForm.model.base_url.trim(),
        model_name: projectForm.model.model_name.trim(),
        api_key: projectForm.model.api_key,
      },
    });
    projectModelTestResult.value = res;
    if (res.ok) ElMessage.success(`大模型连通成功 (${res.latency_ms}ms)`);
    else ElMessage.error(`大模型连通失败：${res.error}`);
  } catch (err: any) {
    projectModelTestResult.value = { ok: false, error: err?.message || "测试请求失败" };
    ElMessage.error(err?.message || "测试失败");
  } finally {
    testingProjectModel.value = false;
  }
}

function goProjectModels(id: string) {
  store.setProject(id);
  void router.push("/models");
}

function onProjectApkPicked(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const f = input.files?.[0] || null;
  input.value = "";
  if (f && !f.name.toLowerCase().endsWith(".apk")) {
    ElMessage.warning("请选择 .apk 格式的 Android 测试安装包");
    return;
  }
  projectApkFile.value = f;
}

async function createProject() {
  const trimmedName = projectForm.name.trim();
  if (!trimmedName) {
    ElMessage.warning("项目名称为必填项，请输入项目名称");
    return;
  }
  if (projectForm.enableModel) {
    if (!projectForm.model.name.trim() || !projectForm.model.base_url.trim() || !projectForm.model.model_name.trim()) {
      ElMessage.warning("启用大模型配置时，请填写供应商名称、Base URL 和模型名称");
      return;
    }
  }
  creatingProject.value = true;
  try {
    const payload: Record<string, any> = {
      name: trimmedName,
      description: projectForm.description.trim(),
    };
    if (projectForm.enableModel) {
      payload.initial_model = {
        name: projectForm.model.name.trim(),
        base_url: projectForm.model.base_url.trim(),
        model_name: projectForm.model.model_name.trim(),
        api_key: projectForm.model.api_key,
        coord_mode: projectForm.model.coord_mode,
      };
    }
    const created = await apiRequest("/api/v1/projects", {
      method: "POST",
      body: payload,
    });

    let apkNotice = "";
    if (projectApkFile.value && created?.id) {
      try {
        const fd = new FormData();
        fd.append("project_id", created.id);
        fd.append("file", projectApkFile.value);
        fd.append("note", "新建项目初始化上传");
        const up = await apiRequest("/api/v1/packages/upload", { method: "POST", body: fd });
        apkNotice = `，已上传安装包 ${up.app_id || projectApkFile.value.name}`;
      } catch (upErr: any) {
        ElMessage.warning(`项目已创建，但测试 App 上传失败：${upErr?.message || "请稍后前往应用中心重试"}`);
      }
    }

    showProjectDialog.value = false;
    await store.refreshProjects();
    if (created?.id) store.setProject(created.id);
    ElMessage.success(
      `项目「${trimmedName}」创建成功${projectForm.enableModel ? "（已绑定项目专属大模型）" : ""}${apkNotice}`,
    );
  } catch (err: any) {
    ElMessage.error(err?.message || "创建失败");
  } finally {
    creatingProject.value = false;
  }
}

function switchProject(id: string) {
  store.setProject(id);
  ElMessage.success("已切换项目空间，业务数据已自动隔离加载");
}

function openEditProjectDialog(row: any) {
  editProjectForm.id = row.id;
  editProjectForm.name = row.name || "";
  editProjectForm.description = row.description || "";
  showEditProjectDialog.value = true;
}

async function saveEditProject() {
  if (!editProjectForm.name.trim()) {
    ElMessage.warning("项目名称不能为空");
    return;
  }
  savingProject.value = true;
  try {
    await apiRequest(`/api/v1/projects/${editProjectForm.id}`, {
      method: "PATCH",
      body: {
        name: editProjectForm.name.trim(),
        description: editProjectForm.description.trim(),
      },
    });
    showEditProjectDialog.value = false;
    await store.refreshProjects();
    ElMessage.success("项目信息已更新");
  } catch (err: any) {
    ElMessage.error(err?.message || "保存失败");
  } finally {
    savingProject.value = false;
  }
}

async function deleteProject(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除项目「${row.name}」？（删除后该项目将隐藏，不影响其他项目）`, "删除确认", {
      type: "warning",
    });
    await apiRequest(`/api/v1/projects/${row.id}`, { method: "DELETE" });
    await store.refreshProjects();
    ElMessage.success("项目已删除");
  } catch (err: any) {
    if (err !== "cancel") ElMessage.error(err?.message || "删除失败");
  }
}

watch(() => store.currentProjectId, () => void loadTokens());
onMounted(() => void loadTokens());
</script>

<style scoped>
.sub {
  font-size: 13px;
  color: var(--ink-secondary);
}
.proj-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}
.apk-picked {
  font-size: 12.5px;
  color: var(--brand);
  font-weight: 500;
}
.code-pre {
  background: #0f172a;
  color: #cbd5e1;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 12px;
  overflow-x: auto;
}
.clean-box {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f0fdfa;
  border: 1px solid #99f6e4;
  font-size: 13px;
}
</style>
