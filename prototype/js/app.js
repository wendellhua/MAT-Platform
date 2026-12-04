(function () {
  const S = window.MAT_STORE;
  const { esc, badge, ofProj, taskById, deviceById, caseById, runsOf, taskStats, nowStr } = S;

  const NAV = [
    { group: "工作台", items: [
      { id: "overview", label: "总览工作台", icon: "overview" }
    ]},
    { group: "执行与智能", items: [
      { id: "tasks", label: "任务与执行", icon: "tasks", badgeFn: () => { const n = ofProj(S.state.db.tasks).filter((t) => t.status === "RUNNING").length; return n ? { text: n + " 运行", cls: "run" } : null; } },
      { id: "explore", label: "智能探索与草稿", icon: "explore", badgeFn: () => { const e = ofProj(S.state.db.explorations).find((x) => x.takeover); if (e) return { text: "待接管", cls: "danger" }; const n = ofProj(S.state.db.drafts).filter((d) => d.status === "DRAFT").length; return n ? { text: n, cls: "" } : null; } }
    ]},
    { group: "测试资产", items: [
      { id: "devices", label: "设备与远控", icon: "devices", badgeFn: () => { const err = S.state.db.devices.filter((d) => d.status === "ERROR").length; return err ? { text: err + " 异常", cls: "warn" } : null; } },
      { id: "apps", label: "应用与安装包", icon: "apps" },
      { id: "cases", label: "用例与资产库", icon: "cases" }
    ]},
    { group: "质量与洞察", items: [
      { id: "bugs", label: "Bug 缺陷池", icon: "bugs", badgeFn: () => { const p0 = ofProj(S.state.db.bugs).filter((b) => b.severity === "P0" && b.status === "PENDING").length; return p0 ? { text: p0 + " P0", cls: "danger" } : null; } },
      { id: "reports", label: "报告与推送", icon: "reports" }
    ]},
    { group: "AI 与系统", items: [
      { id: "models", label: "AI 模型与成本", icon: "models" },
      { id: "settings", label: "平台设置与 CI", icon: "settings" }
    ]}
  ];

  const ROUTE_TITLES = {
    overview: "总览工作台", tasks: "任务与执行", task: "任务排查详情",
    explore: "智能探索与草稿", devices: "设备与远控", apps: "应用与安装包",
    cases: "用例与资产库", case: "用例 IDE 编辑器", bugs: "Bug 缺陷池",
    reports: "报告与推送", report: "任务质量报告", models: "AI 模型与成本", settings: "平台设置与 CI"
  };

  function toast(msg, tone = "") {
    const root = document.getElementById("toast-root");
    const el = document.createElement("div");
    el.className = "toast-item " + tone;
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  function downloadFile(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(() => true).catch(() => fallbackCopy(text));
    }
    return Promise.resolve(fallbackCopy(text));
  }

  function fallbackCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
    ta.remove();
    return ok;
  }

  function parseHash() {
    const raw = (location.hash || "#overview").replace(/^#/, "");
    const [route, id = ""] = raw.split("/");
    S.state.route = route || "overview";
    S.state.routeId = id;
  }

  function go(hash) {
    S.state.ui.modal = "";
    S.state.ui.simOpen = false;
    if (location.hash !== "#" + hash) location.hash = hash;
    parseHash();
    render();
  }

  function renderSimPopover() {
    if (!S.state.ui.simOpen) return "";
    return `
      <div class="sim-popover" data-act="noop">
        <h4>交互演示控制台</h4>
        <div class="desc">用于模拟后台 Worker / WebSocket 实时事件，不混入正式业务操作区。</div>
        <div class="sim-list">
          <button class="sim-btn" data-act="sim-advance-task"><b>推进执行中任务下一步</b><span>为正在运行的回归任务实时推送新步骤（≤2s）</span></button>
          <button class="sim-btn" data-act="sim-takeover"><b>模拟探索遇到登录验证码</b><span>暂停探索、自动恢复系统键盘并触发接管横幅</span></button>
          <button class="sim-btn" data-act="sim-model-failover"><b>模拟主视觉模型 5xx 故障</b><span>自动无缝切换到本地备用模型并写入调用日志</span></button>
          <button class="sim-btn" data-act="sim-second-browser"><b>模拟另一浏览器抢占远控</b><span>验证 AC-F03-01 设备租约锁冲突提示</span></button>
          <button class="sim-btn" data-act="sim-p0-alert"><b>推送实时 P0 崩溃告警</b><span>模拟 /ws/ui 实时推送顶部 P0 提醒</span></button>
        </div>
      </div>`;
  }

  function renderExtraModal() {
    if (S.state.ui.wizard) return window.MAT_VIEWS_CORE.renderWizardModal();
    const m = S.state.ui.modal;
    if (!m) return "";
    if (m === "wireless") {
      return `<div class="backdrop" data-act="close-modal">
        <form class="modal" data-act="submit-wireless">
          <div class="modal-head"><h3>添加无线 Android 设备</h3><button type="button" class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body">
            <div class="callout info" style="margin-bottom:14px">Android 11+ 无线调试需先在命令行执行 <code>adb pair &lt;ip:pair_port&gt;</code> 完成配对，再在此处输入连接地址。连接后将自动执行设备自检（u2/截图/控件树/点击注入）。</div>
            <label class="field"><span>设备 IP:端口</span><input class="input mono" name="addr" placeholder="192.168.10.88:5555" required /></label>
            <label class="field"><span>备注型号（可选）</span><input class="input" name="model" placeholder="例如：OnePlus 12 (无线)" /></label>
          </div>
          <div class="modal-foot"><button type="button" class="btn ghost" data-act="close-modal">取消</button><button class="btn primary" type="submit">连接并自检</button></div>
        </form>
      </div>`;
    }
    if (m === "new-account") {
      return `<div class="backdrop" data-act="close-modal">
        <form class="modal" data-act="submit-new-account">
          <div class="modal-head"><h3>新增保险箱测试账号</h3><button type="button" class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body">
            <div class="field-row">
              <label class="field"><span>账号别名（DSL 引用名）</span><input class="input mono" name="alias" placeholder="vip_buyer" required /></label>
              <label class="field"><span>登录用户名</span><input class="input" name="username" placeholder="13800138000" required /></label>
            </div>
            <label class="field"><span>登录密码（AES-256-GCM 加密存储，保存后不可查看明文）</span><input class="input" type="password" name="password" required /></label>
            <div class="field-row">
              <label class="field"><span>扩展字段 extra</span><input class="input" name="extra" placeholder="role=vip, code=123456" /></label>
              <label class="field"><span>标签（逗号分隔）</span><input class="input" name="tags" placeholder="冒烟, 下单" /></label>
            </div>
          </div>
          <div class="modal-foot"><button type="button" class="btn ghost" data-act="close-modal">取消</button><button class="btn primary" type="submit">加密入库</button></div>
        </form>
      </div>`;
    }
    if (m === "new-model") {
      return `<div class="backdrop" data-act="close-modal">
        <form class="modal" data-act="submit-new-model">
          <div class="modal-head"><h3>接入模型供应商</h3><button type="button" class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body">
            <div class="field-row">
              <label class="field"><span>配置名称</span><input class="input" name="name" placeholder="本地 Qwen-VL-Max" required /></label>
              <label class="field"><span>模型名</span><input class="input mono" name="model" placeholder="qwen2.5-vl-72b" required /></label>
            </div>
            <label class="field"><span>Base URL（本机/内网地址自动标为本地模型）</span><input class="input mono" name="base" placeholder="http://127.0.0.1:8001/v1" required /></label>
            <div class="field-row">
              <label class="field"><span>API Key（加密存储）</span><input class="input" type="password" name="key" value="sk-demo-key" /></label>
              <label class="field"><span>坐标换算模式 coord_mode</span>
                <select class="select" name="coordMode"><option value="normalized_1000">normalized_1000 (0-1000)</option><option value="mark_id_only">mark_id_only (仅 SoM)</option><option value="pixel_resized">pixel_resized</option><option value="normalized_1">normalized_1 (0-1)</option></select>
              </label>
            </div>
          </div>
          <div class="modal-foot"><button type="button" class="btn ghost" data-act="close-modal">取消</button><button class="btn primary" type="submit">保存供应商</button></div>
        </form>
      </div>`;
    }
    if (m === "picker") {
      const nodes = window.MAT_PHONE.SOM_BY_SCENE.home;
      return `<div class="backdrop" data-act="close-modal">
        <div class="modal lg" data-act="noop">
          <div class="modal-head"><h3>实时设备控件树取点 & 截图切片器 (FR-F05-03)</h3><button class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body grid-2" style="align-items:center">
            <div style="display:flex;justify-content:center">${window.MAT_PHONE.render("home", { size: "sm", showSom: true })}</div>
            <div class="col" style="gap:8px">
              <div class="sm-text muted">点击下方真实控件，直接为当前用例新增一步带 Tier 1 定位器与 <code>page_hint</code> 的步骤：</div>
              ${nodes.map((n) => `
                <div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px">
                  <div><b class="sm-text">#${n.n} ${esc(n.text)}</b><div class="xs-text mono faint">${esc(n.type)} · id/${esc(n.id)}</div></div>
                  <div class="row" style="gap:4px">
                    <button class="btn sm primary" data-act="pick-widget-to-case" data-id="com.matplatform.demo:id/${esc(n.id)}" data-text="${esc(n.text)}" data-by="id">按 ID 插入</button>
                    <button class="btn sm" data-act="pick-widget-to-case" data-id="assets/crop_${n.id}.webp" data-text="${esc(n.text)}" data-by="image">框选切片</button>
                  </div>
                </div>
              `).join("")}
            </div>
          </div>
        </div>
      </div>`;
    }
    if (m === "diff") {
      const c = caseById(S.state.routeId);
      if (!c) return "";
      const targetVer = c.versions.find((v) => v.version === S.state.ui.diffVersion) || c.versions[Math.min(1, c.versions.length - 1)] || c.versions[0];
      return `<div class="backdrop" data-act="close-modal">
        <div class="modal lg" data-act="noop">
          <div class="modal-head"><h3>用例版本历史与 Diff 对比 · ${esc(c.key)}</h3><button class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body grid-2">
            <div class="col" style="gap:8px">
              ${c.versions.map((v) => `
                <div class="between" style="padding:10px 12px;border:1px solid ${targetVer.version === v.version ? "var(--brand)" : "var(--border)"};border-radius:9px;cursor:pointer" data-act="select-diff-ver" data-ver="${v.version}">
                  <div><b>v${v.version}</b> <span class="xs-text faint">${esc(v.at)}</span><div class="xs-text muted">${esc(v.note)}</div></div>
                  ${v.version !== c.version ? `<button class="btn sm warn" data-act="rollback-case" data-ver="${v.version}">回滚到此版</button>` : '<span class="badge brand nodot">当前</span>'}
                </div>
              `).join("")}
            </div>
            <div class="col" style="gap:8px">
              <div class="sm-text" style="font-weight:700">对比：v${targetVer.version} → 当前 v${c.version}</div>
              ${(c.steps || []).map((curStep, i) => {
                const oldStep = (targetVer.steps || [])[i];
                const changed = !oldStep || oldStep.desc !== curStep.desc || JSON.stringify(oldStep.locators) !== JSON.stringify(curStep.locators);
                return `<div style="padding:8px;border:1px solid var(--border);border-radius:8px;font-size:12px">
                  <b>${curStep.id} (${curStep.action})</b>
                  ${changed && oldStep ? `<div class="diff-del mt-8">- ${esc(oldStep.desc)} · ${esc(oldStep.locators?.[0]?.value || "")}</div>` : ""}
                  <div class="${changed ? "diff-add" : "muted"} mt-8">${changed ? "+ " : ""}${esc(curStep.desc)} · ${esc(curStep.locators?.[0]?.value || "")}</div>
                </div>`;
              }).join("")}
            </div>
          </div>
        </div>
      </div>`;
    }
    if (m === "lock-conflict") {
      return `<div class="backdrop" data-act="close-modal">
        <div class="modal" data-act="noop">
          <div class="modal-head"><h3>设备租约冲突 (409 DEVICE_LOCKED)</h3><button class="btn sm ghost" data-act="close-modal">✕</button></div>
          <div class="modal-body">
            <div class="callout danger"><div><b>设备被占用</b> · 目标设备已由另一个远控会话或执行任务持有租约锁，禁止并发抢占控制。</div></div>
            <div class="terminal mt-12">{"code": "DEVICE_LOCKED", "message": "设备被占用", "detail": {"locked_by": "remote:admin-session-1", "lease_expires_in_s": 24}}</div>
          </div>
          <div class="modal-foot"><button class="btn primary" data-act="close-modal">知道了</button></div>
        </div>
      </div>`;
    }
    return "";
  }

  function renderShell(mainHtml) {
    const onlineWorkers = S.state.db.workers.filter((w) => w.online).length;
    const activeProj = S.state.db.projects.find((p) => p.id === S.state.projectId);
    const activeNavId = S.state.route === "task" ? "tasks" : S.state.route === "case" ? "cases" : S.state.route === "report" ? "reports" : S.state.route;

    return `
    <div class="app-shell">
      <aside class="sidebar">
        <div class="sidebar-head">
          <div class="brand-mark" style="width:32px;height:32px;font-size:12px">MAT</div>
          <div>
            <div class="title">MAT-Platform</div>
            <div class="ver">Android · v4.3 SDD</div>
          </div>
        </div>
        <nav class="nav-body">
          ${NAV.map((sec) => `
            <div class="nav-sec">${sec.group}</div>
            ${sec.items.map((item) => {
              const b = item.badgeFn ? item.badgeFn() : null;
              return `<button class="nav-item ${activeNavId === item.id ? "active" : ""}" data-act="go" data-hash="${item.id}">
                ${ic(item.icon)} <span>${item.label}</span>
                ${b ? `<span class="nav-badge ${b.cls}">${b.text}</span>` : ""}
              </button>`;
            }).join("")}
          `).join("")}
        </nav>
        <div class="sidebar-foot">
          <div class="worker-pill">
            <span class="status-dot ${onlineWorkers ? "" : "off"}"></span>
            <div style="flex:1;min-width:0">
              <div style="font-weight:600;color:#f8fafc">Workers ${onlineWorkers}/${S.state.db.workers.length} 在线</div>
              <div style="font-size:11px;color:#94a3b8">SQLite WAL · 本地优先</div>
            </div>
          </div>
        </div>
      </aside>

      <div class="main-col">
        <header class="topbar">
          <div class="project-switcher">
            <span class="xs-text faint">项目</span>
            <select data-act="switch-project" aria-label="切换项目">
              ${S.state.db.projects.map((p) => `<option value="${p.id}" ${p.id === S.state.projectId ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
            </select>
            <button class="btn sm ghost icon-only" data-act="go" data-hash="settings" title="当前项目设置">${ic("settings")}</button>
          </div>
          <div class="crumb"><span>/</span><b>${esc(ROUTE_TITLES[S.state.route] || "工作台")}</b></div>
          <div class="spacer"></div>
          <div class="topbar-alerts">
            <div class="sim-anchor">
              <button class="btn sm ${S.state.ui.simOpen ? "primary" : ""}" data-act="toggle-sim">${ic("sliders")} 演示控制台</button>
              ${renderSimPopover()}
            </div>
            <span class="chip">admin</span>
            <button class="btn sm ghost" data-act="logout" title="退出登录">${ic("logout")} 退出</button>
          </div>
        </header>
        <main class="page-wrap">${mainHtml}</main>
      </div>
    </div>
    ${renderExtraModal()}`;
  }

  function render() {
    const focus = document.activeElement;
    const focusId = focus && focus.id;
    const selStart = focus && typeof focus.selectionStart === "number" ? focus.selectionStart : null;
    const root = document.getElementById("app");

    if (!S.state.authed) {
      root.innerHTML = window.MAT_VIEWS_CORE.renderLogin();
      return;
    }

    let viewHtml = "";
    switch (S.state.route) {
      case "overview": viewHtml = window.MAT_VIEWS_CORE.renderOverview(); break;
      case "tasks": viewHtml = window.MAT_VIEWS_CORE.renderTasksPage(); break;
      case "task": viewHtml = window.MAT_VIEWS_CORE.renderTaskDetail(); break;
      case "explore": viewHtml = window.MAT_VIEWS_AI.renderExplorePage(); break;
      case "devices": viewHtml = window.MAT_VIEWS_ASSETS.renderDevices(); break;
      case "apps": viewHtml = window.MAT_VIEWS_ASSETS.renderApps(); break;
      case "cases": viewHtml = window.MAT_VIEWS_ASSETS.renderAssetsPage(); break;
      case "case": viewHtml = window.MAT_VIEWS_ASSETS.renderCaseEditor(); break;
      case "bugs": viewHtml = window.MAT_VIEWS_AI.renderBugsPage(); break;
      case "reports":
      case "report": viewHtml = window.MAT_VIEWS_AI.renderReportsPage(); break;
      case "models": viewHtml = window.MAT_VIEWS_AI.renderModelsPage(); break;
      case "settings": viewHtml = window.MAT_VIEWS_AI.renderSettingsPage(); break;
      default: viewHtml = window.MAT_VIEWS_CORE.renderOverview();
    }

    root.innerHTML = renderShell(viewHtml);
    if (focusId) {
      const el = document.getElementById(focusId);
      if (el) {
        el.focus();
        if (selStart != null) { try { el.setSelectionRange(selStart, selStart); } catch (_) {} }
      }
    }
  }

  function setBindPath(path, val) {
    const segs = path.split(".");
    let cur = S.state;
    for (let i = 0; i < segs.length - 1; i++) {
      if (!cur[segs[i]]) cur[segs[i]] = {};
      cur = cur[segs[i]];
    }
    cur[segs[segs.length - 1]] = val;
  }

  function openWizard(defaultType) {
    const suite = ofProj(S.state.db.suites)[0];
    const idleDev = S.state.db.devices.find((d) => d.status === "IDLE"); // Q1 全局共享设备池
    const app = ofProj(S.state.db.apps)[0];
    const appLabel = app && app.versions[0] ? `${app.name} ${app.versions[0].version} (code ${app.versions[0].code})` : "MAT Demo 1.4.0";
    S.state.ui.wizard = {
      step: 1, type: defaultType || "REGRESSION", sourceType: "REPO", appLabel,
      strategy: "CLEAN_INSTALL", grantPerms: true,
      name: defaultType === "EXPLORE" ? "连续探索 · Demo 商城" : "手动回归任务 #" + (129 + S.state.db.tasks.length),
      suiteId: suite?.id || "", caseIds: [],
      testIntent: "",
      maxSteps: 80, minutes: 20, tokenCap: 200000, loginCase: "c-login",
      deviceIds: idleDev ? [idleDev.id] : [],
      credId: "",
      autoRerun: true, patrol: S.getSettings().patrol, notify: true
    };
    render();
  }

  function finishWizard() {
    const w = S.state.ui.wizard;
    if (!w.deviceIds.length) { toast("请至少选择一台在线设备", "warn"); return; }
    const id = "t-" + Date.now().toString(36);
    const hasBusy = w.deviceIds.some((did) => deviceById(did)?.status === "BUSY");
    const suite = S.state.db.suites.find((s) => s.id === w.suiteId);
    const cred = (S.state.db.envCredentials || []).find((ec) => ec.id === w.credId);
    const intentText = (w.testIntent || "").trim();
    const task = {
      id, projectId: S.state.projectId, name: w.name || (w.type === "EXPLORE" ? (intentText || "自由探索任务") : "新建回归"),
      type: w.type, status: "PENDING", appLabel: w.appLabel, strategy: w.strategy,
      credName: cred ? cred.name : "",
      suiteName: w.type === "REGRESSION" ? (w.caseIds.length ? `自选 ${w.caseIds.length} 条用例` : (suite?.name || "冒烟套件")) : (intentText || "自由探索（按产品 UI 布局）"),
      devices: w.deviceIds.slice(), trigger: "MANUAL", createdAt: "刚刚", duration: "—",
      aiCalls: 0, tokens: 0, cost: 0, progress: 0,
      queueNote: hasBusy ? "所选设备正被占用，已进入 FIFO 队列等待（10 分钟超时记 BLOCKED）" : "",
      diagClusters: []
    };
    S.state.db.tasks.unshift(task);

    if (w.type === "REGRESSION") {
      const targetCases = w.caseIds.length ? w.caseIds : (suite?.caseIds || []);
      let runCount = 0;
      targetCases.forEach((cid) => {
        const c = caseById(cid);
        const ds = S.state.db.datasets.find((d) => d.id === c?.datasetId);
        const rows = ds?.rows?.length ? ds.rows : [null];
        w.deviceIds.forEach((did) => {
          rows.forEach((row, rIdx) => {
            runCount++;
            S.state.db.caseRuns.push({
              id: "r-" + Math.random().toString(36).slice(2, 8),
              taskId: id, deviceId: did, caseId: cid, caseVersion: c?.version || 1,
              dataRow: row, rowIndex: rIdx,
              status: "QUEUED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
              duration: "—", reviewStatus: "",
              conclusion: row ? `数据集第 ${rIdx + 1} 行 (${Object.values(row).join("/")})，等待执行` : "固化当前用例版本，等待执行。",
              steps: []
            });
          });
        });
      });
      toast(`已创建回归任务（展开 ${runCount} 个用例运行${cred ? "，已绑定白名单凭证" : ""}）`, "pass");
      S.state.ui.wizard = null;
      go("task/" + id);
    } else {
      const expId = "e-" + Date.now().toString(36);
      task.exploreId = expId;
      task.exploreMetrics = { pages: 1, steps: 1, tokens: 1200, bugs: 0 };
      S.state.db.explorations.unshift({
        id: expId, projectId: S.state.projectId, taskId: id, name: task.name,
        mode: intentText ? "测试意图导向探索" : "连续自由探索", testIntent: intentText, status: "运行中",
        deviceId: w.deviceIds[0], steps: 1, maxSteps: Number(w.maxSteps) || 80, minutes: Number(w.minutes) || 20,
        tokenCap: Number(w.tokenCap) || 200000, llmCalls: 1, tokens: 1200, takeover: false, takeoverReason: "",
        reasoning: intentText
          ? `按测试意图「${intentText}」规划探索路径，已进入起始页完成首次 Explorer 规划。`
          : "未填测试意图，默认按产品 UI 布局自由遍历，已进入起始页完成首次 Explorer 规划。",
        nodes: JSON.parse(JSON.stringify(window.MAT_SEED.explorations[0].nodes)),
        edges: JSON.parse(JSON.stringify(window.MAT_SEED.explorations[0].edges))
      });
      S.state.ui.selectedExpId = expId;
      S.state.ui.exploreTab = "graph";
      S.state.ui.wizard = null;
      toast("已创建连续探索任务并直达状态图视图", "pass");
      go("explore");
    }
  }

  const actions = {
    noop() {},
    go(el) { go(el.dataset.hash); },
    "close-modal"() { S.state.ui.modal = ""; S.state.ui.wizard = null; render(); },
    "toggle-sim"() { S.state.ui.simOpen = !S.state.ui.simOpen; render(); },
    login(form) {
      if (form.user.value.trim() !== "admin" || form.pass.value !== "demo123") {
        S.state.ui.loginError = "账号或密码错误（演示账号：admin / demo123）";
        render(); return;
      }
      S.state.authed = true;
      S.state.ui.loginError = "";
      sessionStorage.setItem("mat-proto-v2-auth", "1");
      go("overview");
    },
    logout() {
      S.state.authed = false;
      sessionStorage.removeItem("mat-proto-v2-auth");
      render();
    },
    "switch-project"(el) {
      S.state.projectId = el.value;
      S.state.ui.remoteDeviceId = "";
      S.state.ui.selectedExpId = "";
      S.state.ui.reportTaskId = "";
      go("overview");
    },
    "switch-project-btn"(el) {
      S.state.projectId = el.dataset.id;
      toast("已切换至项目：" + (S.state.db.projects.find((p) => p.id === el.dataset.id)?.name || ""), "pass");
      go("overview");
    },
    // Wizard
    "open-wizard"() { openWizard("REGRESSION"); },
    "open-explore-wizard"() { openWizard("EXPLORE"); },
    "wizard-type"(el) { S.state.ui.wizard.type = el.dataset.value; render(); },
    "wizard-nav"(el) {
      const dir = Number(el.dataset.dir);
      if (S.state.ui.wizard.step === 5 && dir > 0) { finishWizard(); return; }
      S.state.ui.wizard.step = Math.max(1, Math.min(5, S.state.ui.wizard.step + dir));
      render();
    },
    "wizard-toggle-case"(el) {
      const list = S.state.ui.wizard.caseIds;
      const idx = list.indexOf(el.dataset.id);
      if (el.checked && idx < 0) list.push(el.dataset.id);
      if (!el.checked && idx >= 0) list.splice(idx, 1);
    },
    "wizard-toggle-dev"(el) {
      const list = S.state.ui.wizard.deviceIds;
      const idx = list.indexOf(el.dataset.id);
      if (el.checked && idx < 0) list.push(el.dataset.id);
      if (!el.checked && idx >= 0) list.splice(idx, 1);
    },
    // Tasks & Inspector
    "tasks-tab"(el) { S.state.ui.tasksTab = el.dataset.value; render(); },
    "task-status-filter"(el) { S.state.ui.taskStatus = el.dataset.value; render(); },
    "run-filter"(el) { S.state.ui.runFilter = el.dataset.value; render(); },
    "run-device-filter"(el) { S.state.ui.runDeviceFilter = el.value; render(); },
    "run-view-mode"(el) { S.state.ui.runViewMode = el.dataset.value; render(); },
    "pick-run"(el) { S.state.ui.selectedRunId = el.dataset.id; S.state.ui.selectedStepId = ""; S.state.ui.selectedSom = null; render(); },
    "jump-run"(el) {
      S.state.ui.selectedRunId = el.dataset.run || "";
      S.state.ui.runFilter = "ALL";
      go("task/" + el.dataset.task);
    },
    "pick-step"(el) { S.state.ui.selectedStepId = el.dataset.id; S.state.ui.selectedSom = null; render(); },
    "shot-mode"(el) { S.state.ui.shotMode = el.dataset.value; render(); },
    "insp-right-tab"(el) { S.state.ui.inspRightTab = el.dataset.value; render(); },
    "inspect-som"(el) {
      try { S.state.ui.selectedSom = JSON.parse(el.dataset.som); } catch (_) {}
      render();
    },
    "start-task"(el) {
      const t = taskById(el.dataset.id);
      const blocked = t.devices.some((id) => ["BUSY", "DEBUGGING"].includes(deviceById(id)?.status));
      if (blocked) { toast("目标设备正被占用，任务继续按 FIFO 排队等待", "warn"); return; }
      t.status = "RUNNING"; t.progress = 12; t.queueNote = "";
      t.devices.forEach((id) => { const d = deviceById(id); if (d) { d.status = "BUSY"; d.taskId = t.id; d.taskName = t.name; d.leaseExpires = "28s 后续期"; } });
      const first = runsOf(t.id).find((r) => r.status === "QUEUED");
      if (first) {
        first.status = "RUNNING"; first.duration = "进行中"; first.conclusion = "正在执行第 1 步（Tier 1 轮询）…";
        first.steps = [{ id: "s1", action: "TAP", desc: "启动被测应用并进入首页", tier: "Tier 1", locator: "id/search_bar", durationMs: 820, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "home", tap: { x: 46, y: 17 }, signals: [], warnings: [], start: "10:12:01.100", end: "10:12:01.920", logs: ["10:12:01.410 Executor: Tier 1 命中，0 Token"], tree: [{ cls: "EditText", id: "search_bar", text: "搜索商品", depth: 1 }] }];
      }
      toast("任务已启动并在设备加锁", "pass");
      render();
    },
    "cancel-task"(el) {
      const t = taskById(el.dataset.id);
      t.status = "CANCELLED";
      runsOf(t.id).forEach((r) => {
        if (r.status === "QUEUED") { r.status = "SKIPPED"; r.conclusion = "任务已取消，该用例未开始执行。"; }
        else if (r.status === "RUNNING") {
          const last = (r.steps || []).slice(-1)[0];
          r.status = "SKIPPED";
          r.conclusion = `任务在执行至「${last ? last.desc : "初始化"}」后被取消终止，标记为 SKIPPED（不算失败，不触发失败告警）。`;
        }
      });
      t.devices.forEach((id) => { const d = deviceById(id); if (d && d.taskId === t.id) { d.status = "IDLE"; d.taskId = ""; d.taskName = ""; d.leaseExpires = ""; } });
      toast("已中止当前用例并标记为 SKIPPED（不算失败），未执行用例同样置 SKIPPED", "warn");
      render();
    },
    "open-explore-task"(el) {
      if (el.dataset.id) S.state.ui.selectedExpId = el.dataset.id;
      S.state.ui.exploreTab = "graph";
      go("explore");
    },
    "toggle-matrix-cell"(el) {
      const k = el.dataset.key;
      S.state.ui.expandedMatrixCells = S.state.ui.expandedMatrixCells || {};
      S.state.ui.expandedMatrixCells[k] = !S.state.ui.expandedMatrixCells[k];
      render();
    },
    "rerun-task"(el) {
      const orig = taskById(el.dataset.id);
      const id = "t-" + Date.now().toString(36);
      S.state.db.tasks.unshift({ ...orig, id, name: orig.name + " · 重跑", status: "PENDING", progress: 0, createdAt: "刚刚", duration: "—", aiCalls: 0, tokens: 0, cost: 0, diagClusters: [] });
      runsOf(orig.id).forEach((r) => {
        const c = caseById(r.caseId);
        S.state.db.caseRuns.push({ ...r, id: "r-" + Math.random().toString(36).slice(2, 8), taskId: id, caseVersion: c?.version || r.caseVersion, status: "QUEUED", flaky: false, duration: "—", reviewStatus: "", conclusion: `已使用最新用例版本 v${c?.version || 1} 排队等待执行。`, steps: [] });
      });
      toast("已复制任务配置并绑定最新用例版本", "pass");
      go("task/" + id);
    },
    "rerun-case"(el) {
      const r = S.state.db.caseRuns.find((x) => x.id === el.dataset.id);
      if (!r || r.status !== "FAILED") { toast("仅允许对 FAILED 用例执行失败重跑", "warn"); return; }
      r.status = "PASSED"; r.flaky = true; r.conclusion = "失败重跑 1 次通过（已标 flaky=true，发版风险至少为中）。";
      r.categoryHistory.push({ source: "规则", value: "FLAKY_PASS", at: nowStr(), note: "失败重跑通过" });
      toast("重跑通过，已标记 flaky=true", "pass");
      render();
    },
    "heal-accept"(el) {
      const r = S.state.db.caseRuns.find((x) => x.id === el.dataset.id);
      const c = caseById(r.caseId);
      const healedStep = (r.steps || []).find((s) => s.healed && s.healInfo);
      if (c && healedStep) {
        const target = c.steps.find((s) => s.id === healedStep.id) || c.steps.find((s) => s.desc.includes("搜索"));
        if (target && target.locators && target.locators[0]) target.locators[0].value = healedStep.healInfo.newLocator;
        if (target) target.pageHint = { activity: ".MainActivity", simhash: "3c7d91e2" };
        c.version += 1; c.updated = nowStr();
        c.versions.unshift({ version: c.version, note: `自愈复核确认改版：定位器更新为 ${healedStep.healInfo.newLocator} 并刷新 page_hint`, at: nowStr(), steps: JSON.parse(JSON.stringify(c.steps)) });
      }
      r.status = "PASSED"; r.reviewStatus = "已确认正常改版";
      r.conclusion = `已确认正常改版（本次回放 v${r.caseVersion}）；用例已升至 v${c?.version}，下次回归将 0 Token 确定性命中。`;
      toast(`已确认改版，用例 ${c?.key} 自动生成新版本 v${c?.version}`, "pass");
      render();
    },
    "heal-reject"(el) {
      const r = S.state.db.caseRuns.find((x) => x.id === el.dataset.id);
      r.status = "FAILED"; r.reviewStatus = "已确认为缺陷"; r.category = "PRODUCT_BUG"; r.categorySource = "MANUAL";
      r.conclusion = "人工复核确认 Tier 5 自愈点错目标，已转为 FAILED 并自动创建 P1 Bug。";
      S.state.db.bugs.unshift({
        id: "b-" + Date.now().toString(36), projectId: S.state.projectId, taskId: r.taskId, runId: r.id,
        title: "自愈复核判定为产品缺陷（控件异常变更）", type: "AI_HEAL", severity: "P1", status: "CONFIRMED",
        count: 1, fingerprint: "AI_HEAL|MainActivity|search_go", firstSeen: "刚刚", lastSeen: "刚刚",
        stepDesc: "点击搜索按钮", device: deviceById(r.deviceId)?.model || "Android", app: taskById(r.taskId)?.appLabel || "",
        scene: "result", evidenceScenes: ["home", "result"], logs: ["人工复核将 HEALED_PASS 驳回并转缺陷"], occurrences: [{ at: "刚刚", task: taskById(r.taskId)?.name || "", device: deviceById(r.deviceId)?.model || "" }]
      });
      toast("已转为 FAILED 并自动创建 P1 缺陷", "danger");
      render();
    },
    "set-run-category"(el) {
      const r = S.state.db.caseRuns.find((x) => x.id === el.dataset.id);
      r.category = el.value; r.categorySource = "MANUAL";
      r.categoryHistory.push({ source: "人工", value: el.value || "未判定", at: nowStr(), note: "排查页手动修改" });
      toast("归因已更新并保留人工修改审计记录", "pass");
      render();
    },
    // Schedules
    "toggle-schedule"(el) {
      const s = S.state.db.schedules.find((x) => x.id === el.dataset.id);
      s.enabled = !s.enabled; s.nextRun = s.enabled ? "5 分钟内" : "已暂停";
      toast(s.enabled ? "定时计划已启用" : "定时计划已暂停");
      render();
    },
    "create-schedule"(form) {
      S.state.db.schedules.unshift({
        id: "sch-" + Date.now().toString(36), projectId: S.state.projectId,
        name: form.name.value.trim(), cron: form.cron.value.trim(), tz: form.tz.value,
        template: form.suite.value + " · 空闲设备", nextRun: "即将触发", enabled: true, history: ["刚创建"]
      });
      toast("已保存定时任务", "pass");
      render();
    },
    // Devices & Remote
    "dev-platform"(el) { S.state.ui.devicePlatform = el.dataset.value; render(); },
    "dev-status"(el) { S.state.ui.deviceStatus = el.dataset.value; render(); },
    "dev-tag"(el) { S.state.ui.deviceTag = el.value; render(); },
    "toggle-worker"(el) {
      const w = S.state.db.workers.find((x) => x.id === el.dataset.id);
      w.online = !w.online; w.heartbeat = w.online ? "1 秒前" : "超时失联";
      S.state.db.devices.filter((d) => d.workerId === w.id).forEach((d) => {
        if (!w.online) { d.status = "OFFLINE"; d.reason = "Worker 进程失联，30s 租约已自动释放"; d.taskId = ""; d.taskName = ""; d.leaseExpires = ""; }
        else { d.status = d.homeStatus === "BUSY" ? "IDLE" : d.homeStatus; d.reason = d.status === "ERROR" ? "点击注入被拦截：请开启「USB 调试（安全设置）」" : ""; }
      });
      toast(w.online ? `Worker ${w.name} 已恢复在线` : `Worker ${w.name} 已停止，名下设备锁已全部释放`, w.online ? "pass" : "warn");
      render();
    },
    "open-remote"(el) {
      const d = deviceById(el.dataset.id);
      if (!d || d.status === "OFFLINE" || d.status === "ERROR") { toast(d?.reason || "设备不可用", "danger"); return; }
      if (S.state.ui.remoteDeviceId && S.state.ui.remoteDeviceId !== d.id) {
        const prev = deviceById(S.state.ui.remoteDeviceId);
        if (prev && prev.status === "DEBUGGING") prev.status = "IDLE";
      }
      S.state.ui.remoteDeviceId = d.id;
      S.state.ui.remoteReadonly = d.status === "BUSY";
      S.state.ui.remoteClicks = []; S.state.ui.remoteSwipe = null; S.state.ui.remoteTab = "control";
      if (!S.state.ui.remoteReadonly) d.status = "DEBUGGING";
      go("devices");
    },
    "close-remote"() {
      const d = deviceById(S.state.ui.remoteDeviceId);
      if (d && d.status === "DEBUGGING") d.status = "IDLE";
      S.state.ui.remoteDeviceId = "";
      render();
    },
    "remote-tab"(el) { S.state.ui.remoteTab = el.dataset.value; render(); },
    "remote-key"(el) { toast("已注入系统按键：" + el.dataset.key); },
    "remote-clear-marks"() { S.state.ui.remoteClicks = []; S.state.ui.remoteSwipe = null; render(); },
    "remote-send-text"() {
      if (!S.state.ui.remoteInputText.trim()) { toast("请先输入文本内容", "warn"); return; }
      toast("已通过输入法发送文本：" + S.state.ui.remoteInputText, "pass");
      S.state.ui.remoteInputText = "";
      render();
    },
    "dev-tool"(el) {
      const d = deviceById(el.dataset.id);
      const t = el.dataset.tool;
      if (t.includes("自检") && d.status === "ERROR") {
        d.status = "IDLE"; d.reason = "";
        d.logcat.unshift("12-01 10:15:02.110 SelfCheck: u2/截图/控件树/HOME点击注入 全部通过 -> IDLE");
        toast(`${d.model} 重新自检通过，状态恢复为 IDLE`, "pass");
      } else if (t.includes("输入法")) {
        d.currentIme = "系统默认键盘";
        d.logcat.unshift("12-01 10:15:10.005 IME: 已执行 restore_ime() 恢复系统键盘");
        toast(`${d.model} 已恢复默认系统输入法`, "pass");
      } else {
        d.logcat.unshift(`12-01 10:15:18.220 Maintenance: 执行「${t}」成功`);
        toast(`${d.model} · ${t} 执行成功`, "pass");
      }
      render();
    },
    "dev-unplug"(el) {
      const d = deviceById(el.dataset.id);
      const taskId = d.taskId;
      d.status = "OFFLINE"; d.reason = "USB 拔出（adb 断开）"; d.taskId = ""; d.taskName = ""; d.leaseExpires = "";
      if (taskId) {
        const t = taskById(taskId);
        runsOf(taskId).forEach((r) => {
          if (r.deviceId === d.id && (r.status === "RUNNING" || r.status === "QUEUED")) {
            r.status = "BLOCKED"; r.category = "ENV_ISSUE"; r.conclusion = "执行中设备拔出，未执行用例自动记 BLOCKED / ENV_ISSUE。";
          }
        });
        if (t && runsOf(taskId).every((r) => !["RUNNING", "QUEUED"].includes(r.status))) t.status = "FINISHED";
      }
      toast(`${d.model} 已断开，相关未执行用例已记为 BLOCKED (ENV_ISSUE)`, "warn");
      render();
    },
    "dev-replug"(el) {
      const d = deviceById(el.dataset.id);
      d.status = "IDLE"; d.reason = "";
      toast(`${d.model} 已重新接入并自检通过`, "pass");
      render();
    },
    "open-wireless"() { S.state.ui.modal = "wireless"; render(); },
    "submit-wireless"(form) {
      const addr = form.addr.value.trim();
      if (!/^\d{1,3}(\.\d{1,3}){3}:\d+$/.test(addr)) { toast("地址格式需为 IP:端口（如 192.168.1.20:5555）", "danger"); return; }
      S.state.db.devices.push({
        id: "d-" + Date.now().toString(36), projectId: S.state.projectId,
        model: form.model.value.trim() || "Android 无线设备", serial: addr,
        os: "Android 14", api: 34, resolution: "1080×2400", abi: "arm64-v8a", battery: 84,
        status: "IDLE", homeStatus: "IDLE", reason: "", workerId: "w1", workerName: "win-lab-01",
        taskId: "", taskName: "", leaseOwner: "", leaseExpires: "", kind: "无线真机", tags: ["无线", "arm64"], currentIme: "系统键盘",
        logcat: [`12-01 10:16:00.010 Wireless: adb connect ${addr} 成功，设备自检通过`]
      });
      S.state.ui.modal = "";
      toast(`无线设备 ${addr} 连接并自检通过`, "pass");
      render();
    },
    // Apps
    "trigger-apk-input"() { document.getElementById("apkUploadInput")?.click(); },
    "app-src-tab"(el) { S.state.ui.appSourceTab = el.dataset.value; render(); },
    "clear-upload"() { S.state.ui.uploadResult = null; render(); },
    "show-ver-refs"(el) { toast("正在被以下任务引用：" + el.dataset.refs); },
    "delete-apk-ver"(el) {
      const app = S.state.db.apps.find((a) => a.id === el.dataset.app);
      if (app) app.versions = app.versions.filter((v) => v.id !== el.dataset.ver);
      toast("已删除未被引用的 APK 版本", "pass");
      render();
    },
    "pull-apk-url"(form) {
      S.state.ui.uploadResult = {
        ok: true, parseMs: 46, sha: "e21c90a4f1b2089", abis: ["arm64-v8a", "x86_64"], minSdk: 24, targetSdk: 34,
        message: `已从 ${form.url.value.trim()} 下载并按 SHA256 缓存，aapt2 子进程仅读取 Manifest（46ms，内存 24MB）。`
      };
      toast("远程 APK 拉取解析成功", "pass");
      render();
    },
    // Cases & Assets
    "assets-tab"(el) { S.state.ui.assetsTab = el.dataset.value; render(); },
    "export-all-cases"() {
      const yaml = ofProj(S.state.db.cases).map(S.caseToYaml).join("\n---\n");
      downloadFile(`mat-cases-${S.state.projectId}.yaml`, yaml, "text/yaml");
      toast("已导出当前项目全部 MobileDSL 用例", "pass");
    },
    "create-case"() {
      const id = "c-" + Date.now().toString(36);
      const nc = {
        id, projectId: S.state.projectId, key: "TC_NEW_" + String(S.state.db.cases.length + 1).padStart(3, "0"),
        title: "新建移动端用例", priority: "P2", status: "DRAFT", version: 1, tags: ["new"], datasetId: "",
        variables: {}, updated: nowStr(), setup: [], teardown: [],
        steps: [
          { id: "s1", action: "TAP", desc: "点击首页搜索框", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_bar" }] },
          { id: "s2", action: "ASSERT_EXISTS", desc: "断言搜索输入框可见", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_input" }] }
        ],
        versions: []
      };
      nc.versions.push({ version: 1, note: "新建草稿", at: nowStr(), steps: JSON.parse(JSON.stringify(nc.steps)) });
      S.state.db.cases.unshift(nc);
      S.state.ui.yamlCaseId = "";
      go("case/" + id);
    },
    "add-case-step"() {
      const c = caseById(S.state.routeId);
      c.steps.push({ id: "s" + (c.steps.length + 1), action: "TAP", desc: "新步骤说明", timeoutMs: 8000, onFail: "stop", locators: [{ by: "id", value: "com.matplatform.demo:id/target" }] });
      S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.yamlDirty = false; S.state.ui.yamlError = "";
      render();
    },
    "move-case-step"(el) {
      const c = caseById(S.state.routeId);
      const i = Number(el.dataset.idx), j = i + Number(el.dataset.dir);
      if (j < 0 || j >= c.steps.length) return;
      const [item] = c.steps.splice(i, 1); c.steps.splice(j, 0, item);
      S.state.ui.yamlText = S.caseToYaml(c); render();
    },
    "del-case-step"(el) {
      const c = caseById(S.state.routeId);
      c.steps.splice(Number(el.dataset.idx), 1);
      S.state.ui.yamlText = S.caseToYaml(c); render();
    },
    "add-locator"(el) {
      const c = caseById(S.state.routeId);
      const st = c.steps[Number(el.dataset.idx)];
      st.locators = st.locators || [];
      st.locators.push({ by: "ocr_text", value: "文本定位" });
      S.state.ui.yamlText = S.caseToYaml(c); render();
    },
    "del-locator"(el) {
      const c = caseById(S.state.routeId);
      c.steps[Number(el.dataset.idx)].locators.splice(Number(el.dataset.li), 1);
      S.state.ui.yamlText = S.caseToYaml(c); render();
    },
    "apply-yaml"() {
      const c = caseById(S.state.routeId);
      const res = S.validateYaml(S.state.ui.yamlText, c);
      S.state.ui.yamlError = res.error;
      if (res.error) { toast(res.error, "danger"); render(); return; }
      c.steps = res.steps; S.state.ui.yamlDirty = false; S.state.ui.yamlText = S.caseToYaml(c);
      toast("合法 YAML 已同步写回左侧结构化表单", "pass");
      render();
    },
    "save-case-version"() {
      const c = caseById(S.state.routeId);
      if (S.state.ui.yamlDirty) {
        const res = S.validateYaml(S.state.ui.yamlText, c);
        if (res.error) { S.state.ui.yamlError = res.error; toast(res.error, "danger"); render(); return; }
        c.steps = res.steps; S.state.ui.yamlDirty = false;
      }
      const check = S.validateYaml(S.caseToYaml(c), c);
      if (check.error) { S.state.ui.yamlError = check.error; toast(check.error, "danger"); render(); return; }
      c.version += 1; c.updated = nowStr();
      c.versions.unshift({ version: c.version, note: "编辑器保存更新", at: nowStr(), steps: JSON.parse(JSON.stringify(c.steps)) });
      S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.yamlError = "";
      toast(`已校验通过并保存为 v${c.version}`, "pass");
      render();
    },
    "download-case-yaml"() {
      const c = caseById(S.state.routeId);
      downloadFile(`${c.key}.yaml`, S.state.ui.yamlText, "text/yaml");
    },
    "open-picker"() { S.state.ui.modal = "picker"; render(); },
    "pick-widget-to-case"(el) {
      const c = caseById(S.state.routeId);
      c.steps.push({
        id: "s" + (c.steps.length + 1), action: "TAP", desc: `点击「${el.dataset.text}」`, timeoutMs: 8000, onFail: "stop",
        pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" },
        locators: [{ by: el.dataset.by, value: el.dataset.id }]
      });
      S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.modal = "";
      toast(`已从设备控件树提取 ${el.dataset.by} 定位器并插入步骤`, "pass");
      render();
    },
    "open-diff"() { S.state.ui.diffVersion = null; S.state.ui.modal = "diff"; render(); },
    "select-diff-ver"(el) { S.state.ui.diffVersion = Number(el.dataset.ver); render(); },
    "rollback-case"(el) {
      const c = caseById(S.state.routeId);
      const target = c.versions.find((v) => v.version === Number(el.dataset.ver));
      if (!target) return;
      c.steps = JSON.parse(JSON.stringify(target.steps));
      c.version += 1; c.updated = nowStr();
      c.versions.unshift({ version: c.version, note: `回滚自 v${target.version}`, at: nowStr(), steps: JSON.parse(JSON.stringify(c.steps)) });
      S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.modal = "";
      toast(`已回滚至 v${target.version} 内容并生成新版本 v${c.version}`, "pass");
      render();
    },
    // Suites / Datasets / Accounts
    "suite-setup"(el) { S.state.db.suites.find((s) => s.id === el.dataset.id).setupCaseId = el.value; toast("前置用例已更新"); },
    "suite-fail"(el) { S.state.db.suites.find((s) => s.id === el.dataset.id).failStrategy = el.value; toast("套件失败策略已更新"); },
    "suite-move"(el) {
      const su = S.state.db.suites.find((s) => s.id === el.dataset.id);
      const i = Number(el.dataset.idx), j = i + Number(el.dataset.dir);
      if (j < 0 || j >= su.caseIds.length) return;
      const [x] = su.caseIds.splice(i, 1); su.caseIds.splice(j, 0, x); render();
    },
    "suite-remove-case"(el) {
      const su = S.state.db.suites.find((s) => s.id === el.dataset.id);
      su.caseIds.splice(Number(el.dataset.idx), 1); render();
    },
    "suite-add-case"(el) {
      const sel = document.getElementById("addSuiteCase_" + el.dataset.id);
      if (!sel || !sel.value) return;
      S.state.db.suites.find((s) => s.id === el.dataset.id).caseIds.push(sel.value);
      toast("已加入套件", "pass"); render();
    },
    "import-dataset"(form) {
      const lines = form.csv.value.trim().split(/\r?\n/).filter(Boolean);
      if (lines.length < 2) { toast("CSV 至少包含表头和 1 行数据", "warn"); return; }
      const cols = lines[0].split(",").map((x) => x.trim());
      const rows = lines.slice(1).map((line) => Object.fromEntries(line.split(",").map((cell, i) => [cols[i], (cell || "").trim()])));
      S.state.db.datasets.push({ id: "ds-" + Date.now().toString(36), projectId: S.state.projectId, name: form.name.value.trim(), columns: cols, rows });
      toast(`已导入数据集（${rows.length} 行，变量：${cols.join(", ")}）`, "pass");
      render();
    },
    "open-new-account"() { S.state.ui.modal = "new-account"; render(); },
    "submit-new-account"(form) {
      S.state.db.accounts.unshift({
        id: "acc-" + Date.now().toString(36), projectId: S.state.projectId,
        alias: form.alias.value.trim(), username: form.username.value.trim(),
        extra: form.extra.value.trim(), tags: form.tags.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
        occupiedBy: ""
      });
      S.state.ui.modal = "";
      toast("账号已采用 AES-256-GCM 加密保存（明文已销毁）", "pass");
      render();
    },
    "toggle-account-lock"(el) {
      const a = S.state.db.accounts.find((x) => x.id === el.dataset.id);
      a.occupiedBy = a.occupiedBy ? "" : "多设备动态池已分配 (Pixel 6)";
      toast(a.occupiedBy ? "已从标签池动态领取该空闲账号并加锁" : "账号锁已释放，回归动态池");
      render();
    },
    "add-env-cred"(form) {
      S.state.db.envCredentials = S.state.db.envCredentials || [];
      S.state.db.envCredentials.unshift({
        id: "ec-" + Date.now().toString(36), projectId: S.state.projectId,
        name: form.name.value.trim(), whitelistAccount: form.whitelistAccount.value.trim(),
        fixedCaptcha: form.fixedCaptcha.value.trim(), note: form.note.value.trim()
      });
      toast("已录入白名单账号/固定验证码，创建任务时可选绑定", "pass");
      render();
    },
    "del-env-cred"(el) {
      S.state.db.envCredentials = (S.state.db.envCredentials || []).filter((x) => x.id !== el.dataset.id);
      toast("已删除环境凭证"); render();
    },
    // Explore & Drafts
    "explore-tab"(el) { S.state.ui.exploreTab = el.dataset.value; render(); },
    "open-drafts"() { S.state.ui.exploreTab = "drafts"; go("explore"); },
    "pick-exp"(el) { S.state.ui.selectedExpId = el.value; render(); },
    "click-flow-node"(el) {
      S.state.ui.selectedNodeId = el.dataset.id;
      const p = S.state.ui.selectedPath || [];
      if (!p.includes(el.dataset.id)) p.push(el.dataset.id);
      S.state.ui.selectedPath = p;
      render();
    },
    "clear-exp-path"() { S.state.ui.selectedPath = []; render(); },
    "pick-monitor-scene"(el) { S.state.ui.selectedNodeId = el.dataset.id; render(); },
    "merge-flow-nodes"() {
      const exp = S.state.db.explorations.find((e) => e.id === S.state.ui.selectedExpId);
      const keep = exp.nodes.find((n) => n.id === S.state.ui.selectedNodeId);
      const src = exp.nodes.find((n) => n.id === S.state.ui.mergeTargetId && !n.hidden);
      if (!keep || !src || keep.id === src.id) { toast("请选择另一个页面节点进行合并", "warn"); return; }
      src.hidden = true;
      keep.mergedFrom = src.id;
      keep.origName = keep.origName || keep.name;
      keep.name = `${keep.origName} + ${src.name}`;
      toast(`已合并为指纹别名「${keep.name}」，后续探索将沿用`, "pass");
      render();
    },
    "split-flow-node"() {
      const exp = S.state.db.explorations.find((e) => e.id === S.state.ui.selectedExpId);
      const keep = exp.nodes.find((n) => n.id === S.state.ui.selectedNodeId && n.mergedFrom);
      if (!keep) return;
      const src = exp.nodes.find((n) => n.id === keep.mergedFrom);
      if (src) src.hidden = false;
      keep.name = keep.origName || keep.name;
      keep.mergedFrom = "";
      toast("已拆分指纹别名节点", "pass");
      render();
    },
    "gen-draft-from-path"() {
      const exp = S.state.db.explorations.find((e) => e.id === S.state.ui.selectedExpId);
      const nodes = (S.state.ui.selectedPath || []).map((id) => exp.nodes.find((n) => n.id === id)).filter(Boolean);
      if (!nodes.length) { toast("请先在状态图上点击至少 1 个页面节点组成路径", "warn"); return; }
      const steps = nodes.map((n) => ({
        action: "TAP", desc: `进入「${n.name}」并交互`, locator: `${n.locator || "ocr_text/区域"}（平台从控件树提取）`,
        pageHint: `${n.activity} · ${n.simhash}`, scene: n.scene || "home"
      }));
      const hasSearchOrDetail = nodes.some((n) => n.name.includes("搜索") || n.name.includes("详情"));
      if (hasSearchOrDetail) {
        steps.push({ action: "ASSERT_EXISTS", desc: "断言目标页关键元素可见", locator: "id/result_list（真实控件）", pageHint: `${nodes[nodes.length - 1].activity} · ${nodes[nodes.length - 1].simhash}`, scene: nodes[nodes.length - 1].scene || "result", isAssert: true });
      }
      const nid = "dr-" + Date.now().toString(36);
      S.state.db.drafts.unshift({
        id: nid, projectId: S.state.projectId, title: nodes.map((n) => n.name).join(" → "),
        pathLabel: nodes.map((n) => n.name).join(" → "), asserts: hasSearchOrDetail ? 1 : 0, status: "DRAFT", trial: "", steps
      });
      S.state.ui.selectedDraftId = nid; S.state.ui.exploreTab = "drafts";
      toast("已按所选路径生成草稿（定位器与 page_hint 来自真实控件树）", "pass");
      render();
    },
    "jump-takeover-remote"(el) { actions["open-remote"]({ dataset: { id: el.dataset.dev } }); },
    "resume-explore"(el) {
      const exp = S.state.db.explorations.find((e) => e.id === el.dataset.id);
      exp.takeover = false; exp.takeoverReason = "";
      toast("已继续探索：平台重新采集当前页面指纹并恢复规划", "pass");
      render();
    },
    "pick-draft"(el) { S.state.ui.selectedDraftId = el.dataset.id; render(); },
    "add-draft-assert"(el) {
      const d = S.state.db.drafts.find((x) => x.id === el.dataset.id);
      d.steps.push({ action: "ASSERT_EXISTS", desc: "断言页面核心内容可见", locator: "id/content_root（真实控件）", pageHint: d.steps[d.steps.length - 1]?.pageHint || ".MainActivity", scene: d.steps[d.steps.length - 1]?.scene || "home", isAssert: true });
      d.asserts += 1;
      toast("已为草稿补充 1 条确定性断言（现在可采纳为 ACTIVE 用例）", "pass");
      render();
    },
    "trial-draft"(el) {
      const d = S.state.db.drafts.find((x) => x.id === el.dataset.id);
      d.trial = d.asserts > 0 ? "真机试运行全部步骤 PASSED（耗时 5.4s，LLM 调用 0 次）" : "试运行通过动作，但缺少断言，尚不可采纳";
      toast("草稿试运行完成", "pass");
      render();
    },
    "adopt-draft"(el) {
      const d = S.state.db.drafts.find((x) => x.id === el.dataset.id);
      if (d.asserts < 1) { toast("拦截：至少包含 1 个断言的草稿才能采纳为 ACTIVE 用例（FR-F13-02）", "danger"); return; }
      d.status = "ADOPTED";
      const cid = "c-" + Date.now().toString(36);
      const nc = {
        id: cid, projectId: S.state.projectId, key: "TC_EXP_" + String(S.state.db.cases.length + 1).padStart(3, "0"),
        title: d.title, priority: "P2", status: "ACTIVE", version: 1, tags: ["explore", "adopted"],
        datasetId: "", variables: {}, updated: nowStr(), setup: [], teardown: [],
        steps: d.steps.map((st, idx) => ({
          id: "s" + (idx + 1), action: st.action, desc: st.desc, timeoutMs: 8000, onFail: "stop",
          pageHint: { activity: (st.pageHint || ".MainActivity").split(" ")[0], simhash: (st.pageHint || "").split("· ")[1] || "3c7d91e2" },
          locators: [{ by: st.locator.startsWith("ocr") ? "ocr_text" : "id", value: st.locator.split("（")[0].replace(/^id\//, "com.matplatform.demo:id/").replace(/^ocr_text\//, "") }]
        })),
        versions: []
      };
      nc.versions.push({ version: 1, note: "由探索草稿采纳（真实控件属性生成定位器）", at: nowStr(), steps: JSON.parse(JSON.stringify(nc.steps)) });
      S.state.db.cases.unshift(nc);
      toast(`草稿已采纳为正式用例 ${nc.key}，可在「用例与资产库」查看`, "pass");
      render();
    },
    "delete-draft"(el) {
      S.state.db.drafts = S.state.db.drafts.filter((x) => x.id !== el.dataset.id);
      toast("草稿已删除"); render();
    },
    // Bugs
    "open-bug"(el) { S.state.ui.selectedBugId = el.dataset.id; go("bugs"); },
    "bug-sev"(el) { S.state.ui.bugSeverity = el.dataset.value; render(); },
    "bug-type"(el) { S.state.ui.bugType = el.value; render(); },
    "bug-stat"(el) { S.state.ui.bugStatus = el.dataset.value; render(); },
    "pick-bug"(el) { S.state.ui.selectedBugId = el.dataset.id; render(); },
    "bug-set-status"(el) {
      const b = S.state.db.bugs.find((x) => x.id === el.dataset.id);
      b.status = el.dataset.val;
      toast(el.dataset.val === "CONFIRMED" ? "缺陷已确认为真实 Bug" : "缺陷已关闭", "pass");
      render();
    },
    "bug-false-pos"(el) {
      const b = S.state.db.bugs.find((x) => x.id === el.dataset.id);
      b.status = "FALSE_POSITIVE";
      if (el.dataset.mode === "rule") {
        b.ignoredRule = true;
        S.getSettings().ignoreRules.unshift({ id: "ig-" + Date.now().toString(36), type: b.type, pattern: b.fingerprint, page: b.stepDesc, added: nowStr() });
        toast("已标记误报并写入项目「忽略规则」", "pass");
      } else toast("已标记为仅本次误报");
      render();
    },
    // Reports
    "pick-report-task"(el) { S.state.ui.reportTaskId = el.dataset.id; S.state.ui.reportVersionIdx = 0; render(); },
    "pick-report-ver"(el) { S.state.ui.reportVersionIdx = Number(el.dataset.idx); render(); },
    "regen-report"(el) {
      const t = taskById(el.dataset.id);
      if (!t) return;
      const snap = S.createReportSnapshot(t, "人工复核后手动重生成");
      S.state.ui.reportVersionIdx = 0;
      toast(`已手动生成新版本报告快照 v${snap.version}（原历史快照保留）`, "pass");
      render();
    },
    "export-report"(el) {
      const t = taskById(S.state.ui.reportTaskId);
      const snaps = S.getReportSnapshots(t);
      const snap = snaps[Math.min(S.state.ui.reportVersionIdx || 0, snaps.length - 1)];
      const st = snap.stats;
      if (el.dataset.kind === "json") {
        downloadFile(`summary-${t.id}-v${snap.version}.json`, JSON.stringify({ task_id: t.id, report_version: snap.version, name: t.name, score: st.score, risk: st.risk, pass_rate: st.rate, passed: st.passed, healed: st.healed, failed: st.failed, blocked: st.blocked, p0_bugs: st.p0, ai_calls: t.aiCalls }, null, 2), "application/json");
      } else if (el.dataset.kind === "md") {
        downloadFile(`report-${t.id}-v${snap.version}.md`, `# ${t.name} (报告 v${snap.version})\n\n- 质量评分：${st.score}\n- 发版风险：${st.risk}\n- 通过/自愈/失败/阻塞：${st.passed}/${st.healed}/${st.failed}/${st.blocked}\n- LLM 调用：${t.aiCalls} 次\n`, "text/markdown");
      } else {
        downloadFile(`report-${t.id}-v${snap.version}.html`, `<!doctype html><meta charset="utf-8"><title>${t.name}</title><body style="font-family:sans-serif;max-width:860px;margin:32px auto"><h1>${t.name} (快照 v${snap.version})</h1><p>质量评分：<b>${st.score}</b> ｜ 发版风险：<b>${st.risk}</b></p><p>依据：${st.riskReasons.join("；")}</p><p>离线单文件 HTML 报告（内嵌缩略图）</p></body>`, "text/html");
      }
      toast(`已导出报告 v${snap.version}（离线可用）`, "pass");
    },
    "resend-channel"(el) {
      const ch = S.state.db.channels.find((x) => x.id === el.dataset.id);
      ch.lastStatus = "OK";
      ch.logs.unshift({ at: nowStr(), status: "手动重发成功", detail: "HTTP 200 OK · HMAC 验签通过" });
      toast(`${ch.type} 已重发成功`, "pass");
      render();
    },
    // Models
    "open-new-model"() { S.state.ui.modal = "new-model"; render(); },
    "submit-new-model"(form) {
      const base = form.base.value.trim();
      const isLocal = /^https?:\/\/(127\.0\.0\.1|localhost|10\.|192\.168\.)/i.test(base);
      S.state.db.models.push({
        id: "m-" + Date.now().toString(36), projectId: S.state.projectId,
        name: form.name.value.trim(), provider: isLocal ? "本地部署" : "OpenAI 兼容",
        base, model: form.model.value.trim(), vision: true, coordMode: form.coordMode.value,
        inPrice: isLocal ? 0 : 0.01, outPrice: isLocal ? 0 : 0.03, isLocal, ok: true, latencyMs: 880
      });
      S.state.ui.modal = "";
      toast("新模型供应商已加密保存，请先完成坐标可视化核验", "pass");
      render();
    },
    "test-model"(el) {
      const m = S.state.db.models.find((x) => x.id === el.dataset.id);
      m.ok = true;
      toast(`${m.name} 连通性校验通过 (${m.latencyMs}ms)`, "pass");
      render();
    },
    "run-coord-test"(form) {
      const q = (S.state.ui.coordQuery || "").trim();
      const map = {
        "搜索框": { x: 46, y: 17, bbox: { x: 8, y: 13, w: 72, h: 8 } },
        "搜索": { x: 83, y: 17, bbox: { x: 75, y: 13, w: 17, h: 8 } },
        "第一条商品": { x: 48, y: 50, bbox: { x: 7, y: 43, w: 86, h: 14 } },
        "底部我的": { x: 82, y: 92, bbox: { x: 68, y: 88, w: 28, h: 8 } },
        "首页": { x: 18, y: 92, bbox: { x: 4, y: 88, w: 28, h: 8 } }
      };
      const hit = Object.entries(map).find(([k]) => q.includes(k))?.[1] || map["搜索框"];
      const model = S.state.db.models.find((m) => m.id === S.state.ui.coordModelId);
      S.state.ui.coordResult = { ...hit, px: Math.round(hit.x * 10.8), py: Math.round(hit.y * 24), mode: model?.coordMode || "normalized_1000" };
      S.state.ui.coordHistory = Math.min(5, S.state.ui.coordHistory + 1);
      toast(`坐标换算完成：(${S.state.ui.coordResult.px}, ${S.state.ui.coordResult.py})`, "pass");
      render();
    },
    "log-agent-filter"(el) { S.state.ui.logAgentFilter = el.value; render(); },
    // Settings & CI
    "settings-tab"(el) { S.state.ui.settingsTab = el.dataset.value; render(); },
    "add-rule-word"(form) {
      const v = form.val.value.trim();
      if (!v) return;
      S.getSettings()[form.dataset.list].push(v);
      toast("规则已更新并即时生效", "pass");
      render();
    },
    "del-rule-word"(el) { S.getSettings()[el.dataset.list].splice(Number(el.dataset.i), 1); render(); },
    "del-ignore"(el) { S.getSettings().ignoreRules = S.getSettings().ignoreRules.filter((x) => x.id !== el.dataset.id); render(); },
    "issue-ci-token"() {
      S.state.db.ciTokens.unshift({ id: "tk-" + Date.now().toString(36), projectId: S.state.projectId, name: "CI-Token-" + (S.state.db.ciTokens.length + 1), preview: "mat_live_" + Math.random().toString(16).slice(2, 8), created: nowStr(), lastUsed: "未使用", revoked: false });
      toast("已签发新项目级 API Token（仅展示一次哈希前缀）", "pass");
      render();
    },
    "revoke-ci-token"(el) { S.state.db.ciTokens.find((t) => t.id === el.dataset.id).revoked = true; toast("Token 已吊销", "warn"); render(); },
    "ci-lang"(el) { S.state.ui.ciScriptLang = el.dataset.value; render(); },
    "copy-ci-script"() {
      const text = document.getElementById("ciScriptBox")?.textContent || "";
      copyText(text).then((ok) => toast(ok ? "脚本已复制到剪贴板" : "浏览器拦截剪贴板，请手动选中复制", ok ? "pass" : "warn"));
    },
    "ci-run-trigger"() {
      const activeTk = ofProj(S.state.db.ciTokens).find((t) => !t.revoked);
      if (!activeTk) { toast("没有可用的 CI API Token，请先签发", "danger"); return; }
      const id = "t-ci-" + Date.now().toString(36).slice(-4);
      S.state.ui.ciTaskId = id;
      S.state.db.tasks.unshift({
        id, projectId: S.state.projectId, name: "CI 触发 · " + S.state.ui.ciPackage, type: "REGRESSION", status: "RUNNING",
        appLabel: S.state.ui.ciPackage, strategy: "UPGRADE_INSTALL", suiteName: "核心冒烟套件",
        devices: [S.state.db.devices[0]?.id || "d1"], trigger: "CI", createdAt: "刚刚", duration: "进行中",
        aiCalls: 0, tokens: 0, cost: 0, progress: 35, queueNote: "", diagClusters: []
      });
      S.state.ui.ciResponse = JSON.stringify(S.state.ui.ciWait
        ? { http_status: 202, task_id: id, status: "RUNNING", note: "wait=true 达 55s 阻塞上限，已返回 202 供客户端短轮询" }
        : { http_status: 200, task_id: id, status: "RUNNING" }, null, 2);
      toast(S.state.ui.ciWait ? "模拟 55s 上限返回 HTTP 202 + task_id" : "已触发 CI 任务并返回 task_id", "pass");
      render();
    },
    "ci-run-poll"() {
      const t = taskById(S.state.ui.ciTaskId);
      if (!t) return;
      t.status = "FINISHED"; t.progress = 100; t.duration = "3 分 12 秒";
      S.state.ui.ciResponse = JSON.stringify({ http_status: 200, task_id: t.id, status: "FINISHED", score: 100, risk: "低", passed: 3, failed: 0, ai_calls: 0 }, null, 2);
      toast("轮询完成：返回 summary.json 与任务详情一致", "pass");
      render();
    },
    "run-cleanup"() {
      const set = S.getSettings();
      S.state.ui.cleanupReport = `清理完成：已删除超过 ${set.passedDays} 天的 PASSED 步骤截图（释放 142 MB，归档 18 个 case_run XML 压缩包）；FAILED / HEALED_PASS / Bug 证据按 ${set.issueDays} 天保留策略完整留存。`;
      toast("分层产物清理完成", "pass");
      render();
    },
    "create-project"(form) {
      const name = form.name.value.trim();
      const id = "proj-" + Date.now().toString(36).slice(-4);
      S.state.db.projects.push({ id, name, desc: form.desc.value.trim(), created: "2026-12-01" });
      S.state.db.settings[id] = JSON.parse(JSON.stringify(window.MAT_SEED.settings.demo));
      toast(`项目「${name}」已创建`, "pass");
      render();
    },
    "delete-project"(el) {
      if (S.state.db.projects.length <= 1) return;
      S.state.db.projects = S.state.db.projects.filter((p) => p.id !== el.dataset.id);
      if (S.state.projectId === el.dataset.id) S.state.projectId = S.state.db.projects[0].id;
      toast("项目已删除");
      render();
    },
    // Demo Simulator Actions (isolated from product controls)
    "sim-advance-task"() {
      S.state.ui.simOpen = false;
      const t = ofProj(S.state.db.tasks).find((x) => x.status === "RUNNING");
      if (!t) { toast("当前项目无执行中任务，可先创建或启动一个任务", "warn"); render(); return; }
      const run = runsOf(t.id).find((r) => r.status === "RUNNING");
      if (run) {
        if (run.steps.length < 3) {
          run.steps.push({ id: "s" + (run.steps.length + 1), action: "ASSERT_EXISTS", desc: "断言搜索结果列表加载完成", tier: "Tier 1", locator: "id/result_list", durationMs: 680, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "result", tap: { x: 48, y: 34 }, signals: [], warnings: [], start: "10:02:14.000", end: "10:02:14.680", logs: ["10:02:14.210 Executor: Tier 1 命中，0 Token"], tree: [{ cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] });
          t.progress = Math.min(95, t.progress + 20);
        } else {
          run.status = "PASSED"; run.duration = "8.2s"; run.conclusion = "全部步骤通过（0 Token）。";
          const next = runsOf(t.id).find((r) => r.status === "QUEUED");
          if (next) { next.status = "RUNNING"; next.duration = "进行中"; next.steps = [{ id: "s1", action: "TAP", desc: "点击第一条商品进入详情", tier: "Tier 1", locator: "id/goods_card[0]", durationMs: 910, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "detail", tap: { x: 48, y: 34 }, signals: [], warnings: [], start: "10:02:16.000", end: "10:02:16.910", logs: ["10:02:16.410 Executor: 进入 .DetailActivity"], tree: [{ cls: "TextView", id: "detail_price", text: "¥500", depth: 2 }] }]; t.progress = 85; }
          else { t.status = "FINISHED"; t.progress = 100; t.duration = "2 分 44 秒"; t.devices.forEach((id) => { const d = deviceById(id); if (d && d.taskId === t.id) { d.status = "IDLE"; d.taskId = ""; d.taskName = ""; d.leaseExpires = ""; } }); }
        }
      }
      toast(`已推送任务「${t.name}」最新步骤（进度 ${t.progress}%）`, "pass");
      go("task/" + t.id);
    },
    "sim-takeover"() {
      S.state.ui.simOpen = false;
      const exp = ofProj(S.state.db.explorations)[0];
      if (!exp) { toast("当前项目暂无探索任务", "warn"); render(); return; }
      exp.takeover = true; exp.takeoverReason = "登录滑块验证码触发人工接管，已自动调用 restore_ime() 恢复系统键盘。";
      toast("已模拟探索触发人工接管，请从探索页前往设备中心处理", "warn");
      go("explore");
    },
    "sim-model-failover"() {
      S.state.ui.simOpen = false;
      S.state.ui.modelFailover = true;
      const primary = S.state.db.models.find((m) => !m.isLocal);
      if (primary) primary.ok = false;
      S.state.db.callLogs.unshift({ id: "cl-" + Date.now().toString(36), projectId: S.state.projectId, taskId: "sim", taskName: "故障切换验证", agent: "Code & Healing", model: "hy4-flash (备)", images: 2, inTok: 720, outTok: 95, ms: 860, cost: 0.003, status: "FAILOVER", at: nowStr() });
      toast("主模型不可达，已自动切至本地备用模型并写入日志", "warn");
      go("models");
    },
    "sim-second-browser"() {
      S.state.ui.simOpen = false;
      S.state.ui.modal = "lock-conflict";
      render();
    },
    "sim-p0-alert"() {
      S.state.ui.simOpen = false;
      toast("实时 P0 告警（/ws/ui）：DetailActivity 主线程 IllegalStateException 崩溃已触发！", "danger");
      render();
    }
  };

  // Drag-to-swipe & click on remote canvas
  let dragStart = null;
  document.body.addEventListener("pointerdown", (e) => {
    const scr = e.target.closest('[data-remote-canvas="1"]');
    if (!scr) return;
    const r = scr.getBoundingClientRect();
    dragStart = {
      x: Math.round(((e.clientX - r.left) / r.width) * 1000) / 10,
      y: Math.round(((e.clientY - r.top) / r.height) * 1000) / 10,
      rect: r
    };
  });
  document.body.addEventListener("pointerup", (e) => {
    if (!dragStart) return;
    const r = dragStart.rect;
    const x2 = Math.max(0, Math.min(100, Math.round(((e.clientX - r.left) / r.width) * 1000) / 10));
    const y2 = Math.max(0, Math.min(100, Math.round(((e.clientY - r.top) / r.height) * 1000) / 10));
    const dist = Math.hypot(x2 - dragStart.x, y2 - dragStart.y);
    if (dist > 6) {
      S.state.ui.remoteSwipe = { x1: dragStart.x, y1: dragStart.y, x2, y2 };
      toast(`已发送拖拽滑动 (${dragStart.x}%,${dragStart.y}%) → (${x2}%,${y2}%)`);
    } else {
      S.state.ui.remoteSwipe = null;
      S.state.ui.remoteClicks.push({ x: x2, y: y2 });
      toast(`已发送远程点击 (${x2}%, ${y2}%)，映射误差 ≤ 1%`);
    }
    dragStart = null;
    render();
  });

  // HTML5 Drag & Drop for Case Steps
  let dragStepIdx = null;
  document.body.addEventListener("dragstart", (e) => {
    const card = e.target.closest("[data-drag-step]");
    if (card) dragStepIdx = Number(card.dataset.dragStep);
  });
  document.body.addEventListener("dragover", (e) => {
    if (dragStepIdx != null && e.target.closest("[data-drag-step]")) e.preventDefault();
  });
  document.body.addEventListener("drop", (e) => {
    const card = e.target.closest("[data-drag-step]");
    if (dragStepIdx == null || !card) return;
    e.preventDefault();
    const targetIdx = Number(card.dataset.dragStep);
    const c = caseById(S.state.routeId);
    if (c && targetIdx !== dragStepIdx) {
      const [moved] = c.steps.splice(dragStepIdx, 1);
      c.steps.splice(targetIdx, 0, moved);
      S.state.ui.yamlText = S.caseToYaml(c);
      render();
    }
    dragStepIdx = null;
  });

  // Global Event Delegation
  document.body.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]");
    if (act && !["FORM", "INPUT", "SELECT", "TEXTAREA"].includes(act.tagName)) {
      e.preventDefault();
      actions[act.dataset.act]?.(act, e);
      return;
    }
    if (S.state.ui.simOpen && !e.target.closest(".sim-anchor")) {
      S.state.ui.simOpen = false;
      render();
    }
  });

  document.body.addEventListener("submit", (e) => {
    const form = e.target.closest("form[data-act]");
    if (!form) return;
    e.preventDefault();
    actions[form.dataset.act]?.(form, e);
  });

  document.body.addEventListener("input", (e) => {
    const el = e.target;
    if (el.dataset.live === "insp-tree") {
      const q = el.value.trim().toLowerCase();
      document.querySelectorAll("[data-tree-text]").forEach((row) => row.classList.toggle("hidden", Boolean(q) && !row.dataset.treeText.includes(q)));
      return;
    }
    if (el.id === "yamlEditor") {
      S.state.ui.yamlText = el.value;
      S.state.ui.yamlDirty = true;
      const c = caseById(S.state.routeId);
      const res = S.validateYaml(el.value, c);
      S.state.ui.yamlError = res.error;
      const nums = document.getElementById("yamlLineNums");
      if (nums) nums.textContent = el.value.split("\n").map((_, i) => i + 1).join("\n");
      const st = document.getElementById("yamlStatus");
      if (st) {
        st.className = "yaml-status " + (res.error ? "error" : "ok");
        st.textContent = res.error || "YAML 语法与 Schema 校验通过，点击「应用合法 YAML 到表单」写回左侧";
      }
      return;
    }
    if (el.dataset.caseMeta) {
      const c = caseById(S.state.routeId);
      if (c) { c[el.dataset.caseMeta] = el.value; S.state.ui.yamlText = S.caseToYaml(c); const ed = document.getElementById("yamlEditor"); if (ed) ed.value = S.state.ui.yamlText; }
      return;
    }
    if (el.dataset.stepEdit != null) {
      const c = caseById(S.state.routeId);
      const st = c?.steps[Number(el.dataset.stepEdit)];
      if (st) {
        st[el.dataset.key] = el.type === "number" ? Number(el.value) : el.value;
        S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.yamlDirty = false; S.state.ui.yamlError = "";
        const ed = document.getElementById("yamlEditor"); if (ed) ed.value = S.state.ui.yamlText;
      }
      return;
    }
    if (el.dataset.locEdit != null) {
      const c = caseById(S.state.routeId);
      const loc = c?.steps[Number(el.dataset.locEdit)]?.locators?.[Number(el.dataset.li)];
      if (loc) {
        loc[el.dataset.key] = el.dataset.key === "index" ? (el.value === "" ? undefined : Number(el.value)) : el.value;
        S.state.ui.yamlText = S.caseToYaml(c); S.state.ui.yamlDirty = false;
        const ed = document.getElementById("yamlEditor"); if (ed) ed.value = S.state.ui.yamlText;
      }
      return;
    }
    if (el.dataset.settingNum) {
      S.getSettings()[el.dataset.settingNum] = Number(el.value);
      return;
    }
    if (el.dataset.bind) {
      const val = el.type === "checkbox" ? el.checked : (el.type === "number" ? Number(el.value) : el.value);
      setBindPath(el.dataset.bind, val);
      if (el.id === "taskQueryInput" || el.id === "caseSearchInput" || el.dataset.rerender) render();
    }
  });

  document.body.addEventListener("change", (e) => {
    const el = e.target;
    if (el.id === "apkUploadInput") {
      const f = el.files?.[0];
      if (!f) return;
      const nm = f.name.toLowerCase();
      const errMap = [
        ["arm64-only", "INSTALL_FAILED_NO_MATCHING_ABIS", "CPU 架构不匹配：x86_64 模拟器无法安装仅含 arm64-v8a 的包，相关用例将标记 BLOCKED"],
        ["nosign", "INSTALL_PARSE_FAILED_NO_CERTIFICATES", "未签名 APK，请重新签名后上传"],
        ["downgrade", "INSTALL_FAILED_VERSION_DOWNGRADE", "版本降级：安装包 versionCode 低于设备已装版本"],
        ["conflict", "INSTALL_FAILED_UPDATE_INCOMPATIBLE", "签名不一致，请改用「卸载后安装」策略"],
        ["storage", "INSTALL_FAILED_INSUFFICIENT_STORAGE", "设备存储空间不足"],
        ["restricted", "INSTALL_FAILED_USER_RESTRICTED", "手机拒绝 USB 安装，请开启开发者选项「USB 安装」"],
        ["testonly", "INSTALL_FAILED_TEST_ONLY", "测试包需允许 test-only 安装"]
      ].find(([kw]) => nm.includes(kw));
      if (errMap) {
        S.state.ui.uploadResult = { ok: false, code: errMap[1], message: errMap[2] };
        toast("安装预检拦截：" + errMap[1], "danger");
      } else {
        S.state.ui.uploadResult = {
          ok: true, parseMs: 41, sha: "c98f012a7e44b19", abis: ["arm64-v8a", "x86_64"], minSdk: 24, targetSdk: 34,
          message: `文件 ${f.name} 解析成功（aapt2 独立子进程仅读 Manifest，未加载 DEX），SHA256 去重校验通过。`
        };
        toast("APK 解析完成，未阻塞主服务事件循环", "pass");
      }
      render();
      return;
    }
    if (el.dataset.settingFlag) {
      S.getSettings()[el.dataset.settingFlag] = el.checked;
      toast("项目策略已更新并即时生效", "pass");
      render();
      return;
    }
    if (el.dataset.caseMeta && el.tagName === "SELECT") {
      const c = caseById(S.state.routeId);
      if (c) { c[el.dataset.caseMeta] = el.value; S.state.ui.yamlText = S.caseToYaml(c); render(); }
      return;
    }
    if (el.dataset.stepEdit != null && el.tagName === "SELECT") {
      const c = caseById(S.state.routeId);
      const st = c?.steps[Number(el.dataset.stepEdit)];
      if (st) { st[el.dataset.key] = el.value; S.state.ui.yamlText = S.caseToYaml(c); render(); }
      return;
    }
    if (el.dataset.routeEdit != null) {
      S.state.db.agentRoutes[Number(el.dataset.routeEdit)][el.dataset.key] = el.value;
      toast("Agent 模型路由已更新", "pass");
      render();
      return;
    }
    if (el.dataset.act && (el.tagName === "SELECT" || el.type === "checkbox")) {
      actions[el.dataset.act]?.(el, e);
      return;
    }
    if (el.dataset.bind && (el.type === "checkbox" || el.tagName === "SELECT")) {
      setBindPath(el.dataset.bind, el.type === "checkbox" ? el.checked : el.value);
      if (el.dataset.rerender || el.type === "checkbox") render();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && (S.state.ui.modal || S.state.ui.wizard || S.state.ui.simOpen)) {
      S.state.ui.modal = ""; S.state.ui.wizard = null; S.state.ui.simOpen = false;
      render();
    }
  });

  window.addEventListener("hashchange", () => { parseHash(); render(); });

  parseHash();
  render();
  window.MAT_GO = go;

  // Automated Headless Verification Suite (?selftest=1)
  if (/[?&]selftest=1/.test(location.search)) {
    const res = [];
    const ok = (name, cond) => res.push(`${cond ? "PASS" : "FAIL"} ${name}`);
    const click = (sel) => document.querySelector(sel)?.click();
    try {
      document.getElementById("loginPass").value = "wrong";
      document.querySelector('form[data-act="login"] button[type="submit"]').click();
      ok("1. 登录拒绝错误密码", document.body.innerText.includes("错误"));
      document.getElementById("loginPass").value = "demo123";
      document.querySelector('form[data-act="login"] button[type="submit"]').click();
      ok("2. 登录进入质量工作台", document.body.innerText.includes("质量工作台") && document.body.innerText.includes("待处理收件箱"));

      go("task/t-128");
      ok("3. 任务详情与发版风险", document.body.innerText.includes("夜间回归 #128") && document.body.innerText.includes("高风险"));
      click('[data-act="run-view-mode"][data-value="matrix"]');
      ok("3b. 数据集在矩阵中默认折叠", document.body.innerText.includes("数据集 2 行"));
      click('[data-act="toggle-matrix-cell"]');
      ok("3c. 点击矩阵单元格可展开数据行", document.body.innerText.includes("行1(耳机)") && document.body.innerText.includes("行2(手机壳)"));
      click('[data-act="run-view-mode"][data-value="list"]');
      [...document.querySelectorAll('[data-act="pick-run"]')].find((n) => n.textContent.includes("自愈通过"))?.click();
      click('[data-act="heal-accept"]');
      ok("4. HEALED_PASS 复核生成新版本", document.body.innerText.includes("已确认正常改版") && document.body.innerText.includes("v5"));

      go("task/t-run");
      click('[data-act="cancel-task"]');
      ok("5. 取消任务当前用例记SKIPPED不算失败", document.body.innerText.includes("标记为 SKIPPED") && !document.body.innerText.includes("用例未跑完"));

      go("devices");
      ok("6a. 全平台共享设备池(跨项目5台均可见)", document.body.innerText.includes("Pixel 7 (Local VLM)") && document.body.innerText.includes("全平台共享资源池"));
      [...document.querySelectorAll('[data-act="open-remote"]')].find((n) => n.dataset.id === "d1")?.click();
      ok("6b. 空闲设备进入远控调试", document.body.innerText.includes("租约已锁定 (DEBUGGING)"));

      go("cases");
      click('[data-act="assets-tab"][data-value="envcreds"]');
      ok("6c. 测试资产含白名单与固定验证码子项", document.body.innerText.includes("13800008888") && document.body.innerText.includes("123456"));

      go("case/c-search");
      const ed = document.getElementById("yamlEditor");
      ed.value = ed.value.replace("点击搜索按钮", '点击搜"索按钮');
      ed.dispatchEvent(new Event("input", { bubbles: true }));
      ok("7. 非法 YAML 行级报错", (document.getElementById("yamlStatus")?.textContent || "").includes("引号未闭合"));
      click('[data-act="apply-yaml"]');
      ok("8. 非法 YAML 不覆盖左侧表单", [...document.querySelectorAll('[data-key="desc"]')].some((i) => i.value.includes("点击搜索按钮")));

      go("explore");
      click('[data-act="explore-tab"][data-value="drafts"]');
      [...document.querySelectorAll('[data-act="pick-draft"]')].find((n) => n.dataset.id === "dr2")?.click();
      click('[data-act="adopt-draft"][data-id="dr2"]');
      ok("9. 缺断言草稿禁止采纳", document.body.innerText.includes("至少包含 1 个断言"));

      go("report/t-128");
      ok("10a. 报告冻结v1快照并提示手动重生成", document.body.innerText.includes("快照 v1") && document.body.innerText.includes("检测到任务复核/缺陷状态已更新"));
      click('[data-act="regen-report"]');
      ok("10b. 手动生成v2新报告并保留v1", document.body.innerText.includes("快照 v2") && document.body.innerText.includes("v1 ("));

      go("models");
      ok("10c. 全局模型首选DeepSeek4.1Flash与HY4Flash", document.body.innerText.includes("deepseek-4.1-flash") && document.body.innerText.includes("hy4-flash"));

      go("settings");
      click('[data-act="settings-tab"][data-value="ci"]');
      click('[data-act="ci-run-trigger"]');
      ok("11. CI 触发返回 task_id", document.body.innerText.includes("task_id"));
    } catch (e) {
      res.push("FAIL 异常: " + e.message);
    }
    const pre = document.createElement("pre");
    pre.id = "selftest-out";
    pre.textContent = res.join("\n");
    document.body.appendChild(pre);
  }
})();
