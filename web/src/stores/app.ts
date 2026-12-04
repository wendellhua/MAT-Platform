import { defineStore } from "pinia";
import { apiRequest, getStoredToken, setStoredToken } from "../api/client";
import { uiWs } from "../api/ws";

export interface ProjectItem {
  id: string;
  name: string;
  description: string;
  settings_json: Record<string, any>;
}

export const useAppStore = defineStore("app", {
  state: () => ({
    token: getStoredToken(),
    username: "",
    projects: [] as ProjectItem[],
    currentProjectId: localStorage.getItem("mat_project_id") || "",
    workersOnline: 0,
    workersTotal: 0,
  }),
  getters: {
    isAuthenticated: (state) => Boolean(state.token),
    currentProject: (state) =>
      state.projects.find((p) => p.id === state.currentProjectId) || state.projects[0] || null,
  },
  actions: {
    async login(username: string, password: string) {
      const res = await apiRequest<{ access_token: string; user: { username: string } }>(
        "/api/v1/auth/login",
        { method: "POST", body: { username, password } },
      );
      this.token = res.access_token;
      this.username = res.user.username;
      setStoredToken(res.access_token);
      await this.bootstrap();
    },
    async logout() {
      try {
        await apiRequest("/api/v1/auth/logout", { method: "POST" });
      } catch {
        // ignore
      }
      this.token = "";
      this.username = "";
      setStoredToken("");
      uiWs.disconnect();
    },
    async bootstrap() {
      if (!this.token) return;
      const [me, projRes, workerRes] = await Promise.all([
        apiRequest<{ username: string }>("/api/v1/auth/me"),
        apiRequest<{ items: ProjectItem[] }>("/api/v1/projects", { query: { page: 1, size: 100 } }),
        apiRequest<{ items: { status: string }[] }>("/api/v1/workers"),
      ]);
      this.username = me.username;
      this.projects = projRes.items;
      if (!this.projects.some((p) => p.id === this.currentProjectId) && this.projects[0]) {
        this.setProject(this.projects[0].id);
      }
      this.workersTotal = workerRes.items.length;
      this.workersOnline = workerRes.items.filter((w) => w.status === "ONLINE").length;
      uiWs.setProject(this.currentProjectId || null);
      void uiWs.connect();
    },
    setProject(projectId: string) {
      this.currentProjectId = projectId;
      localStorage.setItem("mat_project_id", projectId);
      uiWs.setProject(projectId);
    },
    async refreshProjects() {
      const projRes = await apiRequest<{ items: ProjectItem[] }>("/api/v1/projects", {
        query: { page: 1, size: 100 },
      });
      this.projects = projRes.items;
      if (!this.projects.some((p) => p.id === this.currentProjectId) && this.projects[0]) {
        this.setProject(this.projects[0].id);
      }
    },
  },
});
