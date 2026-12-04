window.MAT_STORE = (function () {
  const LABEL = {
    PASSED: "通过", HEALED_PASS: "自愈通过", FAILED: "失败", BLOCKED: "阻塞", SKIPPED: "跳过",
    RUNNING: "执行中", QUEUED: "待执行", PENDING: "排队中", FINISHED: "已完成", CANCELLED: "已取消",
    ERROR: "异常", IDLE: "空闲", BUSY: "任务占用", DEBUGGING: "远控调试", OFFLINE: "离线", ONLINE: "在线",
    DRAFT: "草稿", ACTIVE: "已启用", ARCHIVED: "已归档",
    REGRESSION: "回归", EXPLORE: "探索",
    MANUAL: "手动", SCHEDULE: "定时", CI: "CI 流水线",
    CLEAN_INSTALL: "卸载后安装", UPGRADE_INSTALL: "覆盖安装", LAUNCH_ONLY: "仅启动",
    PENDING_BUG: "待确认", CONFIRMED: "已确认", FALSE_POSITIVE: "误报", CLOSED: "已关闭",
    P0: "P0 阻断", P1: "P1 严重", P2: "P2 一般"
  };

  const TONE = {
    PASSED: "pass", FINISHED: "pass", ACTIVE: "pass", CONFIRMED: "pass", IDLE: "pass", ONLINE: "pass",
    FAILED: "fail", P0: "fail",
    HEALED_PASS: "healed", P1: "healed", P2: "err",
    RUNNING: "run", BUSY: "run",
    DEBUGGING: "debug",
    BLOCKED: "block",
    SKIPPED: "skip", CANCELLED: "skip", FALSE_POSITIVE: "skip", CLOSED: "skip", ARCHIVED: "skip",
    QUEUED: "queue", PENDING: "queue", DRAFT: "queue",
    ERROR: "err", OFFLINE: "off"
  };

  const ACTIONS_META = [
    { name: "TAP", label: "TAP · 点击控件", needsLoc: true, params: [] },
    { name: "DOUBLE_TAP", label: "DOUBLE_TAP · 双击", needsLoc: true, params: [] },
    { name: "LONG_PRESS", label: "LONG_PRESS · 长按", needsLoc: true, params: ["durationMs"] },
    { name: "INPUT_TEXT", label: "INPUT_TEXT · 输入文本", needsLoc: true, params: ["text", "clear", "submit", "secure"] },
    { name: "CLEAR_TEXT", label: "CLEAR_TEXT · 清空文本", needsLoc: true, params: [] },
    { name: "SWIPE", label: "SWIPE · 手指滑动", needsLoc: false, params: ["direction"] },
    { name: "SCROLL_TO_FIND", label: "SCROLL_TO_FIND · 滚动查找", needsLoc: true, params: ["direction", "maxSwipes"] },
    { name: "TAP_IF_EXISTS", label: "TAP_IF_EXISTS · 存在则点击(1.5s)", needsLoc: true, params: [] },
    { name: "OPEN_DEEPLINK", label: "OPEN_DEEPLINK · 打开 DeepLink", needsLoc: false, params: ["text"] },
    { name: "WAIT_FOR", label: "WAIT_FOR · 等待元素出现", needsLoc: true, params: [] },
    { name: "WAIT_GONE", label: "WAIT_GONE · 等待元素消失", needsLoc: true, params: [] },
    { name: "EXTRACT_TEXT", label: "EXTRACT_TEXT · 提取文本(正则)", needsLoc: true, params: ["saveAs", "pattern"] },
    { name: "HTTP_HOOK", label: "HTTP_HOOK · 内网造数/清理", needsLoc: false, params: ["text"] },
    { name: "CALL_CASE", label: "CALL_CASE · 调用子用例", needsLoc: false, params: ["caseRef"] },
    { name: "ASSERT_EXISTS", label: "ASSERT_EXISTS · 断言存在(0 Token)", needsLoc: true, params: [] },
    { name: "ASSERT_NOT_EXISTS", label: "ASSERT_NOT_EXISTS · 断言不存在", needsLoc: true, params: [] },
    { name: "ASSERT_TEXT", label: "ASSERT_TEXT · 断言文本(0 Token)", needsLoc: true, params: ["text"] },
    { name: "ASSERT_PAGE", label: "ASSERT_PAGE · 断言 Activity", needsLoc: false, params: ["activity"] },
    { name: "AI_ASSERT", label: "AI_ASSERT · 智能语义断言(不缓存)", needsLoc: false, params: ["prompt"] }
  ];

  const db = JSON.parse(JSON.stringify(window.MAT_SEED));
  db.cases.forEach((c) => {
    c.versions.forEach((v, idx) => {
      if (!v.steps) {
        const clone = JSON.parse(JSON.stringify(c.steps));
        if (idx > 0 && clone[0]) clone[0].desc = clone[0].desc + "（历史版本 v" + v.version + "）";
        v.steps = clone;
      }
    });
  });

  const state = {
    authed: sessionStorage.getItem("mat-proto-v2-auth") === "1" || /[?&]demo=1/.test(location.search),
    projectId: "demo",
    db,
    route: "overview",
    routeId: "",
    ui: {
      simOpen: false,
      modal: "",
      loginError: "",
      // Tasks
      tasksTab: "list",
      taskQuery: "",
      taskStatus: "ALL",
      runFilter: "ALL",
      runDeviceFilter: "",
      runViewMode: "list",
      selectedRunId: "",
      selectedStepId: "",
      shotMode: "after", // after | before | som | compare
      inspRightTab: "logs", // logs | tree | ai
      selectedSom: null,
      wizard: null,
      // Explore
      exploreTab: "graph", // graph | monitor | drafts
      selectedExpId: "e1",
      selectedNodeId: "n2",
      mergeTargetId: "n5",
      selectedPath: ["n2", "n3", "n4"],
      selectedEdgeIdx: -1,
      selectedDraftId: "dr1",
      // Devices
      devicePlatform: "ANDROID",
      deviceStatus: "ALL",
      deviceTag: "ALL",
      remoteDeviceId: "",
      remoteReadonly: false,
      remoteClicks: [],
      remoteSwipe: null,
      remoteInputText: "",
      remoteTab: "control", // control | toolbox | logcat
      // Apps
      uploadResult: null,
      appSourceTab: "UPLOAD",
      // Cases & Assets
      assetsTab: "cases", // cases | suites | datasets | accounts
      caseSearch: "",
      yamlText: "",
      yamlCaseId: "",
      yamlDirty: false,
      yamlError: "",
      pickerModal: false,
      diffVersion: null,
      // Bugs
      bugSeverity: "ALL",
      bugType: "ALL",
      bugStatus: "ALL",
      selectedBugId: "b1",
      // Reports
      reportTaskId: "t-128",
      reportVersionIdx: 0,
      expandedMatrixCells: {},
      // Models
      modelFailover: false,
      coordDeviceId: "d1",
      coordModelId: "m1",
      coordQuery: "搜索框",
      coordResult: null,
      coordHistory: 0,
      logAgentFilter: "ALL",
      // Settings & CI
      settingsTab: "policy", // policy | ci | retention | projects
      ciScriptLang: "ps", // ps | bash
      ciWait: false,
      ciTaskId: "",
      ciResponse: "",
      ciPackage: "com.matplatform.demo",
      ciSuiteId: "s-smoke",
      ciDeviceTag: "冒烟",
      ciCallback: "https://ci.internal/hooks/mat",
      cleanupReport: ""
    }
  };

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
  }

  function badge(status, customText) {
    const label = customText || LABEL[status] || status;
    const tone = TONE[status] || "skip";
    return `<span class="badge ${tone}">${esc(label)}</span>`;
  }

  function ofProj(list) {
    return (list || []).filter((item) => item.projectId === state.projectId);
  }

  function getSettings() {
    if (!state.db.settings[state.projectId]) {
      state.db.settings[state.projectId] = JSON.parse(JSON.stringify(window.MAT_SEED.settings.demo));
    }
    return state.db.settings[state.projectId];
  }

  function taskById(id) { return state.db.tasks.find((t) => t.id === id); }
  function deviceById(id) { return state.db.devices.find((d) => d.id === id); }
  function caseById(id) { return state.db.cases.find((c) => c.id === id); }
  function runsOf(taskId) { return state.db.caseRuns.filter((r) => r.taskId === taskId); }

  function nowStr() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function taskStats(task) {
    const runs = runsOf(task.id);
    const cnt = (s) => runs.filter((r) => r.status === s).length;
    const passed = cnt("PASSED");
    const healed = cnt("HEALED_PASS");
    const failed = cnt("FAILED");
    const blocked = cnt("BLOCKED");
    const skipped = cnt("SKIPPED");
    const running = cnt("RUNNING") + cnt("QUEUED");
    const activeBugs = state.db.bugs.filter((b) => b.taskId === task.id && (b.status === "PENDING" || b.status === "CONFIRMED"));
    const p0 = activeBugs.filter((b) => b.severity === "P0").length;
    const p1 = activeBugs.filter((b) => b.severity === "P1").length;
    const p2 = activeBugs.filter((b) => b.severity === "P2").length;

    const denom = runs.length - skipped - blocked;
    const rate = denom > 0 ? passed / denom : null;
    const score = rate == null ? null : Math.max(0, Math.round(100 * rate - 15 * p0 - 5 * p1));
    const hasFlaky = runs.some((r) => r.flaky);
    const p0CaseFailed = runs.some((r) => r.status === "FAILED" && caseById(r.caseId)?.priority === "P0");

    let risk = "低";
    const riskReasons = [];
    if (p0 > 0) riskReasons.push(`存在 ${p0} 个未关闭 P0 缺陷`);
    if (p0CaseFailed) riskReasons.push("存在 P0 核心用例失败");
    if (rate != null && rate < 0.9) riskReasons.push(`通过率 ${Math.round(rate * 100)}% < 90%`);

    if (riskReasons.length > 0) {
      risk = "高";
    } else {
      if (rate != null && rate < 0.98) riskReasons.push(`通过率 ${Math.round(rate * 100)}% 在 90%–98% 区间`);
      if (healed > 0) riskReasons.push(`存在 ${healed} 条未人工复核的 HEALED_PASS`);
      if (hasFlaky) riskReasons.push("存在重跑通过的 flaky 用例");
      if (runs.length > 0 && blocked / runs.length > 0.1) riskReasons.push("阻塞用例占比超过 10%");
      if (riskReasons.length > 0) risk = "中";
      else riskReasons.push(rate == null ? "尚无有效执行结果" : "全部核心指标达标且无未复核自愈项");
    }

    return {
      total: runs.length, passed, healed, failed, blocked, skipped, running,
      bugs: activeBugs.length, p0, p1, p2, rate, score, risk, riskReasons, hasFlaky
    };
  }

  function caseToYaml(c) {
    const lines = [
      "schema_version: 1",
      `case_id: ${c.key}`,
      `title: ${c.title}`,
      "platform: ANDROID",
      `priority: ${c.priority || "P1"}`,
      `tags: [${(c.tags || []).join(", ")}]`
    ];
    if (c.datasetId) lines.push(`dataset_ref: ${c.datasetId}`);
    const vars = Object.entries(c.variables || {});
    if (vars.length) {
      lines.push("variables:");
      vars.forEach(([k, v]) => lines.push(`  ${k}: ${v}`));
    }
    if ((c.setup || []).length) {
      lines.push("setup:");
      c.setup.forEach((s) => {
        lines.push(`  - id: ${s.id}`);
        lines.push(`    action: ${s.action}`);
        if (s.caseRef) lines.push(`    case_ref: ${s.caseRef}`);
      });
    }
    lines.push("steps:");
    (c.steps || []).forEach((s) => {
      lines.push(`  - id: ${s.id}`);
      lines.push(`    action: ${s.action}`);
      if (s.desc) lines.push(`    desc: ${s.desc}`);
      if (s.text) lines.push(`    text: "${s.text}"`);
      if (s.prompt) lines.push(`    prompt: "${s.prompt}"`);
      if (s.activity) lines.push(`    activity: "${s.activity}"`);
      if (s.caseRef) lines.push(`    case_ref: ${s.caseRef}`);
      if (s.saveAs) lines.push(`    save_as: ${s.saveAs}`);
      if (s.pattern) lines.push(`    pattern: "${s.pattern}"`);
      if (s.direction) lines.push(`    direction: ${s.direction}`);
      if (s.timeoutMs && s.timeoutMs !== 8000) lines.push(`    timeout_ms: ${s.timeoutMs}`);
      if (s.onFail && s.onFail !== "stop") lines.push(`    on_fail: ${s.onFail}`);
      if (s.pageHint?.activity) {
        lines.push(`    page_hint: {activity: "${s.pageHint.activity}", simhash: "${s.pageHint.simhash || ""}"}`);
      }
      if ((s.locators || []).length) {
        lines.push("    locators:");
        s.locators.forEach((l) => {
          const idxPart = l.index != null && l.index !== "" ? `, index: ${l.index}` : "";
          lines.push(`      - {by: ${l.by}, value: "${l.value}"${idxPart}}`);
        });
      }
    });
    return lines.join("\n");
  }

  function validateYaml(yaml, currentCase) {
    const lines = yaml.split("\n");
    for (let i = 0; i < lines.length; i++) {
      const quotes = (lines[i].match(/"/g) || []).length;
      if (quotes % 2 !== 0) {
        return { error: `第 ${i + 1} 行：字符串引号未闭合，表单保持原步骤不变` };
      }
    }
    const seenIds = new Map();
    const knownVars = new Set(Object.keys(currentCase.variables || {}));
    const ds = state.db.datasets.find((d) => d.id === currentCase.datasetId);
    if (ds) ds.columns.forEach((col) => knownVars.add(col));
    for (let i = 0; i < lines.length; i++) {
      const mId = lines[i].match(/^\s*-\s*id:\s*([A-Za-z0-9_]+)/);
      if (mId) {
        if (seenIds.has(mId[1])) {
          return { error: `第 ${i + 1} 行：步骤 ID「${mId[1]}」与第 ${seenIds.get(mId[1])} 行重复` };
        }
        seenIds.set(mId[1], i + 1);
      }
      const mRef = lines[i].match(/case_ref:\s*([A-Za-z0-9_]+)/);
      if (mRef && mRef[1] === currentCase.key) {
        return { error: `第 ${i + 1} 行：检测到循环 CALL_CASE 引用自身（${currentCase.key}）` };
      }
      const varMatches = [...lines[i].matchAll(/\{\{([^}]+)\}\}/g)];
      for (const vm of varMatches) {
        const vname = vm[1].trim();
        if (!vname.startsWith("account.") && !vname.startsWith("account_pool.") && !knownVars.has(vname)) {
          return { error: `第 ${i + 1} 行：未定义变量 {{${vname}}}（请在 variables 或关联数据集中声明）` };
        }
      }
    }
    const stepPart = yaml.split(/\nsteps:\s*\n/)[1];
    if (!stepPart) return { error: "缺少 steps: 步骤块" };
    const chunks = stepPart.split(/\n(?= {2}-\s*id:)/).filter((ch) => ch.trim());
    const steps = chunks.map((ch) => {
      const id = (ch.match(/id:\s*([A-Za-z0-9_]+)/) || [])[1] || "s1";
      const action = (ch.match(/action:\s*([A-Z_]+)/) || [])[1] || "TAP";
      const desc = ((ch.match(/desc:\s*(.+)/) || [])[1] || "").trim();
      const text = (ch.match(/text:\s*"([^"]*)"/) || [])[1] || "";
      const prompt = (ch.match(/prompt:\s*"([^"]*)"/) || [])[1] || "";
      const activity = (ch.match(/activity:\s*"([^"]*)"/) || [])[1] || "";
      const saveAs = (ch.match(/save_as:\s*([A-Za-z0-9_]+)/) || [])[1] || "";
      const pattern = (ch.match(/pattern:\s*"([^"]*)"/) || [])[1] || "";
      const timeoutMs = Number((ch.match(/timeout_ms:\s*(\d+)/) || [])[1] || 8000);
      const onFail = (ch.match(/on_fail:\s*(stop|continue)/) || [])[1] || "stop";
      const phAct = (ch.match(/page_hint:\s*\{[^}]*activity:\s*"([^"]*)"/) || [])[1] || "";
      const phHash = (ch.match(/simhash:\s*"([^"]*)"/) || [])[1] || "";
      const locators = [...ch.matchAll(/\{by:\s*(\w+),\s*value:\s*"([^"]*)"(?:,\s*index:\s*(\d+))?\}/g)].map((m) => ({
        by: m[1], value: m[2], index: m[3] != null ? Number(m[3]) : undefined
      }));
      const prev = (currentCase.steps || []).find((s) => s.id === id) || {};
      return {
        ...prev, id, action, desc, text, prompt, activity, saveAs, pattern, timeoutMs, onFail,
        pageHint: phAct ? { activity: phAct, simhash: phHash } : (prev.pageHint || null),
        locators: locators.length ? locators : (action === "AI_ASSERT" || action === "ASSERT_PAGE" || action === "OPEN_DEEPLINK" ? [] : (prev.locators || []))
      };
    });
    return { error: "", steps };
  }

  db.reportSnapshots = {};
  function createReportSnapshot(task, note) {
    const list = db.reportSnapshots[task.id] || (db.reportSnapshots[task.id] = []);
    const st = taskStats(task);
    const snap = {
      version: list.length + 1,
      createdAt: note === "任务结束自动冻结快照" ? (task.createdAt || nowStr()) : nowStr(),
      note: note || "人工复核后手动重生成",
      stats: JSON.parse(JSON.stringify(st))
    };
    list.unshift(snap);
    return snap;
  }
  function getReportSnapshots(task) {
    if (!db.reportSnapshots[task.id] || !db.reportSnapshots[task.id].length) {
      createReportSnapshot(task, "任务结束自动冻结快照");
    }
    return db.reportSnapshots[task.id];
  }
  db.tasks.filter((t) => t.type === "REGRESSION" && (t.status === "FINISHED" || t.status === "CANCELLED")).forEach((t) => createReportSnapshot(t, "任务结束自动冻结快照"));

  return {
    state, LABEL, TONE, ACTIONS_META,
    esc, badge, ofProj, getSettings, taskById, deviceById, caseById, runsOf, nowStr,
    taskStats, caseToYaml, validateYaml, createReportSnapshot, getReportSnapshots
  };
})();
