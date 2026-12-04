<template>
  <div>
    <div class="page-header">
      <div>
        <h1>用例中心</h1>
        <p class="sub">统一维护 MobileDSL 用例、测试套件、参数化数据集、动态账号池及白名单固定验证码</p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button v-if="activeTab === 'cases'" @click="exportCases">导出 YAML</el-button>
        <el-button v-if="activeTab === 'cases'" @click="triggerYamlImport">导入 YAML</el-button>
        <input ref="yamlFileRef" type="file" accept=".yml,.yaml" style="display: none" @change="onYamlFileSelected" />
        <el-button v-if="activeTab === 'cases'" type="primary" @click="openNewCase">新建用例</el-button>
        <el-button v-if="activeTab === 'suites'" type="primary" @click="openCreateSuiteDialog">新建套件</el-button>
        <el-button v-if="activeTab === 'datasets'" type="primary" @click="showDatasetDialog = true">导入数据集</el-button>
        <el-button v-if="activeTab === 'accounts'" type="primary" @click="showAccountDialog = true">新增测试账号</el-button>
        <el-button v-if="activeTab === 'env'" type="primary" @click="showEnvDialog = true">新增白名单凭证</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="surface-card">
      <!-- 1. 用例库 -->
      <el-tab-pane label="用例库" name="cases">
        <div class="toolbar">
          <el-input v-model="caseFilter.q" placeholder="搜索用例标识或标题" clearable style="width: 240px" @change="loadCases" />
          <el-select v-model="caseFilter.status" placeholder="状态" clearable style="width: 130px" @change="loadCases">
            <el-option label="ACTIVE" value="ACTIVE" />
            <el-option label="DRAFT" value="DRAFT" />
            <el-option label="ARCHIVED" value="ARCHIVED" />
          </el-select>
          <el-button @click="loadCases">查询</el-button>
        </div>
        <el-table :data="cases" size="small" empty-text="暂无用例，请点击右上角新建">
          <el-table-column label="用例标题 / Key" min-width="210">
            <template #default="{ row }">
              <el-link type="primary" @click="router.push(`/cases/${row.id}/edit`)">{{ row.title }}</el-link>
              <div class="sub-cell">{{ row.case_key }} · {{ row.app_id_str || "未指定包名" }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="priority" label="优先级" width="80" />
          <el-table-column prop="status" label="状态" width="130">
            <template #default="{ row }">
              <el-select :model-value="row.status" size="small" @change="(v: string) => changeCaseStatus(row.id, v)">
                <el-option label="ACTIVE" value="ACTIVE" />
                <el-option label="DRAFT" value="DRAFT" />
                <el-option label="ARCHIVED" value="ARCHIVED" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="版本" width="75">
            <template #default="{ row }">v{{ row.current_version }}</template>
          </el-table-column>
          <el-table-column label="数据集" width="110">
            <template #default="{ row }">{{ row.dataset_name || "—" }}</template>
          </el-table-column>
          <el-table-column label="最新执行结果" width="160">
            <template #default="{ row }">
              <div v-if="row.last_run_status" style="cursor: pointer" @click="openCaseResult(row)">
                <el-tag :type="runStatusTag(row.last_run_status)" size="small">
                  {{ row.last_run_status }}
                </el-tag>
                <div v-if="row.last_run_at" class="sub-cell">{{ formatShortTime(row.last_run_at) }}</div>
              </div>
              <span v-else class="sub-cell">未执行</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="265" fixed="right">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="router.push(`/cases/${row.id}/edit`)">编辑</el-button>
              <el-button size="small" text type="warning" @click="openDebugDialog(row)">调试运行</el-button>
              <el-button size="small" text type="success" @click="openCaseResult(row)">结果/日志</el-button>
              <el-button size="small" text type="danger" @click="deleteCase(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 2. 测试套件 -->
      <el-tab-pane label="测试套件" name="suites">
        <el-table :data="suites" size="small" empty-text="暂无套件">
          <el-table-column prop="name" label="套件名称" min-width="180" />
          <el-table-column label="包含用例数" width="110">
            <template #default="{ row }">{{ (row.case_ids_json || []).length }} 条</template>
          </el-table-column>
          <el-table-column label="单次前置用例 (Q5)" min-width="180">
            <template #default="{ row }">{{ caseTitleById(row.setup_case_id) || "未配置" }}</template>
          </el-table-column>
          <el-table-column prop="fail_strategy" label="失败策略" width="110" />
          <el-table-column prop="description" label="说明" min-width="180" />
          <el-table-column label="操作" width="140">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="openEditSuiteDialog(row)">编辑</el-button>
              <el-button size="small" text type="danger" @click="deleteSuite(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 3. 数据集 -->
      <el-tab-pane label="参数化数据集" name="datasets">
        <el-table :data="datasets" size="small" empty-text="暂无数据集">
          <el-table-column prop="name" label="数据集名称" min-width="180" />
          <el-table-column label="字段列" min-width="200">
            <template #default="{ row }">{{ (row.columns_json || []).join(", ") }}</template>
          </el-table-column>
          <el-table-column label="数据行数" width="100">
            <template #default="{ row }">{{ row.row_count }} 行</template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="danger" @click="deleteDataset(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 4. 动态账号池 -->
      <el-tab-pane label="动态账号池" name="accounts">
        <div v-if="Object.keys(poolStats).length" class="pool-bar">
          <el-tag v-for="(st, tag) in poolStats" :key="tag" size="small" type="success" style="margin-right: 8px">
            标签 {{ tag }}：空闲 {{ st.idle }} / 总计 {{ st.total }}
          </el-tag>
        </div>
        <el-table :data="accounts" size="small" empty-text="暂无测试账号（密码 AES-256-GCM 加密存储）">
          <el-table-column prop="alias" label="别名 (alias)" width="150" />
          <el-table-column prop="username" label="登录账号" min-width="160" />
          <el-table-column label="密码" width="100">
            <template #default="{ row }"><code>{{ row.password_masked }}</code></template>
          </el-table-column>
          <el-table-column label="标签池" min-width="160">
            <template #default="{ row }">
              <el-tag v-for="t in row.tags_json || []" :key="t" size="small" style="margin-right: 4px">{{ t }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="锁定状态" width="120">
            <template #default="{ row }">
              <el-tag :type="row.occupied_by_task_run_id ? 'warning' : 'success'" size="small">
                {{ row.occupied_by_task_run_id ? "占用中" : "空闲" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="danger" @click="deleteAccount(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 5. 白名单与固定验证码 (Q9/D4/A4) -->
      <el-tab-pane label="白名单与固定验证码" name="env">
        <el-table :data="envCreds" size="small" empty-text="暂无测试环境白名单凭证（验证码密文落库，仅展示 ****** 掩码）">
          <el-table-column prop="name" label="凭证名称" min-width="180" />
          <el-table-column prop="whitelist_account" label="白名单账号 / 手机号" min-width="180" />
          <el-table-column label="固定验证码" width="140">
            <template #default="{ row }"><code>{{ row.fixed_captcha_masked || "未设置" }}</code></template>
          </el-table-column>
          <el-table-column prop="note" label="适用环境说明" min-width="200" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button size="small" text type="danger" @click="deleteEnvCred(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Dialogs -->
    <el-dialog
      v-model="showSuiteDialog"
      :title="editingSuiteId ? '编辑测试套件' : '新建测试套件'"
      width="780px"
      destroy-on-close
    >
      <el-form :model="suiteForm" label-width="110px">
        <div style="display: grid; grid-template-columns: 1fr 220px; gap: 12px">
          <el-form-item label="套件名称" required>
            <el-input v-model="suiteForm.name" placeholder="如：主干全量回归套件" />
          </el-form-item>
          <el-form-item label="失败策略" label-width="80px">
            <el-select v-model="suiteForm.fail_strategy" style="width: 100%">
              <el-option label="继续执行 (CONTINUE)" value="CONTINUE" />
              <el-option label="遇失败停止 (STOP)" value="STOP" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="单次前置用例">
          <el-select v-model="suiteForm.setup_case_id" clearable filterable style="width: 100%" placeholder="可选：每台设备整批前仅执行 1 次">
            <el-option v-for="c in allProjectCases" :key="c.id" :label="`${c.title} (${c.case_key})`" :value="c.id" />
          </el-select>
        </el-form-item>

        <!-- 批量用例选择器 -->
        <el-form-item label="包含用例" required>
          <div class="suite-picker">
            <div class="suite-picker-filters">
              <el-input
                v-model="suiteCaseFilter.q"
                size="small"
                clearable
                placeholder="搜索用例标题 / Key / 标签"
                style="flex: 1; min-width: 180px"
              />
              <el-select v-model="suiteCaseFilter.status" size="small" clearable placeholder="状态" style="width: 110px">
                <el-option label="ACTIVE" value="ACTIVE" />
                <el-option label="DRAFT" value="DRAFT" />
                <el-option label="ARCHIVED" value="ARCHIVED" />
              </el-select>
              <el-select v-model="suiteCaseFilter.priority" size="small" clearable placeholder="优先级" style="width: 96px">
                <el-option label="P0" value="P0" />
                <el-option label="P1" value="P1" />
                <el-option label="P2" value="P2" />
              </el-select>
            </div>

            <div class="suite-picker-actions">
              <div style="display: flex; gap: 6px; flex-wrap: wrap">
                <el-button size="small" type="primary" plain @click="selectAllFilteredSuiteCases">
                  全选当前筛选 ({{ filteredSuiteCases.length }})
                </el-button>
                <el-button size="small" plain @click="invertFilteredSuiteCases">反选当前筛选</el-button>
                <el-button size="small" type="success" plain @click="selectAllActiveSuiteCases">
                  一键全选 ACTIVE
                </el-button>
                <el-button size="small" plain :disabled="!suiteForm.case_ids_json.length" @click="clearSuiteCaseSelection">
                  清空已选
                </el-button>
              </div>
              <el-tag size="small" :type="suiteForm.case_ids_json.length ? 'primary' : 'info'">
                已选 {{ suiteForm.case_ids_json.length }} / 共 {{ allProjectCases.length }} 条
              </el-tag>
            </div>

            <el-table
              :data="filteredSuiteCases"
              size="small"
              max-height="270"
              border
              empty-text="无匹配的用例，请调整筛选条件"
              @row-click="toggleSuiteCaseRow"
            >
              <el-table-column width="44" align="center">
                <template #header>
                  <el-checkbox
                    :model-value="isAllFilteredSelected"
                    :indeterminate="isSomeFilteredSelected"
                    @change="onHeaderToggleFilteredCases"
                  />
                </template>
                <template #default="{ row }">
                  <el-checkbox
                    :model-value="isSuiteCaseSelected(row.id)"
                    @click.stop
                    @change="(val: any) => setSuiteCaseSelected(row.id, Boolean(val))"
                  />
                </template>
              </el-table-column>
              <el-table-column label="用例标题 / Key" min-width="260">
                <template #default="{ row }">
                  <div style="line-height: 1.35">
                    <b>{{ row.title }}</b>
                    <div class="sub-cell">{{ row.case_key }} · {{ row.app_id_str || "未指定包名" }}</div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column prop="priority" label="优先级" width="70" align="center" />
              <el-table-column label="状态" width="90" align="center">
                <template #default="{ row }">
                  <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'info'" size="small">{{ row.status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="最新结果" width="96" align="center">
                <template #default="{ row }">
                  <el-tag v-if="row.last_run_status" :type="runStatusTag(row.last_run_status)" size="small">
                    {{ row.last_run_status }}
                  </el-tag>
                  <span v-else class="sub-cell">—</span>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-form-item>

        <el-form-item label="说明">
          <el-input v-model="suiteForm.description" placeholder="可选：套件用途或触发场景说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showSuiteDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingSuite" @click="saveSuite">
          {{ editingSuiteId ? "保存修改" : "创建套件" }}（{{ suiteForm.case_ids_json.length }} 条用例）
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showDatasetDialog" title="导入参数化数据集" width="520px">
      <el-form :model="dsForm" label-width="100px">
        <el-form-item label="数据集名称"><el-input v-model="dsForm.name" /></el-form-item>
        <el-form-item label="格式">
          <el-radio-group v-model="dsForm.format">
            <el-radio value="json">JSON 数组</el-radio>
            <el-radio value="csv">CSV</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="数据内容">
          <el-input v-model="dsForm.content" type="textarea" :rows="8" placeholder='[{"keyword":"手机"},{"keyword":"耳机"}]' />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showDatasetDialog = false">取消</el-button>
        <el-button type="primary" @click="createDataset">导入</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showAccountDialog" title="新增测试账号（加密存储）" width="460px">
      <el-form :model="accForm" label-width="96px">
        <el-form-item label="别名 alias"><el-input v-model="accForm.alias" placeholder="vip_user_1" /></el-form-item>
        <el-form-item label="账号"><el-input v-model="accForm.username" placeholder="13800001111" /></el-form-item>
        <el-form-item label="密码"><el-input v-model="accForm.secret" type="password" show-password /></el-form-item>
        <el-form-item label="池标签"><el-input v-model="accForm.tagsText" placeholder="逗号分隔，如 buyer,vip" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAccountDialog = false">取消</el-button>
        <el-button type="primary" @click="createAccount">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showEnvDialog" title="新增测试环境白名单与固定验证码" width="480px">
      <el-form :model="envForm" label-width="110px">
        <el-form-item label="凭证名称"><el-input v-model="envForm.name" placeholder="预发白名单-主测号" /></el-form-item>
        <el-form-item label="白名单账号"><el-input v-model="envForm.whitelist_account" placeholder="13900008888" /></el-form-item>
        <el-form-item label="固定验证码"><el-input v-model="envForm.fixed_captcha" type="password" show-password placeholder="如 123456（加密落库）" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="envForm.note" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEnvDialog = false">取消</el-button>
        <el-button type="primary" @click="createEnvCred">保存</el-button>
      </template>
    </el-dialog>

    <!-- 用例单条调试运行弹窗 (需求3) -->
    <el-dialog v-model="showDebugDialog" :title="`调试运行 · ${debugTargetCase?.title || ''}`" width="480px">
      <el-form label-width="96px">
        <el-form-item label="选择设备" required>
          <el-select v-model="debugDeviceId" filterable style="width: 100%" placeholder="选择在线设备">
            <el-option v-for="d in devices" :key="d.id" :label="formatDeviceOptionLabel(d)" :value="d.id">
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; line-height: 1.35; padding: 2px 0">
                <div>
                  <b>{{ formatDeviceTitle(d) }}</b>
                  <span style="font-size: 11.5px; color: #64748b; margin-left: 6px">{{ d.serial }}</span>
                  <div style="font-size: 11.5px; color: #475569">{{ formatDeviceConfigSummary(d) }}</div>
                </div>
                <el-tag size="small" :type="d.status === 'IDLE' ? 'success' : 'warning'">{{ d.status }}</el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showDebugDialog = false">取消</el-button>
        <el-button type="primary" :loading="debugRunning" @click="confirmDebugRun">立即调试运行</el-button>
      </template>
    </el-dialog>

    <!-- 用例最新执行结果、步骤截图与日志抽屉 (需求3) -->
    <CaseRunResultDrawer
      v-model="showResultDrawer"
      mode="case"
      :target-id="resultCaseId"
      :title="resultCaseTitle"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { apiRequest } from "../api/client";
import { uiWs } from "../api/ws";
import { useAppStore } from "../stores/app";
import CaseRunResultDrawer from "../components/CaseRunResultDrawer.vue";
import {
  formatDeviceConfigSummary,
  formatDeviceOptionLabel,
  formatDeviceTitle,
} from "../utils/device";

const router = useRouter();
const store = useAppStore();
const activeTab = ref("cases");
const yamlFileRef = ref<HTMLInputElement | null>(null);

const cases = ref<any[]>([]);
const allProjectCases = ref<any[]>([]);
const suites = ref<any[]>([]);
const datasets = ref<any[]>([]);
const accounts = ref<any[]>([]);
const poolStats = ref<Record<string, { total: number; idle: number }>>({});
const envCreds = ref<any[]>([]);

const caseFilter = reactive({ q: "", status: "" });
const showSuiteDialog = ref(false);
const editingSuiteId = ref("");
const savingSuite = ref(false);
const suiteCaseFilter = reactive({ q: "", status: "", priority: "" });
const suiteForm = reactive<{
  name: string;
  setup_case_id: string;
  case_ids_json: string[];
  fail_strategy: "CONTINUE" | "STOP";
  description: string;
}>({
  name: "",
  setup_case_id: "",
  case_ids_json: [],
  fail_strategy: "CONTINUE",
  description: "",
});

const filteredSuiteCases = computed(() => {
  const q = suiteCaseFilter.q.trim().toLowerCase();
  return allProjectCases.value.filter((c) => {
    if (suiteCaseFilter.status && c.status !== suiteCaseFilter.status) return false;
    if (suiteCaseFilter.priority && c.priority !== suiteCaseFilter.priority) return false;
    if (q) {
      const hitTitle = (c.title || "").toLowerCase().includes(q);
      const hitKey = (c.case_key || "").toLowerCase().includes(q);
      const hitTag = (c.tags_json || []).some((t: string) => t.toLowerCase().includes(q));
      if (!hitTitle && !hitKey && !hitTag) return false;
    }
    return true;
  });
});

function isSuiteCaseSelected(id: string): boolean {
  return suiteForm.case_ids_json.includes(id);
}

function setSuiteCaseSelected(id: string, checked: boolean) {
  const exists = suiteForm.case_ids_json.includes(id);
  if (checked && !exists) suiteForm.case_ids_json.push(id);
  else if (!checked && exists) {
    suiteForm.case_ids_json = suiteForm.case_ids_json.filter((x) => x !== id);
  }
}

function toggleSuiteCaseRow(row: any) {
  setSuiteCaseSelected(row.id, !isSuiteCaseSelected(row.id));
}

const isAllFilteredSelected = computed(
  () =>
    filteredSuiteCases.value.length > 0 &&
    filteredSuiteCases.value.every((c) => suiteForm.case_ids_json.includes(c.id)),
);

const isSomeFilteredSelected = computed(() => {
  const cnt = filteredSuiteCases.value.filter((c) => suiteForm.case_ids_json.includes(c.id)).length;
  return cnt > 0 && cnt < filteredSuiteCases.value.length;
});

function onHeaderToggleFilteredCases(val: any) {
  const checked = Boolean(val);
  const targetIds = filteredSuiteCases.value.map((c) => c.id);
  if (checked) {
    const merged = new Set([...suiteForm.case_ids_json, ...targetIds]);
    suiteForm.case_ids_json = Array.from(merged);
  } else {
    const removeSet = new Set(targetIds);
    suiteForm.case_ids_json = suiteForm.case_ids_json.filter((id) => !removeSet.has(id));
  }
}

function selectAllFilteredSuiteCases() {
  const merged = new Set([...suiteForm.case_ids_json, ...filteredSuiteCases.value.map((c) => c.id)]);
  suiteForm.case_ids_json = Array.from(merged);
}

function invertFilteredSuiteCases() {
  const cur = new Set(suiteForm.case_ids_json);
  for (const c of filteredSuiteCases.value) {
    if (cur.has(c.id)) cur.delete(c.id);
    else cur.add(c.id);
  }
  suiteForm.case_ids_json = Array.from(cur);
}

function selectAllActiveSuiteCases() {
  const activeIds = allProjectCases.value.filter((c) => c.status === "ACTIVE").map((c) => c.id);
  suiteForm.case_ids_json = Array.from(new Set(activeIds));
}

function clearSuiteCaseSelection() {
  suiteForm.case_ids_json = [];
}
const showDatasetDialog = ref(false);
const dsForm = reactive({ name: "", format: "json", content: '[{"keyword":"手机"},{"keyword":"耳机"}]' });
const showAccountDialog = ref(false);
const accForm = reactive({ alias: "", username: "", secret: "", tagsText: "buyer" });
const showEnvDialog = ref(false);
const envForm = reactive({ name: "", whitelist_account: "", fixed_captcha: "", note: "" });

const devices = ref<any[]>([]);
const showDebugDialog = ref(false);
const debugTargetCase = ref<any>(null);
const debugDeviceId = ref("");
const debugRunning = ref(false);

const showResultDrawer = ref(false);
const resultCaseId = ref("");
const resultCaseTitle = ref("");

function runStatusTag(s: string): "success" | "danger" | "warning" | "info" {
  if (s === "PASSED") return "success";
  if (s === "HEALED_PASS" || s === "RUNNING") return "warning";
  if (s === "FAILED") return "danger";
  return "info";
}

function formatShortTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

function openCaseResult(row: any) {
  resultCaseId.value = row.id;
  resultCaseTitle.value = row.title || row.case_key;
  showResultDrawer.value = true;
}

async function openDebugDialog(row: any) {
  debugTargetCase.value = row;
  showDebugDialog.value = true;
  const dRes = await apiRequest("/api/v1/devices");
  devices.value = dRes.items || [];
  const idle = devices.value.find((d) => d.status === "IDLE") || devices.value[0];
  if (idle && !debugDeviceId.value) debugDeviceId.value = idle.id;
}

async function confirmDebugRun() {
  if (!debugTargetCase.value || !debugDeviceId.value) {
    ElMessage.warning("请选择执行设备");
    return;
  }
  debugRunning.value = true;
  try {
    await apiRequest(`/api/v1/cases/${debugTargetCase.value.id}/debug-run`, {
      method: "POST",
      body: { device_id: debugDeviceId.value },
    });
    showDebugDialog.value = false;
    ElMessage.success("单条调试任务已派发至设备，执行完成后将自动刷新最新结果");
    await loadCases();
    openCaseResult(debugTargetCase.value);
  } catch (err: any) {
    ElMessage.error(err?.message || "调试派发失败");
  } finally {
    debugRunning.value = false;
  }
}

function caseTitleById(id: string | null) {
  if (!id) return "";
  return (
    allProjectCases.value.find((c) => c.id === id)?.title ||
    cases.value.find((c) => c.id === id)?.title ||
    id
  );
}

async function loadCases() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/cases", {
    query: {
      project_id: store.currentProjectId,
      q: caseFilter.q,
      status: caseFilter.status,
      page: 1,
      size: 100,
    },
  });
  cases.value = res.items || [];
  if (!caseFilter.q && !caseFilter.status) {
    allProjectCases.value = cases.value;
  }
}

async function ensureAllProjectCasesLoaded() {
  if (!store.currentProjectId) return;
  const res = await apiRequest("/api/v1/cases", {
    query: { project_id: store.currentProjectId, page: 1, size: 100 },
  });
  allProjectCases.value = res.items || [];
}

async function loadAll() {
  if (!store.currentProjectId) return;
  await loadCases();
  const [sRes, dRes, aRes, eRes] = await Promise.all([
    apiRequest("/api/v1/suites", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/datasets", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/accounts", { query: { project_id: store.currentProjectId } }),
    apiRequest("/api/v1/env-credentials", { query: { project_id: store.currentProjectId } }),
  ]);
  suites.value = sRes.items || [];
  datasets.value = dRes.items || [];
  accounts.value = aRes.items || [];
  poolStats.value = aRes.pool_stats || {};
  envCreds.value = eRes.items || [];
}

async function openNewCase() {
  const key = `case_${Date.now().toString().slice(-6)}`;
  const created = await apiRequest("/api/v1/cases", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      case_key: key,
      title: `新建用例 ${key}`,
      app_id_str: "com.example.app",
      priority: "P1",
      yaml_text: `dsl_version: '1.0'\ncase_id: ${key}\ntitle: 新建用例 ${key}\napp_id: com.example.app\nsteps:\n  - id: s1\n    action: LAUNCH_APP\n    desc: 启动应用\n`,
    },
  });
  await router.push(`/cases/${created.id}/edit`);
}

async function changeCaseStatus(id: string, status: string) {
  await apiRequest(`/api/v1/cases/${id}/status`, { method: "PATCH", body: { status } });
  ElMessage.success("状态已更新（不产生新版本快照）");
  await loadCases();
}

async function deleteCase(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除用例「${row.title}」？`, "删除确认", { type: "warning" });
    await apiRequest(`/api/v1/cases/${row.id}`, { method: "DELETE" });
    ElMessage.success("已删除");
    await loadCases();
  } catch (err: any) {
    if (err !== "cancel") ElMessage.error(err?.message || "删除失败");
  }
}

function triggerYamlImport() {
  yamlFileRef.value?.click();
}

async function onYamlFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  try {
    const fd = new FormData();
    fd.append("project_id", store.currentProjectId);
    fd.append("file", file);
    await apiRequest("/api/v1/cases/import", { method: "POST", body: fd });
    ElMessage.success("YAML 用例导入成功");
    await loadCases();
  } catch (err: any) {
    ElMessage.error(err?.message || "导入失败");
  }
}

function exportCases() {
  window.open(`/api/v1/cases/export?project_id=${encodeURIComponent(store.currentProjectId)}`, "_blank");
}

async function openCreateSuiteDialog() {
  editingSuiteId.value = "";
  suiteForm.name = "";
  suiteForm.setup_case_id = "";
  suiteForm.case_ids_json = [];
  suiteForm.fail_strategy = "CONTINUE";
  suiteForm.description = "";
  suiteCaseFilter.q = "";
  suiteCaseFilter.status = "";
  suiteCaseFilter.priority = "";
  await ensureAllProjectCasesLoaded();
  showSuiteDialog.value = true;
}

async function openEditSuiteDialog(row: any) {
  editingSuiteId.value = row.id;
  suiteForm.name = row.name || "";
  suiteForm.setup_case_id = row.setup_case_id || "";
  suiteForm.case_ids_json = [...(row.case_ids_json || [])];
  suiteForm.fail_strategy = row.fail_strategy === "STOP" ? "STOP" : "CONTINUE";
  suiteForm.description = row.description || "";
  suiteCaseFilter.q = "";
  suiteCaseFilter.status = "";
  suiteCaseFilter.priority = "";
  await ensureAllProjectCasesLoaded();
  showSuiteDialog.value = true;
}

async function saveSuite() {
  if (!suiteForm.name.trim()) {
    ElMessage.warning("请输入测试套件名称");
    return;
  }
  if (!suiteForm.case_ids_json.length) {
    ElMessage.warning("请至少选择 1 条用例加入测试套件");
    return;
  }
  savingSuite.value = true;
  try {
    const body = {
      project_id: store.currentProjectId,
      name: suiteForm.name.trim(),
      setup_case_id: suiteForm.setup_case_id || null,
      case_ids_json: suiteForm.case_ids_json,
      fail_strategy: suiteForm.fail_strategy,
      description: suiteForm.description.trim(),
    };
    if (editingSuiteId.value) {
      await apiRequest(`/api/v1/suites/${editingSuiteId.value}`, { method: "PUT", body });
      ElMessage.success(`套件「${body.name}」已更新（含 ${body.case_ids_json.length} 条用例）`);
    } else {
      await apiRequest("/api/v1/suites", { method: "POST", body });
      ElMessage.success(`套件「${body.name}」已创建（含 ${body.case_ids_json.length} 条用例）`);
    }
    showSuiteDialog.value = false;
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "保存套件失败");
  } finally {
    savingSuite.value = false;
  }
}

async function deleteSuite(row: any) {
  await apiRequest(`/api/v1/suites/${row.id}`, { method: "DELETE" });
  ElMessage.success("已删除");
  await loadAll();
}

async function createDataset() {
  await apiRequest("/api/v1/datasets/import", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      name: dsForm.name,
      format: dsForm.format,
      content: dsForm.content,
    },
  });
  showDatasetDialog.value = false;
  ElMessage.success("数据集已导入");
  await loadAll();
}

async function deleteDataset(row: any) {
  await apiRequest(`/api/v1/datasets/${row.id}`, { method: "DELETE" });
  ElMessage.success("已删除");
  await loadAll();
}

async function createAccount() {
  const tags = accForm.tagsText
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  await apiRequest("/api/v1/accounts", {
    method: "POST",
    body: {
      project_id: store.currentProjectId,
      alias: accForm.alias,
      username: accForm.username,
      secret: accForm.secret,
      tags_json: tags,
    },
  });
  showAccountDialog.value = false;
  Object.assign(accForm, { alias: "", username: "", secret: "", tagsText: "buyer" });
  ElMessage.success("账号已加密入库");
  await loadAll();
}

async function deleteAccount(row: any) {
  try {
    await apiRequest(`/api/v1/accounts/${row.id}`, { method: "DELETE" });
    ElMessage.success("已删除");
    await loadAll();
  } catch (err: any) {
    ElMessage.error(err?.message || "删除失败");
  }
}

async function createEnvCred() {
  await apiRequest("/api/v1/env-credentials", {
    method: "POST",
    body: { project_id: store.currentProjectId, ...envForm },
  });
  showEnvDialog.value = false;
  Object.assign(envForm, { name: "", whitelist_account: "", fixed_captcha: "", note: "" });
  ElMessage.success("白名单凭证已加密保存");
  await loadAll();
}

async function deleteEnvCred(row: any) {
  await apiRequest(`/api/v1/env-credentials/${row.id}`, { method: "DELETE" });
  ElMessage.success("已删除");
  await loadAll();
}

let unsubWs: (() => void) | null = null;
watch(() => store.currentProjectId, () => void loadAll());
onMounted(() => {
  void loadAll();
  unsubWs = uiWs.subscribe((msg) => {
    if (msg.type === "case.finished" || msg.type === "task.finished") {
      void loadCases();
    }
  });
});
onUnmounted(() => unsubWs?.());
</script>

<style scoped>
.toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}
.pool-bar {
  margin-bottom: 10px;
}
.sub-cell {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.suite-picker {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.suite-picker-filters {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.suite-picker-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
</style>
