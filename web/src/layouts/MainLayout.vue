<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="sidebar-head">
        <div class="brand-mark">MAT</div>
        <div>
          <div class="brand-title">MAT-Platform</div>
          <div class="brand-sub">Android · v4.3</div>
        </div>
      </div>

      <nav class="nav-body">
        <template v-for="group in navGroups" :key="group.title">
          <div class="nav-sec">{{ group.title }}</div>
          <button
            v-for="item in group.items"
            :key="item.path"
            type="button"
            class="nav-item"
            :class="{ active: route.path === item.path || route.path.startsWith(item.path + '/') }"
            @click="router.push(item.path)"
          >
            <span>{{ item.label }}</span>
          </button>
        </template>
      </nav>

      <div class="sidebar-foot">
        <span class="dot" :class="{ off: store.workersOnline === 0 }"></span>
        <div>
          <div class="foot-title">Workers {{ store.workersOnline }}/{{ store.workersTotal }} 在线</div>
          <div class="foot-sub">SQLite WAL · Windows 本地</div>
        </div>
      </div>
    </aside>

    <div class="main-col">
      <header class="topbar">
        <div class="project-box">
          <span class="proj-label">项目</span>
          <el-select
            :model-value="store.currentProjectId"
            size="small"
            style="width: 170px"
            @change="onSwitchProject"
          >
            <el-option v-for="p in store.projects" :key="p.id" :label="p.name" :value="p.id" />
          </el-select>
          <el-button size="small" text @click="router.push('/settings')">设置</el-button>
        </div>

        <span class="crumb">/ <b>{{ route.meta.title || "工作台" }}</b></span>
        <div class="spacer"></div>

        <el-tag size="small" type="info">{{ store.username || "admin" }}</el-tag>
        <el-button size="small" text @click="onLogout">退出</el-button>
      </header>

      <main class="page-wrap">
        <router-view />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAppStore } from "../stores/app";

const route = useRoute();
const router = useRouter();
const store = useAppStore();

const navGroups = [
  { title: "工作台", items: [{ path: "/overview", label: "总览工作台" }] },
  {
    title: "执行与智能",
    items: [
      { path: "/explore", label: "智能建模" },
      { path: "/tasks", label: "任务计划" },
    ],
  },
  {
    title: "测试资产",
    items: [
      { path: "/devices", label: "设备中心" },
      { path: "/apps", label: "应用中心" },
      { path: "/cases", label: "用例中心" },
    ],
  },
  {
    title: "质量与洞察",
    items: [
      { path: "/bugs", label: "Bug 缺陷池" },
      { path: "/reports", label: "报告与推送" },
    ],
  },
  {
    title: "AI 与系统",
    items: [
      { path: "/models", label: "AI 模型与成本" },
      { path: "/settings", label: "平台设置与 CI" },
    ],
  },
];

onMounted(() => {
  if (!store.username) {
    void store.bootstrap();
  }
});

function onSwitchProject(id: string) {
  store.setProject(id);
}

async function onLogout() {
  await store.logout();
  await router.push("/login");
}
</script>

<style scoped>
.app-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
}
.sidebar {
  background: var(--nav-bg);
  color: var(--nav-ink);
  position: sticky;
  top: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--nav-border);
}
.sidebar-head {
  padding: 16px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--nav-border);
}
.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: linear-gradient(135deg, #14b8a6, #0d7a72);
  color: #fff;
  display: grid;
  place-items: center;
  font-weight: 800;
  font-size: 12px;
}
.brand-title {
  color: #f8fafc;
  font-weight: 700;
  font-size: 14.5px;
}
.brand-sub {
  color: #64748b;
  font-size: 11px;
}
.nav-body {
  padding: 10px;
  flex: 1;
  overflow-y: auto;
}
.nav-sec {
  margin: 14px 10px 6px;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
  letter-spacing: 0.06em;
}
.nav-item {
  width: 100%;
  border: 0;
  background: transparent;
  color: var(--nav-ink);
  border-radius: 8px;
  padding: 8px 10px;
  margin-bottom: 2px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  cursor: pointer;
  font-size: 13px;
}
.nav-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #fff;
}
.nav-item.active {
  background: var(--nav-active-bg);
  color: var(--nav-active-ink);
  font-weight: 600;
}
.nav-tag {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.08);
  color: #94a3b8;
}
.sidebar-foot {
  padding: 12px 14px;
  border-top: 1px solid var(--nav-border);
  display: flex;
  align-items: center;
  gap: 10px;
  background: rgba(0, 0, 0, 0.14);
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.22);
}
.dot.off {
  background: #ef4444;
  box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.22);
}
.foot-title {
  color: #f8fafc;
  font-size: 12px;
  font-weight: 600;
}
.foot-sub {
  color: #94a3b8;
  font-size: 11px;
}
.main-col {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.topbar {
  height: 56px;
  background: #fff;
  border-bottom: 1px solid var(--border);
  padding: 0 22px;
  display: flex;
  align-items: center;
  gap: 12px;
  position: sticky;
  top: 0;
  z-index: 10;
}
.project-box {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.proj-label {
  font-size: 12px;
  color: var(--ink-tertiary);
}
.crumb {
  color: var(--ink-tertiary);
  font-size: 13px;
}
.crumb b {
  color: var(--ink-primary);
}
.spacer {
  flex: 1;
}
.page-wrap {
  padding: 22px 24px 36px;
  max-width: 1560px;
  width: 100%;
  margin: 0 auto;
}
</style>
