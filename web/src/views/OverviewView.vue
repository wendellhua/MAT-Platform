<template>
  <div>
    <div class="page-header">
      <div>
        <h1>质量工作台</h1>
        <p class="sub">M1 确定性闭环工作台：待处理收件箱、全局共享设备池、最近任务与 7 次回归质量分趋势</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="router.push('/devices')">进入设备中心</el-button>
        <el-button @click="router.push('/explore')">发起智能建模</el-button>
        <el-button type="primary" @click="router.push('/tasks')">任务计划</el-button>
        <el-button @click="loadOverview">刷新</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="surface-card">
        <div class="stat-lbl">在线设备 / 全局总数</div>
        <div class="stat-val">{{ data?.device_summary.online ?? 0 }} / {{ data?.device_summary.total ?? 0 }}</div>
        <div class="stat-sub">空闲 {{ data?.device_summary.idle ?? 0 }} · 执行中 {{ data?.device_summary.busy ?? 0 }} · 异常 {{ data?.device_summary.error ?? 0 }}</div>
      </div>
      <div class="surface-card">
        <div class="stat-lbl">在线 Worker 节点</div>
        <div class="stat-val">{{ data?.device_summary.workers_online ?? 0 }} / {{ data?.device_summary.workers_total ?? 0 }}</div>
        <div class="stat-sub">WebSocket 10s 心跳 · 单步即时 ACK</div>
      </div>
      <div class="surface-card">
        <div class="stat-lbl">待确认 P0 缺陷 / 待复核自愈</div>
        <div class="stat-val" :style="{ color: (data?.inbox.pending_p0_bugs || 0) > 0 ? '#dc2626' : 'var(--ink-primary)' }">
          {{ data?.inbox.pending_p0_bugs ?? 0 }} / {{ data?.inbox.pending_healed ?? 0 }}
        </div>
        <div class="stat-sub">规则决定结果 · AI 仅给建议</div>
      </div>
      <div class="surface-card">
        <div class="stat-lbl">7 日 AI 模型调用 / 成本</div>
        <div class="stat-val">{{ data?.ai_cost_7d?.calls ?? 0 }} 次</div>
        <div class="stat-sub">累计 ¥{{ (data?.ai_cost_7d?.cost ?? 0).toFixed(4) }}（无异常回归为 0）</div>
      </div>
    </div>

    <div class="two-col" style="margin-bottom: 16px">
      <!-- 待处理收件箱 -->
      <section class="surface-card">
        <div class="card-top">
          <h3>待处理收件箱</h3>
          <el-button size="small" text @click="router.push('/bugs')">进入 Bug 池</el-button>
        </div>
        <div v-if="!(data?.inbox.items || []).length" class="empty-tip">当前无待确认 P0 缺陷或待复核自愈项</div>
        <div v-for="item in data?.inbox.items || []" :key="item.id" class="inbox-row" @click="goInboxItem(item)">
          <div>
            <el-tag size="small" :type="item.kind === 'P0_BUG' ? 'danger' : 'warning'" style="margin-right: 6px">
              {{ item.kind === "P0_BUG" ? "P0 缺陷" : "自愈待审" }}
            </el-tag>
            <b>{{ item.title }}</b>
          </div>
          <span class="stat-sub">{{ item.subtitle }}</span>
        </div>
      </section>

      <!-- 最近 7 次已完成回归质量分趋势 (Q8) -->
      <section class="surface-card">
        <div class="card-top">
          <h3>最近 7 次回归质量分趋势</h3>
          <span class="stat-sub">不含探索与已取消任务</span>
        </div>
        <div ref="chartEl" style="height: 220px; width: 100%"></div>
      </section>
    </div>

    <div class="two-col">
      <!-- 最近任务 -->
      <section class="surface-card">
        <div class="card-top">
          <h3>近期执行任务</h3>
          <el-button size="small" text @click="router.push('/tasks')">全部任务</el-button>
        </div>
        <el-table :data="data?.recent_tasks || []" size="small" empty-text="暂无历史任务">
          <el-table-column prop="name" label="任务名称">
            <template #default="{ row }">
              <el-link type="primary" @click="router.push(`/tasks/${row.id}`)">{{ row.name }}</el-link>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="100" />
          <el-table-column label="质量分" width="90">
            <template #default="{ row }">{{ row.stats_json?.score ?? "—" }}</template>
          </el-table-column>
          <el-table-column prop="ai_calls" label="AI" width="60" />
        </el-table>
      </section>

      <!-- 全局共享设备速览 -->
      <section class="surface-card">
        <div class="card-top">
          <h3>全局共享设备池速览</h3>
          <el-button size="small" text @click="router.push('/devices')">全部设备</el-button>
        </div>
        <el-table :data="data?.device_summary.devices || []" size="small" empty-text="暂未发现设备">
          <el-table-column prop="model" label="机型" min-width="110" />
          <el-table-column prop="soc_name" label="芯片" min-width="140" />
          <el-table-column prop="serial" label="序列号" width="120" />
          <el-table-column prop="status" label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTag(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="battery" label="电量" width="75">
            <template #default="{ row }">{{ row.battery != null ? `${row.battery}%` : "—" }}</template>
          </el-table-column>
        </el-table>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import { useAppStore } from "../stores/app";

echarts.use([LineChart, GridComponent, TooltipComponent, CanvasRenderer]);

const router = useRouter();
const store = useAppStore();
const data = ref<any>(null);
const chartEl = ref<HTMLElement | null>(null);
let chart: echarts.ECharts | null = null;
let unsubWs: (() => void) | null = null;

function statusTag(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "IDLE") return "success";
  if (s === "DEBUGGING" || s === "BUSY") return "warning";
  if (s === "ERROR") return "danger";
  return "info";
}

function goInboxItem(item: any) {
  if (item.kind === "TAKEOVER") void router.push("/explore");
  else if (item.kind === "P0_BUG") void router.push("/bugs");
  else if (item.task_id) void router.push(`/tasks/${item.task_id}`);
}

function renderChart() {
  if (!chartEl.value) return;
  if (!chart) chart = echarts.init(chartEl.value);
  const trend: any[] = data.value?.quality_trend || [];
  const xData = trend.length ? trend.map((t) => t.label) : ["待执行回归"];
  const yData = trend.length ? trend.map((t) => t.score) : [100];
  chart.setOption({
    grid: { top: 20, right: 16, bottom: 28, left: 36 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: xData },
    yAxis: { type: "value", min: 0, max: 100 },
    series: [{ type: "line", data: yData, smooth: true, itemStyle: { color: "#0d7a72" } }],
  });
}

async function loadOverview() {
  if (!store.currentProjectId) return;
  data.value = await apiRequest("/api/v1/overview", {
    query: { project_id: store.currentProjectId },
  });
  store.workersOnline = data.value.device_summary.workers_online;
  store.workersTotal = data.value.device_summary.workers_total;
  renderChart();
}

watch(() => store.currentProjectId, () => void loadOverview());

onMounted(() => {
  void loadOverview();
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type === "device.updated" || msg.type?.startsWith("task.") || msg.type === "bug.found") {
      void loadOverview();
    }
  });
});

onUnmounted(() => {
  unsubWs?.();
  chart?.dispose();
});
</script>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}
.stat-lbl {
  font-size: 12px;
  color: var(--ink-secondary);
  font-weight: 600;
}
.stat-val {
  font-size: 26px;
  font-weight: 700;
  margin: 6px 0 4px;
}
.stat-sub,
.empty-tip {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.two-col {
  display: grid;
  grid-template-columns: 1.15fr 0.95fr;
  gap: 16px;
}
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.card-top h3 {
  margin: 0;
  font-size: 14.5px;
}
.inbox-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid var(--border);
  margin-bottom: 6px;
  cursor: pointer;
}
.inbox-row:hover {
  background: #f8fafc;
}
</style>
