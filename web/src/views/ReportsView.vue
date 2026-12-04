<template>
  <div>
    <div class="page-header">
      <div>
        <h1>测试报告与消息推送</h1>
        <p class="sub">管理冻结快照报告（支持离线单文件 HTML/MD/JSON 导出与手动重生成新版本）、Webhook/邮件推送规则与重试日志</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadAll">刷新</el-button>
        <el-button v-if="activeTab === 'rules'" type="primary" @click="showRuleDialog = true">新增推送规则</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <!-- 1. 报告快照 -->
      <el-tab-pane label="报告快照" name="reports">
        <el-table :data="reports" size="small" empty-text="回归任务结束后将自动冻结 v1 快照报告">
          <el-table-column prop="task_name" label="回归任务" min-width="200">
            <template #default="{ row }">
              <b>{{ row.task_name }}</b>
              <el-tag size="small" style="margin-left: 6px">v{{ row.version }}</el-tag>
              <el-tag v-if="row.has_drift" size="small" type="warning" style="margin-left: 6px">状态已变化</el-tag>
              <div class="sub-cell">{{ row.generation_note || "自动冻结快照" }}</div>
            </template>
          </el-table-column>
          <el-table-column label="评分 / 通过率" width="150">
            <template #default="{ row }">
              <b>{{ row.score != null ? `${row.score} 分` : "—" }}</b>
              <span class="sub-cell"> · {{ row.pass_rate != null ? `${Math.round(row.pass_rate * 100)}%` : "—" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="risk_level" label="发版风险" width="100">
            <template #default="{ row }">
              <el-tag :type="row.risk_level === 'HIGH' ? 'danger' : row.risk_level === 'MEDIUM' ? 'warning' : 'success'" size="small">
                {{ row.risk_level }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="320" fixed="right">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="openDetail(row.id)">详情</el-button>
              <el-button size="small" text @click="exportFile(row.id, 'html')">HTML</el-button>
              <el-button size="small" text @click="exportFile(row.id, 'md')">MD</el-button>
              <el-button size="small" text @click="exportFile(row.id, 'json')">JSON</el-button>
              <el-button size="small" text type="warning" @click="regenerate(row.task_id)">重生成新版</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 2. 推送规则 -->
      <el-tab-pane label="推送规则" name="rules">
        <el-table :data="rules" size="small" empty-text="暂无推送规则，支持 Webhook (HMAC-SHA256 签名) 与 SMTP 邮件">
          <el-table-column prop="name" label="规则名称" width="170" />
          <el-table-column prop="channel_type" label="通道" width="100" />
          <el-table-column prop="target_summary" label="推送目标" min-width="220" />
          <el-table-column label="触发事件" min-width="200">
            <template #default="{ row }">
              <el-tag v-for="t in row.triggers_json || []" :key="t" size="small" style="margin-right: 4px">{{ t }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_enabled ? 'success' : 'info'" size="small">{{ row.is_enabled ? "启用" : "停用" }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="danger" @click="deleteRule(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 3. 推送与重试日志 -->
      <el-tab-pane label="推送日志" name="logs">
        <el-table :data="logs" size="small" empty-text="暂无推送历史记录">
          <el-table-column prop="trigger_event" label="事件" width="140" />
          <el-table-column prop="status" label="状态" width="110">
            <template #default="{ row }">
              <el-tag :type="row.status === 'SENT' ? 'success' : row.status === 'RETRYING' ? 'warning' : 'danger'" size="small">
                {{ row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="retry_count" label="已重试" width="80" />
          <el-table-column prop="response_detail" label="响应详情" min-width="220" />
          <el-table-column prop="created_at" label="时间" width="180" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="resendLog(row.id)">重发</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- 报告详情抽屉 -->
    <el-drawer v-model="showDetail" :title="`报告详情 · ${detail?.task_name || ''} v${detail?.version || 1}`" size="620px">
      <div v-if="detail">
        <el-alert
          v-if="detail.has_drift"
          type="warning"
          :closable="false"
          title="自愈复核或缺陷状态已变化，旧快照已冻结保留，可点击重生成新版本快照"
          style="margin-bottom: 12px"
        />
        <p>
          <b>评分：</b>{{ detail.score ?? "—" }} ·
          <b>有效通过率：</b>{{ detail.pass_rate != null ? `${Math.round(detail.pass_rate * 100)}%` : "—" }} ·
          <b>风险：</b>{{ detail.risk_level }}
        </p>
        <div v-if="detail.summary?.comparison_with_previous" class="box">
          <b>对比上次同套件回归：</b>
          新增失败 {{ detail.summary.comparison_with_previous.new_failures.length }} 条 ·
          已修复 {{ detail.summary.comparison_with_previous.fixed_cases.length }} 条 ·
          评分变化 {{ detail.summary.comparison_with_previous.score_delta }}
        </div>
        <h4>摘要 JSON</h4>
        <pre class="code-pre">{{ JSON.stringify(detail.summary, null, 2) }}</pre>
      </div>
    </el-drawer>

    <!-- 新增推送规则弹窗 -->
    <el-dialog v-model="showRuleDialog" title="新增推送规则" width="520px">
      <el-form :model="ruleForm" label-width="105px">
        <el-form-item label="规则名称"><el-input v-model="ruleForm.name" placeholder="研发企微/钉钉群通知" /></el-form-item>
        <el-form-item label="通道类型">
          <el-radio-group v-model="ruleForm.channel_type">
            <el-radio value="WEBHOOK">Webhook</el-radio>
            <el-radio value="EMAIL">SMTP 邮件</el-radio>
          </el-radio-group>
        </el-form-item>
        <template v-if="ruleForm.channel_type === 'WEBHOOK'">
          <el-form-item label="Webhook URL"><el-input v-model="ruleForm.url" placeholder="https://hook.example.com/mat" /></el-form-item>
          <el-form-item label="签名密钥"><el-input v-model="ruleForm.secret" type="password" show-password placeholder="用于 X-MATPlatform-Signature" /></el-form-item>
        </template>
        <template v-else>
          <el-form-item label="SMTP Host"><el-input v-model="ruleForm.host" placeholder="smtp.example.com" /></el-form-item>
          <el-form-item label="收件人"><el-input v-model="ruleForm.to" placeholder="qa@example.com,dev@example.com" /></el-form-item>
        </template>
        <el-form-item label="触发事件">
          <el-checkbox-group v-model="ruleForm.triggers_json">
            <el-checkbox value="TASK_FINISHED">任务完成</el-checkbox>
            <el-checkbox value="TASK_FAILED">失败/低通过率</el-checkbox>
            <el-checkbox value="P0_BUG">P0 缺陷即时</el-checkbox>
            <el-checkbox value="TAKEOVER">探索人工接管</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRuleDialog = false">取消</el-button>
        <el-button type="primary" @click="createRule">保存规则</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { apiRequest, getStoredToken } from "../api/client";
import { useAppStore } from "../stores/app";

const store = useAppStore();
const activeTab = ref("reports");
const reports = ref<any[]>([]);
const rules = ref<any[]>([]);
const logs = ref<any[]>([]);
const showDetail = ref(false);
const detail = ref<any>(null);

const showRuleDialog = ref(false);
const ruleForm = reactive({
  name: "",
  channel_type: "WEBHOOK",
  url: "",
  secret: "",
  host: "",
  to: "",
  triggers_json: ["TASK_FINISHED", "P0_BUG", "TAKEOVER"],
});

async function loadAll() {
  if (!store.currentProjectId) return;
  const [rRes, nrRes, nlRes] = await Promise.all([
    apiRequest("/api/v1/reports", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/notify-rules", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/notify-logs", { query: { project_id: store.currentProjectId } }),
  ]);
  reports.value = rRes.items || [];
  rules.value = nrRes.items || [];
  logs.value = nlRes.items || [];
}

async function openDetail(id: string) {
  detail.value = await apiRequest(`/api/v1/reports/${id}`);
  showDetail.value = true;
}

async function exportFile(id: string, format: "html" | "md" | "json") {
  const res = await fetch(`/api/v1/reports/${id}/export?format=${format}`, {
    headers: { Authorization: `Bearer ${getStoredToken()}` },
  });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `mat_report_${id.slice(0, 8)}.${format}`;
  a.click();
  URL.revokeObjectURL(url);
}

async function regenerate(taskId: string) {
  try {
    const rep = await apiRequest(`/api/v1/tasks/${taskId}/reports/regenerate`, {
      method: "POST",
      body: { generation_note: "人工复核后重生成快照" },
    });
    ElMessage.success(`已生成新快照版本 v${rep.version}`);
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "重生成失败");
  }
}

async function createRule() {
  const config =
    ruleForm.channel_type === "WEBHOOK"
      ? { url: ruleForm.url, secret: ruleForm.secret }
      : { host: ruleForm.host, to: ruleForm.to.split(",").map((s) => s.trim()).filter(Boolean) };
  await apiRequest("/api/v1/notify-rules", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      name: ruleForm.name,
      channel_type: ruleForm.channel_type,
      config,
      triggers_json: ruleForm.triggers_json,
    },
  });
  showRuleDialog.value = false;
  ElMessage.success("推送规则已加密保存");
  await loadAll();
}

async function deleteRule(id: string) {
  await apiRequest(`/api/v1/notify-rules/${id}`, { method: "DELETE" });
  ElMessage.success("规则已删除");
  await loadAll();
}

async function resendLog(id: string) {
  const res = await apiRequest(`/api/v1/notify-logs/${id}/resend`, { method: "POST" });
  ElMessage.info(`重发完成：${res.status} (${res.response_detail})`);
  await loadAll();
}

watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => void loadAll());
</script>

<style scoped>
.sub-cell {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.box {
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  font-size: 13px;
  margin-bottom: 12px;
}
.code-pre {
  background: #0f172a;
  color: #cbd5e1;
  padding: 12px;
  border-radius: 8px;
  font-size: 11.5px;
  overflow: auto;
  max-height: 460px;
}
</style>
