<template>
  <el-drawer
    :model-value="modelValue"
    :title="drawerTitle"
    size="780px"
    destroy-on-close
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="result-wrap">
      <div class="top-bar">
        <span class="sub-text">
          {{ mode === "draft" ? "草稿最新试跑结果（含步骤截图与执行日志）" : "用例最新执行结果（含回归与调试运行）" }}
        </span>
        <el-button size="small" :loading="loading" @click="loadLatest">刷新最新结果</el-button>
      </div>

      <el-empty
        v-if="!loading && !hasRun"
        description="该用例暂无执行记录，请先执行「调试运行 / 试运行」或加入回归任务执行"
      />

      <template v-else-if="caseRun">
        <!-- 1. 执行摘要卡片 -->
        <div class="summary-card">
          <div class="sum-row">
            <div class="sum-left">
              <el-tag :type="statusTag(caseRun.status)" size="default" effect="dark">
                {{ statusLabel(caseRun.status) }}
              </el-tag>
              <el-tag v-if="caseRun.trigger_type" size="small" effect="plain">
                {{ triggerLabel(caseRun.trigger_type) }}
              </el-tag>
              <el-tag v-if="caseRun.category" size="small" type="warning" effect="plain">
                {{ caseRun.category }}
              </el-tag>
            </div>
            <div class="sum-meta">
              <span v-if="caseRun.device_model">设备：<b>{{ caseRun.device_model }}</b></span>
              <span>耗时：<b>{{ ((caseRun.duration_ms || 0) / 1000).toFixed(1) }}s</b></span>
              <span v-if="caseRun.finished_at || caseRun.started_at">
                时间：{{ formatTime(caseRun.finished_at || caseRun.started_at) }}
              </span>
            </div>
          </div>
          <div v-if="caseRun.ai_conclusion" class="conclusion-box">
            <b>执行结论 / 诊断：</b>{{ caseRun.ai_conclusion }}
          </div>
        </div>

        <!-- 2. 步骤明细与界面截图 -->
        <el-tabs v-model="innerTab" class="inner-tabs">
          <el-tab-pane :label="`执行步骤与截图 (${steps.length})`" name="steps">
            <div v-if="!steps.length" class="empty-tip">
              {{ caseRun.status === "RUNNING" || caseRun.status === "QUEUED" ? "用例正在执行中，请稍候点击刷新…" : "暂无步骤明细" }}
            </div>
            <div v-else class="step-list">
              <div v-for="st in steps" :key="st.id" class="step-item" :class="st.status.toLowerCase()">
                <div class="step-head">
                  <div class="step-title">
                    <span class="step-idx">#{{ st.step_order }}</span>
                    <el-tag size="small" :type="statusTag(st.status)">{{ st.status }}</el-tag>
                    <code class="act-code">{{ st.action }}</code>
                    <span class="step-desc">{{ st.desc_text || st.step_id }}</span>
                  </div>
                  <div class="step-meta">
                    <el-tag v-if="st.locator_tier" size="small" effect="plain">{{ st.locator_tier }}</el-tag>
                    <span class="dur-text">{{ st.duration_ms }}ms</span>
                  </div>
                </div>

                <div v-if="st.locator_used" class="loc-line">
                  定位器：<code>{{ st.locator_used }}</code>
                </div>
                <div v-if="(st.warnings_json || []).length" class="warn-line">
                  告警：{{ (st.warnings_json || []).join("；") }}
                </div>
                <div v-if="(st.l1_signals_json || []).length" class="sig-line">
                  异常信号：
                  <el-tag
                    v-for="(sig, idx) in st.l1_signals_json"
                    :key="idx"
                    size="small"
                    type="danger"
                    style="margin-right: 4px"
                  >
                    {{ sig.type || sig.message || JSON.stringify(sig) }}
                  </el-tag>
                </div>

                <div
                  v-if="st.screenshot_before_url || st.screenshot_after_url || st.som_image_url"
                  class="shot-row"
                >
                  <div v-if="st.screenshot_before_url" class="shot-card">
                    <div class="shot-cap">操作前界面</div>
                    <el-image
                      :src="st.screenshot_before_url"
                      :preview-src-list="stepPreviewList(st)"
                      :initial-index="0"
                      fit="contain"
                      class="shot-img"
                      preview-teleported
                    />
                  </div>
                  <div v-if="st.screenshot_after_url" class="shot-card">
                    <div class="shot-cap">操作后界面</div>
                    <el-image
                      :src="st.screenshot_after_url"
                      :preview-src-list="stepPreviewList(st)"
                      :initial-index="st.screenshot_before_url ? 1 : 0"
                      fit="contain"
                      class="shot-img"
                      preview-teleported
                    />
                  </div>
                  <div v-if="st.som_image_url" class="shot-card">
                    <div class="shot-cap">AI 标注图 (SoM)</div>
                    <el-image
                      :src="st.som_image_url"
                      :preview-src-list="stepPreviewList(st)"
                      :initial-index="stepPreviewList(st).length - 1"
                      fit="contain"
                      class="shot-img"
                      preview-teleported
                    />
                  </div>
                </div>
              </div>
            </div>
          </el-tab-pane>

          <!-- 3. 关联结构化执行日志 -->
          <el-tab-pane :label="`执行日志 (${logs.length})`" name="logs">
            <LogStreamPanel :case-run-id="caseRun.id" :initial-logs="logs" />
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import LogStreamPanel from "./LogStreamPanel.vue";

const props = defineProps<{
  modelValue: boolean;
  mode: "case" | "draft";
  targetId: string;
  title?: string;
}>();

defineEmits<{
  (e: "update:modelValue", val: boolean): void;
}>();

const loading = ref(false);
const hasRun = ref(false);
const caseRun = ref<any>(null);
const steps = ref<any[]>([]);
const logs = ref<any[]>([]);
const innerTab = ref("steps");

const drawerTitle = computed(() => {
  const prefix = props.mode === "draft" ? "草稿执行结果" : "用例最新执行结果";
  return props.title ? `${prefix} · ${props.title}` : prefix;
});

function statusTag(s: string): "success" | "danger" | "warning" | "info" {
  if (s === "PASSED") return "success";
  if (s === "HEALED_PASS") return "warning";
  if (s === "FAILED" || s === "ERROR") return "danger";
  return "info";
}

function statusLabel(s: string): string {
  const map: Record<string, string> = {
    PASSED: "执行通过",
    HEALED_PASS: "AI 自愈通过",
    FAILED: "执行失败",
    RUNNING: "执行中",
    QUEUED: "排队中",
    SKIPPED: "已跳过",
    CANCELLED: "已取消",
  };
  return map[s] || s;
}

function triggerLabel(t: string): string {
  const map: Record<string, string> = {
    DEBUG: "单条调试",
    TRIAL: "草稿试跑",
    MANUAL: "手动回归",
    SCHEDULE: "定时任务",
    CI: "CI 触发",
  };
  return map[t] || t;
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

function stepPreviewList(st: any): string[] {
  return [st.screenshot_before_url, st.screenshot_after_url, st.som_image_url].filter(Boolean);
}

async function loadLatest() {
  if (!props.targetId) return;
  loading.value = true;
  try {
    const endpoint =
      props.mode === "draft"
        ? `/api/v1/drafts/${props.targetId}/latest-run`
        : `/api/v1/cases/${props.targetId}/latest-run`;
    const res = await apiRequest(endpoint);
    hasRun.value = !!res.has_run;
    caseRun.value = res.case_run || null;
    steps.value = res.steps || [];
    logs.value = res.logs || [];
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.modelValue, props.targetId, props.mode],
  ([open]) => {
    if (open && props.targetId) {
      innerTab.value = "steps";
      void loadLatest();
    }
  },
  { immediate: true },
);

const unsub = uiWs.subscribe((msg) => {
  if (!props.modelValue || !props.targetId) return;
  if (["case.finished", "task.finished", "step.finished"].includes(msg.type)) {
    const crId = msg.data?.case_run_id;
    if (!caseRun.value || !crId || crId === caseRun.value.id) {
      void loadLatest();
    }
  }
});
onUnmounted(() => unsub());
</script>

<style scoped>
.result-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.sub-text {
  font-size: 12.5px;
  color: var(--ink-tertiary);
}
.summary-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  background: #f8fafc;
}
.sum-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.sum-left {
  display: flex;
  align-items: center;
  gap: 6px;
}
.sum-meta {
  display: flex;
  gap: 12px;
  font-size: 12.5px;
  color: var(--ink-secondary);
}
.conclusion-box {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
  font-size: 13px;
  color: var(--ink-primary);
}
.inner-tabs {
  margin-top: 4px;
}
.empty-tip {
  padding: 24px;
  text-align: center;
  color: var(--ink-tertiary);
  font-size: 13px;
}
.step-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.step-item {
  border: 1px solid var(--border);
  border-left: 3px solid #94a3b8;
  border-radius: 8px;
  padding: 10px 12px;
  background: #fff;
}
.step-item.passed {
  border-left-color: #10b981;
}
.step-item.healed_pass {
  border-left-color: #f59e0b;
}
.step-item.failed {
  border-left-color: #ef4444;
  background: #fef2f2;
}
.step-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.step-title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.step-idx {
  font-weight: 700;
  color: var(--ink-secondary);
  font-size: 12px;
}
.act-code {
  font-size: 11.5px;
  background: #f1f5f9;
  padding: 1px 6px;
  border-radius: 4px;
}
.step-desc {
  font-size: 13px;
  font-weight: 500;
}
.step-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.dur-text {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.loc-line,
.warn-line,
.sig-line {
  margin-top: 6px;
  font-size: 12px;
  color: var(--ink-secondary);
}
.warn-line {
  color: #b45309;
}
.shot-row {
  display: flex;
  gap: 12px;
  margin-top: 10px;
  flex-wrap: wrap;
}
.shot-card {
  width: 150px;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px;
  background: #f8fafc;
}
.shot-cap {
  font-size: 11.5px;
  color: var(--ink-tertiary);
  margin-bottom: 4px;
  text-align: center;
}
.shot-img {
  width: 100%;
  height: 220px;
  border-radius: 4px;
  cursor: zoom-in;
}
</style>
