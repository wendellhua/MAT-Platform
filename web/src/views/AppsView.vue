<template>
  <div>
    <div class="page-header">
      <div>
        <h1>应用中心</h1>
        <p class="sub">上传或拉取 Android APK（自动子进程隔离解析包名/版本/ABI/权限，SHA256 自动去重）</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadApps">刷新</el-button>
        <el-button type="primary" plain @click="showUrlDialog = true">URL 拉取 APK</el-button>
        <el-button type="primary" :loading="uploading" @click="triggerFileUpload">上传 APK</el-button>
        <input ref="fileInputRef" type="file" accept=".apk" style="display: none" @change="onFileSelected" />
      </div>
    </div>

    <div class="apps-grid">
      <section class="surface-card">
        <div class="card-top">
          <h3>项目应用列表 ({{ apps.length }})</h3>
        </div>
        <div v-if="!apps.length" class="empty-tip">暂无应用，上传首个 APK 后将自动识别创建应用</div>
        <div
          v-for="app in apps"
          :key="app.id"
          class="app-item"
          :class="{ active: app.id === activeAppId }"
          @click="activeAppId = app.id"
        >
          <div>
            <div class="app-name">{{ app.name }}</div>
            <div class="app-pkg">{{ app.app_id }}</div>
          </div>
          <el-tag size="small" type="info">{{ app.version_count }} 包</el-tag>
        </div>
      </section>

      <section class="surface-card">
        <div class="card-top">
          <h3>安装包版本列表 {{ activeApp ? `· ${activeApp.name} (${activeApp.app_id})` : "" }}</h3>
          <el-tag v-if="uploading" type="warning" size="small">子进程解析 APK 中...</el-tag>
        </div>
        <el-table :data="activePackages" size="small" empty-text="当前应用暂无安装包，点击右上角上传或 URL 拉取">
          <el-table-column label="版本" width="130">
            <template #default="{ row }">
              <b>{{ row.version_name || "—" }}</b>
              <div class="sub-cell">code {{ row.version_code ?? "—" }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="source" label="来源" width="90" />
          <el-table-column label="ABI / SDK" width="160">
            <template #default="{ row }">
              <div>{{ (row.meta_json?.abis || []).join(", ") || "通用" }}</div>
              <div class="sub-cell">
                min {{ row.meta_json?.min_sdk ?? "—" }} / target {{ row.meta_json?.target_sdk ?? "—" }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="SHA256 / 大小 / 权限" min-width="210">
            <template #default="{ row }">
              <code class="mono">{{ row.sha256.slice(0, 14) }}…</code>
              <div class="sub-cell">
                {{ formatBytes(row.file_size_bytes) }} · 权限 {{ (row.meta_json?.permissions || []).length }} 项
              </div>
            </template>
          </el-table-column>
          <el-table-column label="引用任务" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="row.referenced_task_count > 0 ? 'warning' : 'info'">
                {{ row.referenced_task_count }} 次
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button size="small" type="danger" text @click="deletePkg(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </div>

    <el-dialog v-model="showUrlDialog" title="从 URL 拉取 APK" width="480px">
      <el-form :model="urlForm" label-width="92px">
        <el-form-item label="APK URL">
          <el-input v-model="urlForm.source_url" placeholder="https://ci.example.com/builds/app-release.apk" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showUrlDialog = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="pullFromUrl">开始拉取并解析</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { apiRequest } from "../api/client";
import { useAppStore } from "../stores/app";

const store = useAppStore();
const apps = ref<any[]>([]);
const activeAppId = ref("");
const uploading = ref(false);
const showUrlDialog = ref(false);
const fileInputRef = ref<HTMLInputElement | null>(null);
const urlForm = reactive({ source_url: "" });

const activeApp = computed(() => apps.value.find((a) => a.id === activeAppId.value) || null);
const activePackages = computed(() => activeApp.value?.versions || []);

function formatBytes(n: number): string {
  if (!n) return "0 B";
  if (n > 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  if (n > 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

async function loadApps() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/apps", { query: { project_id: store.currentProjectId } });
  apps.value = res.items || [];
  if (apps.value.length && !apps.value.some((a) => a.id === activeAppId.value)) {
    activeAppId.value = apps.value[0].id;
  }
}

function triggerFileUpload() {
  fileInputRef.value?.click();
}

async function onFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append("project_id", store.currentProjectId);
    fd.append("file", file);
    const res = await apiRequest("/api/v1/packages/upload", { method: "POST", body: fd });
    ElMessage.success(
      res.deduplicated
        ? "已命中同 SHA256 安装包，自动去重复用"
        : `解析成功：${res.app.app_id} v${res.package.version_name}`,
    );
    activeAppId.value = res.app.id;
    await loadApps();
  } catch (err: any) {
    ElMessage.error(err?.message || "上传解析失败");
  } finally {
    uploading.value = false;
  }
}

async function pullFromUrl() {
  if (!urlForm.source_url) return;
  uploading.value = true;
  try {
    const res = await apiRequest("/api/v1/packages/from-url", {
      method: "POST",
      body: { project_id: store.currentProjectId, source_url: urlForm.source_url },
    });
    ElMessage.success(res.deduplicated ? "已命中同 SHA256 包，自动去重复用" : "拉取并解析成功");
    showUrlDialog.value = false;
    urlForm.source_url = "";
    activeAppId.value = res.app.id;
    await loadApps();
  } catch (err: any) {
    ElMessage.error(err?.message || "拉取失败");
  } finally {
    uploading.value = false;
  }
}

async function deletePkg(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除安装包 v${row.version_name || row.id}？`, "删除确认", { type: "warning" });
    await apiRequest(`/api/v1/packages/${row.id}`, { method: "DELETE" });
    ElMessage.success("已删除");
    await loadApps();
  } catch (err: any) {
    if (err !== "cancel") ElMessage.error(err?.message || "删除失败");
  }
}

watch(() => store.currentProjectId, () => void loadApps());
onMounted(() => void loadApps());
</script>

<style scoped>
.apps-grid {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 16px;
}
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.card-top h3 {
  margin: 0;
  font-size: 14.5px;
}
.app-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  margin-bottom: 8px;
  cursor: pointer;
}
.app-item.active {
  border-color: var(--brand);
  background: rgba(13, 122, 114, 0.06);
}
.app-name {
  font-weight: 600;
  font-size: 13.5px;
}
.app-pkg,
.sub-cell,
.empty-tip {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
}
</style>
