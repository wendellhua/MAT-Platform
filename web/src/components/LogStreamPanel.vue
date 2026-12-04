<template>
  <div class="log-panel">
    <div class="log-bar">
      <el-select v-model="levelFilter" size="small" style="width: 100px" @change="fetchLogs">
        <el-option label="全部级别" value="" />
        <el-option label="ERROR" value="ERROR" />
        <el-option label="WARN" value="WARN" />
        <el-option label="INFO" value="INFO" />
      </el-select>
      <el-select v-model="moduleFilter" size="small" style="width: 120px" @change="fetchLogs">
        <el-option label="全部模块" value="" />
        <el-option label="智能建模" value="EXPLORE" />
        <el-option label="任务计划" value="TASK" />
        <el-option label="用例执行" value="CASE_EXEC" />
        <el-option label="Agent流程" value="AGENT" />
        <el-option label="设备调试" value="DEBUG" />
        <el-option label="缺陷监测" value="BUG" />
      </el-select>
      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="搜索日志内容或事件码..."
        style="flex: 1; min-width: 150px"
        @change="fetchLogs"
      />
      <el-button size="small" :loading="loading" @click="fetchLogs">刷新</el-button>
    </div>

    <div class="log-list" :class="{ compact }">
      <div v-if="!filteredItems.length" class="log-empty">暂无关联流程日志</div>
      <div v-for="item in filteredItems" :key="item.id" class="log-row" :class="item.level.toLowerCase()">
        <div class="log-head" @click="toggleDetail(item.id)">
          <span class="log-ts">{{ formatTs(item.created_at) }}</span>
          <span class="lvl-tag" :class="item.level.toLowerCase()">{{ item.level }}</span>
          <span class="mod-tag">{{ moduleLabel(item.module) }}</span>
          <span class="src-tag">{{ item.source }}</span>
          <code class="ev-code">{{ item.event_code }}</code>
          <span class="log-msg">{{ item.message }}</span>
        </div>
        <pre v-if="expanded[item.id] && hasDetail(item.detail_json)" class="log-detail">{{ JSON.stringify(item.detail_json, null, 2) }}</pre>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";

const props = defineProps<{
  projectId?: string;
  taskId?: string;
  caseRunId?: string;
  explorationId?: string;
  bugId?: string;
  deviceId?: string;
  initialLogs?: any[];
  compact?: boolean;
}>();

const items = ref<any[]>([]);
const loading = ref(false);
const levelFilter = ref("");
const moduleFilter = ref("");
const keyword = ref("");
const expanded = reactive<Record<string, boolean>>({});
let unsubWs: (() => void) | null = null;

function moduleLabel(m: string): string {
  const map: Record<string, string> = {
    EXPLORE: "智能建模",
    TASK: "任务计划",
    CASE_EXEC: "用例执行",
    AGENT: "Agent",
    DEBUG: "设备调试",
    BUG: "缺陷",
  };
  return map[m] || m;
}

function formatTs(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(11, 23);
  return d.toTimeString().slice(0, 8) + "." + String(d.getMilliseconds()).padStart(3, "0");
}

function hasDetail(obj: any): boolean {
  return obj && typeof obj === "object" && Object.keys(obj).length > 0;
}

function toggleDetail(id: string) {
  expanded[id] = !expanded[id];
}

const filteredItems = computed(() => {
  return items.value.filter((it) => {
    if (levelFilter.value && it.level !== levelFilter.value) return false;
    if (moduleFilter.value && it.module !== moduleFilter.value) return false;
    if (keyword.value.trim()) {
      const k = keyword.value.trim().toLowerCase();
      if (
        !String(it.message || "").toLowerCase().includes(k) &&
        !String(it.event_code || "").toLowerCase().includes(k)
      ) {
        return false;
      }
    }
    return true;
  });
});

function matchesScope(log: any): boolean {
  if (props.bugId) return log.bug_id === props.bugId;
  if (props.caseRunId) return log.case_run_id === props.caseRunId;
  if (props.explorationId) return log.exploration_id === props.explorationId;
  if (props.taskId) return log.task_id === props.taskId;
  if (props.deviceId) return log.device_id === props.deviceId;
  if (props.projectId) return log.project_id === props.projectId;
  return true;
}

async function fetchLogs() {
  if (props.initialLogs && props.bugId && !levelFilter.value && !moduleFilter.value && !keyword.value) {
    items.value = [...props.initialLogs];
    return;
  }
  if (!props.taskId && !props.caseRunId && !props.explorationId && !props.bugId && !props.deviceId && !props.projectId) {
    items.value = [];
    return;
  }
  loading.value = true;
  try {
    const res = await apiRequest("/api/v1/logs", {
      query: {
        project_id: props.projectId || undefined,
        task_id: props.taskId || undefined,
        case_run_id: props.caseRunId || undefined,
        exploration_id: props.explorationId || undefined,
        bug_id: props.bugId || undefined,
        device_id: props.deviceId || undefined,
        level: levelFilter.value || undefined,
        module: moduleFilter.value || undefined,
        q: keyword.value || undefined,
        size: 150,
      },
    });
    items.value = res.items || [];
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.taskId, props.caseRunId, props.explorationId, props.bugId, props.deviceId, props.initialLogs],
  () => {
    if (props.initialLogs && props.bugId) {
      items.value = [...props.initialLogs];
    } else {
      void fetchLogs();
    }
  },
  { immediate: true },
);

onMounted(() => {
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type === "execution.log" && msg.data && matchesScope(msg.data)) {
      if (!items.value.some((x) => x.id === msg.data.id)) {
        items.value = [msg.data, ...items.value].slice(0, 200);
      }
    }
  });
});

onUnmounted(() => unsubWs?.());
</script>

<style scoped>
.log-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.log-bar {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}
.log-list {
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 8px;
  padding: 8px;
  max-height: 440px;
  overflow-y: auto;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
}
.log-list.compact {
  max-height: 280px;
}
.log-empty {
  color: #94a3b8;
  text-align: center;
  padding: 20px 0;
}
.log-row {
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
  padding: 5px 4px;
}
.log-row:last-child {
  border-bottom: 0;
}
.log-head {
  display: flex;
  align-items: baseline;
  gap: 6px;
  cursor: pointer;
  flex-wrap: wrap;
}
.log-ts {
  color: #64748b;
  font-size: 11px;
}
.lvl-tag {
  font-size: 10.5px;
  padding: 0 5px;
  border-radius: 4px;
  font-weight: 700;
}
.lvl-tag.info {
  background: rgba(16, 185, 129, 0.2);
  color: #6ee7b7;
}
.lvl-tag.warn {
  background: rgba(245, 158, 11, 0.25);
  color: #fcd34d;
}
.lvl-tag.error {
  background: rgba(239, 68, 68, 0.28);
  color: #fca5a5;
}
.mod-tag {
  font-size: 10.5px;
  padding: 0 5px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.18);
  color: #7dd3fc;
}
.src-tag {
  font-size: 10px;
  color: #94a3b8;
}
.ev-code {
  color: #cbd5e1;
  font-size: 11px;
}
.log-msg {
  color: #f8fafc;
  word-break: break-word;
}
.log-detail {
  margin: 6px 0 2px 16px;
  padding: 6px 8px;
  background: rgba(30, 41, 59, 0.9);
  border-radius: 6px;
  color: #93c5fd;
  font-size: 11px;
  overflow-x: auto;
}
</style>
