import { apiRequest } from "./client";

type Listener = (msg: { type: string; data: any; project_id?: string; ts?: string }) => void;

export class UIWebSocketClient {
  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private pingTimer: number | null = null;
  private reconnectTimer: number | null = null;
  private stopped = false;
  private projectId: string | null = null;

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  setProject(projectId: string | null): void {
    this.projectId = projectId;
    if (this.ws && this.ws.readyState === WebSocket.OPEN && projectId) {
      this.ws.send(JSON.stringify({ type: "subscribe", project_id: projectId }));
    }
  }

  sendRemoteInput(data: Record<string, any>): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "remote.input", data }));
    }
  }

  async connect(): Promise<void> {
    this.stopped = false;
    try {
      const { ticket } = await apiRequest<{ ticket: string }>("/api/v1/auth/ws-ticket", {
        method: "POST",
      });
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const qs = new URLSearchParams({ ticket });
      if (this.projectId) qs.set("project_id", this.projectId);
      const url = `${proto}//${window.location.host}/ws/ui?${qs.toString()}`;
      const ws = new WebSocket(url);
      this.ws = ws;

      ws.onopen = () => {
        if (this.pingTimer) window.clearInterval(this.pingTimer);
        this.pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping" }));
        }, 25000);
      };

      ws.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(ev.data);
          if (parsed.type === "pong") return;
          this.listeners.forEach((fn) => fn(parsed));
        } catch {
          // ignore malformed frame
        }
      };

      ws.onclose = () => {
        if (this.pingTimer) {
          window.clearInterval(this.pingTimer);
          this.pingTimer = null;
        }
        if (!this.stopped) {
          this.reconnectTimer = window.setTimeout(() => void this.connect(), 3000);
        }
      };
    } catch {
      if (!this.stopped) {
        this.reconnectTimer = window.setTimeout(() => void this.connect(), 4000);
      }
    }
  }

  disconnect(): void {
    this.stopped = true;
    if (this.pingTimer) window.clearInterval(this.pingTimer);
    if (this.reconnectTimer) window.clearTimeout(this.reconnectTimer);
    this.ws?.close();
    this.ws = null;
  }
}

export const uiWs = new UIWebSocketClient();
