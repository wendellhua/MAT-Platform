<template>
  <div>
    <div class="page-header">
      <div>
        <h1>Bug 缺陷池</h1>
        <p class="sub">自动归并崩溃、ANR、内容区白屏、错误提示与持续加载缺陷，支持一键忽略规则过滤</p>
      </div>
      <el-button type="primary" @click="loadAll">刷新</el-button>
    </div>

    <el-tabs v-model="tab" class="surface-card">
      <el-tab-pane label="缺陷列表" name="bugs">
        <div class="toolbar">
          <el-select v-model="filter.status" placeholder="状态" clearable style="width: 130px" @change="loadBugs">
            <el-option label="待确认 PENDING" value="PENDING" />
            <el-option label="已确认 CONFIRMED" value="CONFIRMED" />
            <el-option label="误报 FALSE_POSITIVE" value="FALSE_POSITIVE" />
            <el-option label="已关闭 CLOSED" value="CLOSED" />
          </el-select>
          <el-select v-model="filter.severity" placeholder="严重级" clearable style="width: 120px" @change="loadBugs">
            <el-option label="P0" value="P0" />
            <el-option label="P1" value="P1" />
            <el-option label="P2" value="P2" />
          </el-select>
          <el-select v-model="filter.type" placeholder="类型" clearable style="width: 160px" @change="loadBugs">
            <el-option v-for="t in bugTypes" :key="t" :label="t" :value="t" />
          </el-select>
        </div>

        <el-table :data="bugs" size="small" empty-text="当前项目暂无缺陷记录">
          <el-table-column prop="severity" label="级别" width="70">
            <template #default="{ row }">
              <el-tag :type="row.severity === 'P0' ? 'danger' : row.severity === 'P1' ? 'warning' : 'info'" size="small">
                {{ row.severity }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="type" label="类型" width="130" />
          <el-table-column prop="title" label="标题" min-width="240">
            <template #default="{ row }">
              <el-link type="primary" @click="openDetail(row.id)">{{ row.title }}</el-link>
            </template>
          </el-table-column>
          <el-table-column prop="occurrence_count" label="复现次数" width="90" />
          <el-table-column prop="status" label="状态" width="130">
            <template #default="{ row }">
              <el-tag size="small" :type="statusType(row.status)">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="openDetail(row.id)">证据</el-button>
              <el-button size="small" text type="success" @click="updateStatus(row.id, 'CONFIRMED')">确认</el-button>
              <el-button size="small" text type="warning" @click="markFalsePositive(row, 'ADD_IGNORE_RULE')">加忽略</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="忽略规则" name="rules">
        <el-table :data="ignoreRules" size="small" empty-text="暂无忽略规则">
          <el-table-column prop="rule_type" label="规则类型" width="150" />
          <el-table-column prop="pattern" label="匹配模式 / 指纹" min-width="260" />
          <el-table-column prop="page_fingerprint" label="页面指纹限定" min-width="180" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="danger" @click="deleteRule(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-drawer v-model="showDrawer" :title="detail?.title || '缺陷详情'" size="560px">
      <div v-if="detail">
        <div class="meta-line">
          <el-tag :type="detail.severity === 'P0' ? 'danger' : 'warning'" size="small">{{ detail.severity }}</el-tag>
          <el-tag size="small">{{ detail.type }}</el-tag>
          <el-tag size="small" :type="statusType(detail.status)">{{ detail.status }}</el-tag>
          <span>共复现 {{ detail.occurrence_count }} 次</span>
        </div>
        <p class="desc-p">指纹：<code>{{ detail.fingerprint }}</code></p>
        <div style="display: flex; gap: 8px; margin-bottom: 14px">
          <el-button size="small" type="success" @click="updateStatus(detail.id, 'CONFIRMED')">确认缺陷</el-button>
          <el-button size="small" @click="markFalsePositive(detail, 'ONCE')">仅本次误报</el-button>
          <el-button size="small" type="warning" @click="markFalsePositive(detail, 'ADD_IGNORE_RULE')">标记误报并加入忽略规则</el-button>
          <el-button size="small" @click="updateStatus(detail.id, 'CLOSED')">关闭</el-button>
        </div>

        <h4>复现记录 ({{ (detail.occurrences || []).length }})</h4>
        <div v-for="occ in detail.occurrences || []" :key="occ.id" class="occ-card">
          <div class="sub-cell">
            {{ occ.device_snapshot_json?.model || "未知设备" }} · {{ occ.occurred_at }}
          </div>
          <div v-if="occ.evidence_json?.detail" class="desc-p">{{ occ.evidence_json.detail }}</div>
          <div style="display: flex; gap: 8px; flex-wrap: wrap">
            <img v-for="(u, i) in occ.evidence_json?.screenshot_urls || []" :key="i" :src="u" class="occ-img" />
          </div>
        </div>

        <h4 style="margin-top: 16px">关联全流程异常与 Agent 日志 ({{ (detail.logs || []).length }})</h4>
        <LogStreamPanel :bug-id="detail.id" :initial-logs="detail.logs || []" compact />
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { useAppStore } from "../stores/app";
import LogStreamPanel from "../components/LogStreamPanel.vue";

const store = useAppStore();
const tab = ref("bugs");
const bugs = ref<any[]>([]);
const ignoreRules = ref<any[]>([]);
const showDrawer = ref(false);
const detail = ref<any>(null);
const filter = reactive({ status: "", severity: "", type: "" });
const bugTypes = ["CRASH", "NATIVE_CRASH", "ANR", "BLANK_SCREEN", "ERROR_TEXT", "LONG_LOADING", "PROCESS_DIED"];

function statusType(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "CONFIRMED") return "danger";
  if (s === "PENDING") return "warning";
  if (s === "CLOSED") return "success";
  return "info";
}

async function loadBugs() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/bugs", {
    query: { project_id: store.currentProjectId, ...filter },
  });
  bugs.value = res.items || [];
}

async function loadRules() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/ignore-rules", { query: { project_id: store.currentProjectId } });
  ignoreRules.value = res.items || [];
}

async function loadAll() {
  await Promise.all([loadBugs(), loadRules()]);
}

async function openDetail(id: string) {
  detail.value = await apiRequest(`/api/v1/bugs/${id}`);
  showDrawer.value = true;
}

async function updateStatus(id: string, status: string) {
  await apiRequest(`/api/v1/bugs/${id}`, { method: "PATCH", body: { status } });
  ElMessage.success(`状态已更新为 ${status}`);
  await loadBugs();
  if (detail.value?.id === id) detail.value.status = status;
}

async function markFalsePositive(row: any, mode: "ONCE" | "ADD_IGNORE_RULE") {
  await apiRequest(`/api/v1/bugs/${row.id}/false-positive`, {
    method: "POST",
    body: { mode },
  });
  ElMessage.success(mode === "ADD_IGNORE_RULE" ? "已标记误报并自动写入忽略规则" : "已标记本次误报");
  await loadAll();
  if (detail.value?.id === row.id) detail.value.status = "FALSE_POSITIVE";
}

async function deleteRule(id: string) {
  await apiRequest(`/api/v1/ignore-rules/${id}`, { method: "DELETE" });
  ElMessage.success("忽略规则已删除");
  await loadRules();
}

watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => void loadAll());
</script>

<style scoped>
.toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}
.meta-line {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
  font-size: 12.5px;
}
.desc-p {
  font-size: 13px;
  color: var(--ink-secondary);
}
.occ-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 10px;
}
.occ-img {
  width: 220px;
  border-radius: 6px;
  margin-top: 8px;
  border: 1px solid var(--border);
}
.sub-cell {
  font-size: 12px;
  color: var(--ink-tertiary);
}
</style>
