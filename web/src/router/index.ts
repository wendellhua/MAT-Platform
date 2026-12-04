import { createRouter, createWebHashHistory } from "vue-router";
import { getStoredToken } from "../api/client";
import MainLayout from "../layouts/MainLayout.vue";
import LoginView from "../views/LoginView.vue";
import OverviewView from "../views/OverviewView.vue";
import DevicesView from "../views/DevicesView.vue";
import AppsView from "../views/AppsView.vue";
import AssetsView from "../views/AssetsView.vue";
import CaseEditorView from "../views/CaseEditorView.vue";
import TasksView from "../views/TasksView.vue";
import TaskDetailView from "../views/TaskDetailView.vue";
import ExploreView from "../views/ExploreView.vue";
import BugsView from "../views/BugsView.vue";
import ReportsView from "../views/ReportsView.vue";
import ModelsView from "../views/ModelsView.vue";
import SettingsView from "../views/SettingsView.vue";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView },
    {
      path: "/",
      component: MainLayout,
      redirect: "/overview",
      children: [
        { path: "overview", name: "overview", component: OverviewView, meta: { title: "总览工作台" } },
        { path: "explore", name: "explore", component: ExploreView, meta: { title: "智能建模" } },
        { path: "tasks", name: "tasks", component: TasksView, meta: { title: "任务计划" } },
        { path: "tasks/:id", name: "task-detail", component: TaskDetailView, meta: { title: "任务详情与排查" } },
        { path: "devices", name: "devices", component: DevicesView, meta: { title: "设备中心" } },
        { path: "apps", name: "apps", component: AppsView, meta: { title: "应用中心" } },
        { path: "cases", name: "cases", component: AssetsView, meta: { title: "用例中心" } },
        { path: "cases/:id/edit", name: "case-edit", component: CaseEditorView, meta: { title: "用例双栏编辑器" } },
        { path: "bugs", name: "bugs", component: BugsView, meta: { title: "Bug 缺陷池" } },
        { path: "reports", name: "reports", component: ReportsView, meta: { title: "报告与推送" } },
        { path: "models", name: "models", component: ModelsView, meta: { title: "AI 模型与成本" } },
        { path: "settings", name: "settings", component: SettingsView, meta: { title: "平台设置与 CI" } },
      ],
    },
  ],
});

router.beforeEach((to) => {
  const authed = Boolean(getStoredToken());
  if (to.path !== "/login" && !authed) {
    return "/login";
  }
  if (to.path === "/login" && authed) {
    return "/overview";
  }
  return true;
});

export default router;
