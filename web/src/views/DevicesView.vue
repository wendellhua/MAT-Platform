<template>
  <div>
    <div class="page-header">
      <div>
        <h1>设备中心 <el-tag size="small" type="success">全平台共享资源池</el-tag></h1>
        <p class="sub">自动发现 USB / 无线 Android 设备与模拟器，支持自愈复检、实时远控、只读任务监视与完整维护工具箱</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="wirelessOpen = true">+ 添加无线设备</el-button>
        <el-button type="primary" :loading="refreshing" @click="loadAll">刷新设备</el-button>
      </div>
    </div>

    <el-tabs v-model="platformTab" style="margin-bottom: 12px">
      <el-tab-pane label="Android（本轮支持）" name="ANDROID" />
      <el-tab-pane label="iOS 真机（后续支持）" name="IOS" />
      <el-tab-pane label="HarmonyOS NEXT（后续支持）" name="HARMONY" />
    </el-tabs>

    <div v-if="platformTab !== 'ANDROID'" class="surface-card" style="padding: 28px">
      <h3>后续支持（PRD 附录 A）</h3>
      <p class="sub">遵循宪章 P10 范围纪律，本轮优先完成 Windows + Android 全链路能力，iOS 与鸿蒙已预留接口与字段。</p>
    </div>

    <template v-else>
      <div class="worker-strip" v-if="workers.length">
        <div v-for="w in workers" :key="w.id" class="surface-card worker-card">
          <div style="display: flex; align-items: center; gap: 8px">
            <span class="dot" :class="{ off: w.status !== 'ONLINE' }"></span>
            <b>Worker · {{ w.name }}</b>
            <el-tag :type="w.status === 'ONLINE' ? 'success' : 'info'" size="small">{{ w.status }}</el-tag>
          </div>
          <div class="meta-line">
            {{ w.host }} · adb {{ w.adb_version || "—" }} · 视觉槽位 {{ w.vision_max_concurrency }} · 设备 {{ w.device_count }} 台
          </div>
        </div>
      </div>

      <!-- Live Remote Control / Readonly Task Watch Workbench -->
      <section v-if="remoteSession" class="surface-card remote-box">
        <div class="remote-head">
          <div>
            <b>{{ activeRemoteDevice?.market_name || activeRemoteDevice?.model || activeRemoteDevice?.serial }}</b>
            <span v-if="activeRemoteDevice?.soc_name" class="meta-line" style="margin-left: 8px">
              {{ activeRemoteDevice.model }} · {{ activeRemoteDevice.soc_name }}
            </span>
            <el-tag size="small" :type="remoteSession.mode === 'CONTROL' ? 'success' : 'warning'" style="margin-left: 8px">
              {{ remoteSession.mode === "CONTROL" ? "实时远控中 (DEBUGGING)" : "任务执行只读步骤流" }}
            </el-tag>
            <span v-if="frameFps > 0 && !isReadonly" class="meta-line" style="margin-left: 8px">
              {{ frameFps }} fps
            </span>
          </div>
          <el-button size="small" type="danger" plain @click="stopRemote">释放并关闭</el-button>
        </div>

        <div class="remote-grid">
          <div class="screen-col">
            <div
              ref="screenWrapEl"
              class="screen-stage"
              :class="{ readonly: remoteSession.mode !== 'CONTROL' }"
              @pointerdown="onPointerDown"
              @pointerup="onPointerUp"
            >
              <img v-if="remoteFrameSrc" :src="remoteFrameSrc" alt="Android Live Screen" draggable="false" />
              <div v-else class="screen-loading">
                {{ isReadonly ? "等待当前执行步骤截图推送…" : "等待 Worker 推流截图…" }}
              </div>
              <div
                v-if="tapIndicator"
                class="tap-dot"
                :style="{ left: `${tapIndicator.x * 100}%`, top: `${tapIndicator.y * 100}%` }"
              ></div>
            </div>
            <div class="meta-line">
              {{ lastInteraction || (isReadonly ? "只读模式：实时展示当前步骤截图" : "轻点画面发送点击（TAP），按住拖动发送滑动（SWIPE）") }}
            </div>
          </div>

          <div class="ctrl-col">
            <el-tabs v-model="remoteTab">
              <el-tab-pane label="实时交互" name="control">
                <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px">
                  <el-button size="small" :disabled="isReadonly" @click="sendKey('BACK')">◀ BACK</el-button>
                  <el-button size="small" :disabled="isReadonly" @click="sendKey('HOME')">● HOME</el-button>
                  <el-button size="small" :disabled="isReadonly" @click="sendKey('RECENT')">■ RECENT</el-button>
                  <el-button size="small" :disabled="isReadonly" @click="sendKey('ENTER')">↵ ENTER</el-button>
                </div>
                <div style="display: flex; gap: 8px">
                  <el-input
                    v-model="remoteText"
                    placeholder="输入文本并发送到当前焦点控件"
                    :disabled="isReadonly"
                    @keyup.enter="sendText"
                  />
                  <el-button type="primary" :disabled="isReadonly" @click="sendText">发送</el-button>
                </div>
              </el-tab-pane>

              <el-tab-pane label="维护工具箱" name="toolbox">
                <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px">
                  <el-button size="small" @click="runTool(remoteSession.device_id, 'wake_unlock')">唤醒并滑动解锁</el-button>
                  <el-button size="small" @click="runTool(remoteSession.device_id, 'reconnect')">重连 u2</el-button>
                  <el-button size="small" @click="runTool(remoteSession.device_id, 'self_check')">重新自检</el-button>
                  <el-button size="small" @click="runTool(remoteSession.device_id, 'restore_ime')">恢复系统输入法</el-button>
                </div>
                <div style="display: flex; gap: 8px; align-items: center; margin-bottom: 12px; flex-wrap: wrap">
                  <el-select
                    v-model="toolAppId"
                    filterable
                    allow-create
                    clearable
                    size="small"
                    style="width: 260px"
                    placeholder="选择或输入应用包名（停止/清数据）"
                    @focus="loadToolPackages(remoteSession.device_id)"
                  >
                    <el-option v-for="p in toolPackages" :key="p" :label="p" :value="p" />
                  </el-select>
                  <el-button size="small" :disabled="!toolAppId" @click="runAppTool(remoteSession.device_id, 'stop_app')">
                    停止 App
                  </el-button>
                  <el-button size="small" type="warning" plain :disabled="!toolAppId" @click="runAppTool(remoteSession.device_id, 'clear_data')">
                    清空数据
                  </el-button>
                </div>
                <div v-if="toolOutput" class="terminal-box">{{ toolOutput }}</div>
              </el-tab-pane>

              <el-tab-pane label="最近 200 行 logcat" name="logcat">
                <div style="margin-bottom: 8px">
                  <el-button size="small" @click="loadLogcat(remoteSession.device_id)">刷新日志</el-button>
                </div>
                <div class="terminal-box">{{ logcatLines.join("\n") || "点击上方按钮拉取流式 logcat 缓冲" }}</div>
              </el-tab-pane>

              <el-tab-pane label="调试操作日志" name="debug_logs">
                <LogStreamPanel :device-id="remoteSession.device_id" compact />
              </el-tab-pane>
            </el-tabs>
          </div>
        </div>
      </section>

      <!-- Filter Bar (Status + Tag, FR-F03-01) -->
      <div style="display: flex; gap: 10px; margin-bottom: 14px; align-items: center; flex-wrap: wrap">
        <el-radio-group v-model="statusFilter" size="small">
          <el-radio-button value="ALL">全部 ({{ devices.length }})</el-radio-button>
          <el-radio-button value="IDLE">空闲</el-radio-button>
          <el-radio-button value="BUSY">占用</el-radio-button>
          <el-radio-button value="DEBUGGING">远控中</el-radio-button>
          <el-radio-button value="ERROR">异常</el-radio-button>
          <el-radio-button value="OFFLINE">离线</el-radio-button>
        </el-radio-group>

        <el-select v-if="allTags.length" v-model="tagFilter" size="small" clearable placeholder="按标签筛选" style="width: 150px">
          <el-option v-for="t in allTags" :key="t" :label="t" :value="t" />
        </el-select>
      </div>

      <div class="device-grid">
        <article v-for="d in filteredDevices" :key="d.id" class="surface-card device-card">
          <div class="dev-top">
            <div>
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                <b class="dev-title">{{ d.market_name || d.model || d.serial }}</b>
                <el-tag size="small" type="info" effect="plain">{{ connLabel(d.connection_type) }}</el-tag>
              </div>
              <div class="mono meta-line">
                {{ d.brand ? `${d.brand} · ` : "" }}{{ d.model }}<span v-if="d.hardware_json?.device_code && d.hardware_json.device_code !== d.model"> ({{ d.hardware_json.device_code }})</span> · {{ d.serial }}
              </div>
            </div>
            <el-tag :type="statusTag(d.status)" size="small">{{ d.status }}</el-tag>
          </div>

          <!-- 机型与芯片硬件规格区 -->
          <div class="hw-box">
            <div class="hw-row">
              <span class="hw-lbl">机型信息</span>
              <span class="hw-val">
                {{ d.market_name || d.model || "—" }}
                <span v-if="d.model && d.market_name && d.market_name !== d.model" class="meta-line">（型号 {{ d.model }}）</span>
              </span>
            </div>
            <div class="hw-row">
              <span class="hw-lbl">芯片信息</span>
              <span class="hw-val">
                {{ d.soc_name || d.abi || "—" }}
                <span v-if="d.hardware_json?.cpu_cores" class="meta-line">· {{ d.hardware_json.cpu_cores }} 核</span>
                <span v-if="d.hardware_json?.gpu" class="meta-line">· {{ d.hardware_json.gpu }}</span>
              </span>
            </div>
            <div class="hw-row">
              <span class="hw-lbl">内存 / 架构</span>
              <span class="hw-val">
                {{ d.ram_gb ? `${d.ram_gb} GB RAM` : "内存未知" }} · {{ d.abi || "—" }} · {{ d.resolution || "—" }}
              </span>
            </div>
          </div>

          <div class="dev-chips">
            <el-tag size="small" effect="plain">{{ d.os_version || "Android" }} (API {{ d.api_level ?? "—" }})</el-tag>
            <el-tag size="small" effect="plain">电量 {{ d.battery != null ? `${d.battery}%` : "—" }}</el-tag>
            <el-tag v-if="d.hardware_json?.board_platform" size="small" effect="plain">平台 {{ d.hardware_json.board_platform }}</el-tag>
            <el-tag v-for="t in d.tags_json || []" :key="t" size="small" type="success" effect="light">#{{ t }}</el-tag>
            <el-button size="small" text style="padding: 0 4px; height: 22px" @click="openTagEditor(d)">+ 标签</el-button>
          </div>

          <div v-if="d.locked_by" class="lock-bar">
            占用中：{{ lockLabel(d.locked_by) }}
            <span v-if="d.lease_expires_at"> · 租约至 {{ formatLease(d.lease_expires_at) }}</span>
          </div>

          <div class="meta-line">Worker: {{ d.worker_name || "—" }} · 输入法: {{ d.current_ime || "—" }}</div>
          <el-alert v-if="d.status_reason" :title="d.status_reason" type="error" :closable="false" style="margin-top: 6px" />

          <div class="dev-actions">
            <el-button
              size="small"
              type="primary"
              :disabled="d.status === 'OFFLINE' || d.status === 'ERROR'"
              @click="startRemote(d)"
            >
              {{ d.status === "BUSY" ? "只读步骤流" : "进入远控" }}
            </el-button>
            <el-button
              v-if="d.status === 'ERROR'"
              size="small"
              type="warning"
              plain
              :loading="busyActionKey === `${d.id}:reconnect`"
              @click="runTool(d.id, 'reconnect')"
            >
              重连修复
            </el-button>
            <el-button
              size="small"
              :disabled="d.status === 'OFFLINE'"
              :loading="busyActionKey === `${d.id}:self_check`"
              @click="runTool(d.id, 'self_check')"
            >
              重新自检
            </el-button>
            <el-button
              size="small"
              text
              :disabled="d.status === 'OFFLINE'"
              :loading="busyActionKey === `${d.id}:restore_ime`"
              @click="runTool(d.id, 'restore_ime')"
            >
              恢复键盘
            </el-button>
          </div>
        </article>
      </div>
      <el-empty v-if="!filteredDevices.length" description="暂未发现符合条件的 Android 设备，请确认已启动 Worker 并连接 adb" />
    </template>

    <el-dialog v-model="wirelessOpen" title="添加无线 Android 设备" width="440px">
      <el-alert
        title="Android 11+ 请先在命令行完成 adb pair <ip:pair_port> 配对，再填写连接端口"
        type="info"
        :closable="false"
        style="margin-bottom: 14px"
      />
      <el-input v-model="wirelessAddr" placeholder="192.168.1.20:5555" />
      <template #footer>
        <el-button @click="wirelessOpen = false">取消</el-button>
        <el-button type="primary" :loading="wirelessLoading" @click="connectWireless">连接</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="tagDialogOpen" title="编辑设备标签（用于筛选与 CI 选机）" width="420px">
      <el-input v-model="tagEditText" placeholder="逗号分隔，如：ci,冒烟,主力机" />
      <template #footer>
        <el-button @click="tagDialogOpen = false">取消</el-button>
        <el-button type="primary" @click="saveDeviceTags">保存标签</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import { useAppStore } from "../stores/app";
import LogStreamPanel from "../components/LogStreamPanel.vue";

const store = useAppStore();
const platformTab = ref("ANDROID");
const statusFilter = ref("ALL");
const tagFilter = ref("");
const workers = ref<any[]>([]);
const devices = ref<any[]>([]);
const refreshing = ref(false);
const busyActionKey = ref("");

const remoteSession = ref<any>(null);
const remoteFrameSrc = ref("");
const remoteTab = ref("control");
const remoteText = ref("");
const lastInteraction = ref("");
const toolOutput = ref("");
const toolAppId = ref("");
const toolPackages = ref<string[]>([]);
const logcatLines = ref<string[]>([]);
const screenWrapEl = ref<HTMLElement | null>(null);
const tapIndicator = ref<{ x: number; y: number } | null>(null);
const frameFps = ref(0);

const wirelessOpen = ref(false);
const wirelessAddr = ref("");
const wirelessLoading = ref(false);

const tagDialogOpen = ref(false);
const tagEditDeviceId = ref("");
const tagEditText = ref("");

let dragStart: { x: number; y: number } | null = null;
let unsubWs: (() => void) | null = null;
let reloadTimer: number | null = null;
let frameWindowStart = 0;
let frameWindowCount = 0;

const allTags = computed(() => {
  const s = new Set<string>();
  for (const d of devices.value) {
    for (const t of d.tags_json || []) s.add(t);
  }
  return Array.from(s).sort();
});

const filteredDevices = computed(() =>
  devices.value.filter((d) => {
    if (statusFilter.value !== "ALL" && d.status !== statusFilter.value) return false;
    if (tagFilter.value && !(d.tags_json || []).includes(tagFilter.value)) return false;
    return true;
  }),
);
const activeRemoteDevice = computed(() =>
  devices.value.find((d) => d.id === remoteSession.value?.device_id) || null,
);
const isReadonly = computed(() => remoteSession.value?.mode !== "CONTROL");

function statusTag(s: string): "success" | "warning" | "danger" | "info" {
  if (s === "IDLE") return "success";
  if (s === "DEBUGGING" || s === "BUSY") return "warning";
  if (s === "ERROR") return "danger";
  return "info";
}

function connLabel(c?: string): string {
  if (c === "EMULATOR") return "模拟器";
  if (c === "WIRELESS") return "无线 ADB";
  return "USB 真机";
}

function lockLabel(lockedBy: string): string {
  if (lockedBy.startsWith("remote:")) return "远控调试会话";
  if (lockedBy.startsWith("task_run:")) return `自动化任务 (${lockedBy.slice(9, 17)})`;
  return lockedBy;
}

function formatLease(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toTimeString().slice(0, 8);
}

async function loadAll() {
  refreshing.value = true;
  try {
    const [wRes, dRes] = await Promise.all([
      apiRequest<{ items: any[] }>("/api/v1/workers"),
      apiRequest<{ items: any[] }>("/api/v1/devices", { query: { platform: "ANDROID" } }),
    ]);
    workers.value = wRes.items;
    devices.value = dRes.items;
    store.workersTotal = wRes.items.length;
    store.workersOnline = wRes.items.filter((w) => w.status === "ONLINE").length;
  } finally {
    refreshing.value = false;
  }
}

function scheduleReload() {
  if (reloadTimer) window.clearTimeout(reloadTimer);
  reloadTimer = window.setTimeout(() => {
    reloadTimer = null;
    void loadAll();
  }, 500);
}

async function startRemote(dev: any) {
  try {
    if (remoteSession.value && remoteSession.value.device_id !== dev.id) {
      await stopRemote();
    }
    const sess = await apiRequest(`/api/v1/devices/${dev.id}/remote`, { method: "POST" });
    remoteSession.value = sess;
    remoteFrameSrc.value = "";
    lastInteraction.value = "";
    toolOutput.value = "";
    toolPackages.value = [];
    logcatLines.value = [];
    frameFps.value = 0;
    frameWindowStart = Date.now();
    frameWindowCount = 0;
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "无法发起远控");
  }
}

async function stopRemote() {
  if (!remoteSession.value) return;
  const id = remoteSession.value.device_id;
  remoteSession.value = null;
  remoteFrameSrc.value = "";
  tapIndicator.value = null;
  try {
    await apiRequest(`/api/v1/devices/${id}/remote`, { method: "DELETE" });
  } catch {
    // ignore
  }
  await loadAll();
}

function relCoord(ev: PointerEvent): { x: number; y: number } {
  const rect = screenWrapEl.value!.getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
  const y = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
  return { x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) };
}

function flashTapDot(pt: { x: number; y: number }) {
  tapIndicator.value = pt;
  window.setTimeout(() => {
    if (tapIndicator.value === pt) tapIndicator.value = null;
  }, 450);
}

function onPointerDown(ev: PointerEvent) {
  if (isReadonly.value || !screenWrapEl.value) return;
  dragStart = relCoord(ev);
}

function onPointerUp(ev: PointerEvent) {
  if (isReadonly.value || !dragStart || !screenWrapEl.value || !remoteSession.value) return;
  const end = relCoord(ev);
  flashTapDot(end);
  const dist = Math.hypot(end.x - dragStart.x, end.y - dragStart.y);
  if (dist > 0.05) {
    uiWs.sendRemoteInput({
      session_id: remoteSession.value.session_id,
      kind: "swipe",
      x: dragStart.x,
      y: dragStart.y,
      x2: end.x,
      y2: end.y,
      duration_ms: 300,
    });
    lastInteraction.value = `滑动 (${(dragStart.x * 100).toFixed(1)}%, ${(dragStart.y * 100).toFixed(1)}%) → (${(end.x * 100).toFixed(1)}%, ${(end.y * 100).toFixed(1)}%)`;
  } else {
    uiWs.sendRemoteInput({
      session_id: remoteSession.value.session_id,
      kind: "tap",
      x: end.x,
      y: end.y,
    });
    lastInteraction.value = `点击 (${(end.x * 100).toFixed(1)}%, ${(end.y * 100).toFixed(1)}%)`;
  }
  dragStart = null;
}

function sendKey(key: string) {
  if (!remoteSession.value || isReadonly.value) return;
  uiWs.sendRemoteInput({ session_id: remoteSession.value.session_id, kind: "key", key });
  lastInteraction.value = `发送按键：${key}`;
}

function sendText() {
  if (!remoteSession.value || isReadonly.value || !remoteText.value) return;
  uiWs.sendRemoteInput({
    session_id: remoteSession.value.session_id,
    kind: "text",
    text: remoteText.value,
  });
  lastInteraction.value = `输入文本：${remoteText.value}`;
  remoteText.value = "";
}

async function runTool(deviceId: string, action: string) {
  busyActionKey.value = `${deviceId}:${action}`;
  try {
    const res = await apiRequest(`/api/v1/devices/${deviceId}/actions/${action}`, {
      method: "POST",
      body: {},
    });
    toolOutput.value = JSON.stringify(res, null, 2);
    if (res?.ok === false) {
      ElMessage.error(res.error || `操作 ${action} 失败`);
    } else if (res?.data?.ok === false) {
      ElMessage.error(res.data.reason || `操作 ${action} 未通过`);
    } else {
      ElMessage.success(`操作 ${action} 已完成`);
    }
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "操作失败");
  } finally {
    busyActionKey.value = "";
  }
}

async function loadToolPackages(deviceId: string) {
  if (toolPackages.value.length) return;
  try {
    const res = await apiRequest(`/api/v1/devices/${deviceId}/actions/list_packages`, {
      method: "POST",
      body: {},
    });
    toolPackages.value = [...(res?.data?.third_party || []), ...(res?.data?.common || [])];
  } catch {
    // ignore
  }
}

async function runAppTool(deviceId: string, action: "stop_app" | "clear_data") {
  if (!toolAppId.value) return;
  try {
    const res = await apiRequest(`/api/v1/devices/${deviceId}/actions/${action}`, {
      method: "POST",
      body: { app_id: toolAppId.value },
    });
    toolOutput.value = JSON.stringify(res, null, 2);
    ElMessage.success(`${action === "stop_app" ? "已停止" : "已清空数据"}：${toolAppId.value}`);
  } catch (err: any) {
    ElMessage.error(err?.message || "操作失败");
  }
}

async function loadLogcat(deviceId: string) {
  try {
    const res = await apiRequest(`/api/v1/devices/${deviceId}/actions/logcat`, {
      method: "POST",
      body: { lines: 200 },
    });
    logcatLines.value = res?.data?.lines || [];
  } catch (err: any) {
    ElMessage.error(err?.message || "拉取日志失败");
  }
}

async function connectWireless() {
  if (!wirelessAddr.value.trim()) return;
  wirelessLoading.value = true;
  try {
    await apiRequest("/api/v1/devices/wireless/connect", {
      method: "POST",
      body: { address: wirelessAddr.value.trim() },
    });
    ElMessage.success("无线连接命令已下发");
    wirelessOpen.value = false;
    wirelessAddr.value = "";
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "无线连接失败");
  } finally {
    wirelessLoading.value = false;
  }
}

function openTagEditor(dev: any) {
  tagEditDeviceId.value = dev.id;
  tagEditText.value = (dev.tags_json || []).join(",");
  tagDialogOpen.value = true;
}

async function saveDeviceTags() {
  if (!tagEditDeviceId.value) return;
  const tags = tagEditText.value
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean);
  await apiRequest(`/api/v1/devices/${tagEditDeviceId.value}`, {
    method: "PATCH",
    body: { tags_json: tags },
  });
  tagDialogOpen.value = false;
  ElMessage.success("设备标签已保存");
  await loadAll();
}

onMounted(() => {
  void loadAll();
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type === "device.updated") {
      scheduleReload();
    } else if (msg.type === "remote.frame" && remoteSession.value) {
      if (msg.data?.session_id === remoteSession.value.session_id && msg.data?.jpeg_base64) {
        remoteFrameSrc.value = `data:image/jpeg;base64,${msg.data.jpeg_base64}`;
        frameWindowCount += 1;
        const elapsed = Date.now() - frameWindowStart;
        if (elapsed >= 2000) {
          frameFps.value = Number(((frameWindowCount * 1000) / elapsed).toFixed(1));
          frameWindowCount = 0;
          frameWindowStart = Date.now();
        }
      }
    } else if (msg.type === "step.completed" && remoteSession.value && isReadonly.value) {
      if (msg.data?.device_id === remoteSession.value.device_id && msg.data?.step_run) {
        const sr = msg.data.step_run;
        if (sr.screenshot_after_url) remoteFrameSrc.value = sr.screenshot_after_url;
        lastInteraction.value = `正在执行步骤 #${sr.step_order} [${sr.action}] ${sr.desc_text || sr.step_id} -> ${sr.status}`;
      }
    }
  });
});

onUnmounted(() => {
  if (reloadTimer) window.clearTimeout(reloadTimer);
  unsubWs?.();
  if (remoteSession.value) {
    void stopRemote();
  }
});
</script>

<style scoped>
.worker-strip {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.worker-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
}
.dot.off {
  background: #ef4444;
}
.meta-line {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.remote-box {
  margin-bottom: 18px;
  border-color: var(--brand);
}
.remote-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 12px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--border);
}
.remote-grid {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: 20px;
}
.screen-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.screen-stage {
  position: relative;
  width: 280px;
  min-height: 520px;
  background: #0f172a;
  border-radius: 22px;
  overflow: hidden;
  border: 6px solid #1e293b;
  display: grid;
  place-items: center;
  cursor: crosshair;
  user-select: none;
}
.screen-stage.readonly {
  cursor: default;
}
.screen-stage img {
  width: 100%;
  height: auto;
  display: block;
}
.tap-dot {
  position: absolute;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 3px solid #14b8a6;
  background: rgba(20, 184, 166, 0.35);
  transform: translate(-50%, -50%);
  pointer-events: none;
}
.screen-loading {
  color: #94a3b8;
  font-size: 12.5px;
}
.device-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 14px;
}
.device-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.dev-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}
.dev-title {
  font-size: 15px;
}
.hw-box {
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.5px;
}
.hw-row {
  display: flex;
  gap: 8px;
  align-items: baseline;
}
.hw-lbl {
  width: 66px;
  flex-shrink: 0;
  color: var(--ink-tertiary);
  font-size: 12px;
}
.hw-val {
  color: var(--ink-primary);
  font-weight: 500;
  word-break: break-word;
}
.lock-bar {
  font-size: 12px;
  color: #92400e;
  background: #fef3c7;
  border-radius: 6px;
  padding: 4px 8px;
}
.dev-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.dev-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 10px;
  margin-top: 4px;
  border-top: 1px solid var(--border);
}
</style>
