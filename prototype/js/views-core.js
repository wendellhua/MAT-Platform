window.MAT_VIEWS_CORE = (function () {
  const S = window.MAT_STORE;
  const { esc, badge, ofProj, taskById, deviceById, caseById, runsOf, taskStats, LABEL } = S;

  function renderLogin() {
    const err = S.state.ui.loginError;
    return `
    <div class="login-shell">
      <section class="login-left">
        <div class="brand-badge">
          <div class="brand-mark">MAT</div>
          <div>
            <div style="font-weight:700;font-size:16px">MAT-Platform</div>
            <div style="font-size:12px;color:#94a3b8">移动端智能 UI 自动化测试平台 · v4.3</div>
          </div>
        </div>
        <div class="login-hero">
          <h1>AI 负责探索与判定，<br>代码负责确定性回放。</h1>
          <p>在单台 Windows 主机上完成 Android 真机与模拟器接入、自动探索生成用例、零 Token 回归回放、Tier 5 受控自愈与任务级深度排查。</p>
          <div class="charter-grid">
            <div class="charter-item"><b>P1 · 零 Token 回归</b><span>无异常信号与 AI_ASSERT 的回归执行，LLM 调用严格为 0</span></div>
            <div class="charter-item"><b>P2 · 两级漏斗检测</b><span>每步先跑本地 L1 检测，仅在命中可疑信号或定位失败时升维 L2</span></div>
            <div class="charter-item"><b>P4 · 拒绝静默放行</b><span>自愈通过标记 HEALED_PASS，定位器不自动写回，AI 断言永不缓存</span></div>
            <div class="charter-item"><b>P5 · 真实控件定位</b><span>写回用例的定位器与 page_hint 仅由真实控件树提取，非模型文本</span></div>
          </div>
        </div>
        <div class="login-meta">
          <span>Windows 11 / 10 x64</span>
          <span>Android 7.0+ (uiautomator2 3.x)</span>
          <span>SQLite WAL · 本地优先</span>
        </div>
      </section>
      <section class="login-right">
        <form class="login-box" data-act="login">
          <h2>登录工作台</h2>
          <p class="sub">单管理员模式（JWT 12 小时有效）。演示账号 <code class="mono">admin / demo123</code></p>
          <label class="field">
            <span>管理员账号</span>
            <input class="input" id="loginUser" name="user" value="admin" autocomplete="username" required />
          </label>
          <label class="field">
            <span>登录密码</span>
            <input class="input" id="loginPass" name="pass" type="password" value="demo123" autocomplete="current-password" required />
          </label>
          ${err ? `<div class="callout danger" style="margin-bottom:12px;padding:8px 10px">${esc(err)}</div>` : ""}
          <button class="btn primary" type="submit" style="width:100%;padding:9px">进入 MAT-Platform</button>
          <div class="xs-text faint mt-12" style="text-align:center">提示：右上角「演示控制台」可随时触发步骤推进、验证码接管与模型故障演练</div>
        </form>
      </section>
    </div>`;
  }

  function renderTrendSvg(trend) {
    const w = 440, h = 136, padX = 28, padY = 18;
    const pts = trend.map((t, i) => {
      const x = padX + (i * (w - padX * 2)) / Math.max(1, trend.length - 1);
      const y = h - padY - (t.score / 100) * (h - padY * 2);
      return { x, y, ...t };
    });
    const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const areaD = `${pathD} L${pts[pts.length - 1].x.toFixed(1)},${h - padY} L${pts[0].x.toFixed(1)},${h - padY} Z`;
    const refY = h - padY - 0.9 * (h - padY * 2);
    return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:142px;display:block">
      <line x1="${padX}" y1="${refY}" x2="${w - padX}" y2="${refY}" stroke="#cbd5e1" stroke-dasharray="4 3" stroke-width="1"/>
      <text x="${w - padX + 4}" y="${refY + 3}" font-size="9.5" fill="#64748b">90分</text>
      <path d="${areaD}" fill="rgba(13,122,114,0.10)"/>
      <path d="${pathD}" fill="none" stroke="#0d7a72" stroke-width="2.2" stroke-linejoin="round"/>
      ${pts.map((p) => `
        <circle cx="${p.x}" cy="${p.y}" r="3.6" fill="${p.score < 70 ? "#c81e1e" : "#0d7a72"}" stroke="#fff" stroke-width="1.5"/>
        <text x="${p.x}" y="${p.y - 8}" text-anchor="middle" font-size="10" font-weight="600" fill="${p.score < 70 ? "#c81e1e" : "#334155"}">${p.score}</text>
        <text x="${p.x}" y="${h - 4}" text-anchor="middle" font-size="10" fill="#64748b">${esc(p.label)}</text>
      `).join("")}
    </svg>`;
  }

  function renderOverview() {
    const tasks = ofProj(S.state.db.tasks);
    const devices = S.state.db.devices; // Q1: 全平台共享物理设备池
    const bugs = ofProj(S.state.db.bugs);
    const drafts = ofProj(S.state.db.drafts).filter((d) => d.status === "DRAFT");
    const healedRuns = S.state.db.caseRuns.filter((r) => r.status === "HEALED_PASS" && taskById(r.taskId)?.projectId === S.state.projectId);
    const pendingP0 = bugs.filter((b) => b.severity === "P0" && b.status === "PENDING");
    const onlineDevices = devices.filter((d) => d.status !== "OFFLINE");
    const idleDevices = devices.filter((d) => d.status === "IDLE");
    const runningTasks = tasks.filter((t) => t.status === "RUNNING");
    const takeoverExp = ofProj(S.state.db.explorations).find((e) => e.takeover);
    const latestFin = tasks.find((t) => t.type === "REGRESSION" && t.status === "FINISHED");
    const latestStat = latestFin ? taskStats(latestFin) : null;

    const todoItems = [];
    if (takeoverExp) {
      todoItems.push(`<div class="callout danger"><div><b>探索人工接管请求</b> · 「${esc(takeoverExp.name)}」遇到验证码已暂停并恢复系统输入法</div><button class="btn sm danger" data-act="go" data-hash="explore">前往处理</button></div>`);
    }
    pendingP0.forEach((b) => {
      todoItems.push(`<div class="callout danger"><div><b>P0 缺陷待确认</b> · ${esc(b.title)}（已复现 ${b.count} 次）</div><button class="btn sm" data-act="open-bug" data-id="${b.id}">查看证据</button></div>`);
    });
    healedRuns.forEach((r) => {
      const c = caseById(r.caseId);
      todoItems.push(`<div class="callout warn"><div><b>自愈通过待复核</b> · ${esc(c?.key || "")}「${esc(c?.title || "")}」使用了 Tier 5 新定位器</div><button class="btn sm warn" data-act="jump-run" data-task="${r.taskId}" data-run="${r.id}">去复核改版</button></div>`);
    });
    if (drafts.length) {
      todoItems.push(`<div class="callout info"><div><b>探索草稿池</b> · 有 ${drafts.length} 条新生成的用例草稿等待试运行与采纳</div><button class="btn sm" data-act="open-drafts">审核草稿</button></div>`);
    }

    return `
      <div class="page-head">
        <div>
          <h1>质量工作台</h1>
          <p class="sub">集中监控设备池在线健康、待复核自愈项、P0 缺陷与最近回归质量趋势</p>
        </div>
        <div class="actions">
          <button class="btn" data-act="go" data-hash="explore">${ic("explore")} 发起探索</button>
          <button class="btn primary" data-act="open-wizard">${ic("plus")} 创建测试任务</button>
        </div>
      </div>

      <div class="grid-4">
        <div class="stat-card">
          <div class="label">在线设备 / 空闲可调度 <span>${ic("devices")}</span></div>
          <div class="val">${onlineDevices.length} <span class="sm-text faint">/ ${devices.length} 台</span></div>
          <div class="foot">${idleDevices.length} 台空闲 · ${devices.filter((d) => d.status === "BUSY").length} 台执行中 · ${devices.filter((d) => d.status === "ERROR").length} 台自检异常</div>
        </div>
        <div class="stat-card">
          <div class="label">最近任务质量分 <span>${latestStat ? badge(latestStat.risk === "高" ? "FAILED" : latestStat.risk === "中" ? "HEALED_PASS" : "PASSED", "风险 " + latestStat.risk) : ""}</span></div>
          <div class="val" style="color:${latestStat?.score != null && latestStat.score < 70 ? "var(--fail)" : "var(--pass)"}">${latestStat?.score ?? "—"} <span class="sm-text faint">/ 100</span></div>
          <div class="foot">${latestFin ? esc(latestFin.name) + " · LLM " + latestFin.aiCalls + " 次" : "暂无已完成任务"}</div>
        </div>
        <div class="stat-card">
          <div class="label">待复核自愈 & 待办 P0 <span>${ic("shield")}</span></div>
          <div class="val" style="color:${pendingP0.length ? "var(--fail)" : healedRuns.length ? "var(--healed)" : "var(--pass)"}">${pendingP0.length + healedRuns.length}</div>
          <div class="foot">${pendingP0.length} 个未确认 P0 · ${healedRuns.length} 条 HEALED_PASS</div>
        </div>
        <div class="stat-card">
          <div class="label">执行中任务 & 本月 AI 成本 <span>${ic("spark")}</span></div>
          <div class="val">${runningTasks.length} <span class="sm-text faint">运行中</span></div>
          <div class="foot">近 7 天调用 ${S.state.db.callLogs.filter((l) => l.projectId === S.state.projectId).length} 次 · ¥${S.state.db.callLogs.filter((l) => l.projectId === S.state.projectId).reduce((a, b) => a + b.cost, 0).toFixed(2)}</div>
        </div>
      </div>

      <div class="grid-main-side">
        <div class="col" style="gap:16px">
          <section class="card">
            <div class="card-head">
              <h3>${ic("alert")} 待处理收件箱（人工闭环）</h3>
              <span class="xs-text faint">规则决定结果 · AI 仅给建议</span>
            </div>
            <div class="card-body col" style="gap:10px">
              ${todoItems.length ? todoItems.join("") : '<div class="callout pass">当前项目没有待复核的自愈用例或未确认 P0 缺陷，发版通道畅通。</div>'}
            </div>
          </section>

          <section class="card">
            <div class="card-head">
              <h3>${ic("tasks")} 最近测试任务</h3>
              <button class="btn sm ghost" data-act="go" data-hash="tasks">查看全部 ${ic("arrowRight")}</button>
            </div>
            <div style="overflow:auto">
              <table>
                <thead><tr><th>任务名称</th><th>状态</th><th>进度 / 结果</th><th>LLM</th><th>触发</th></tr></thead>
                <tbody>
                  ${tasks.slice(0, 5).map((t) => {
                    const st = taskStats(t);
                    const isExp = t.type === "EXPLORE";
                    const em = t.exploreMetrics || { pages: 6, steps: 26, tokens: t.tokens, bugs: 1 };
                    return `<tr class="clickable" data-act="${isExp ? "open-explore-task" : "go"}" data-id="${t.exploreId || ""}" data-hash="task/${t.id}">
                      <td><b>${esc(t.name)}</b><div class="xs-text faint">${esc(t.appLabel)}</div></td>
                      <td>${badge(t.status)}</td>
                      <td>${isExp
                        ? `<span class="xs-text muted">覆盖 <b>${em.pages}</b> 页 · <b>${em.steps}</b> 步 · <b>${em.bugs}</b> Bug</span>`
                        : (t.status === "RUNNING" ? `<div class="progress run" style="width:120px"><i style="width:${t.progress}%"></i></div><span class="xs-text faint">${t.progress}%</span>` : `<span style="color:var(--pass);font-weight:600">${st.passed}通过</span> · <span style="color:var(--fail)">${st.failed}失败</span>${st.healed ? ` · <span style="color:var(--healed)">${st.healed}自愈</span>` : ""}${st.blocked ? ` · <span style="color:var(--block)">${st.blocked}阻塞</span>` : ""}`)}</td>
                      <td class="num">${t.aiCalls === 0 ? '<span class="badge pass nodot">0 Token</span>' : t.aiCalls + " 次"}</td>
                      <td class="sm-text muted">${esc(LABEL[t.trigger] || t.trigger)}</td>
                    </tr>`;
                  }).join("") || '<tr><td colspan="5" class="muted">暂无任务，请点击右上角创建测试任务。</td></tr>'}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <div class="col" style="gap:16px">
          <section class="card">
            <div class="card-head">
              <h3>${ic("reports")} 近期质量分趋势</h3>
              <span class="xs-text faint">核心冒烟套件</span>
            </div>
            <div class="card-body">
              ${renderTrendSvg(S.state.db.trend.map((p, idx, arr) => (idx === arr.length - 1 && latestStat?.score != null ? { ...p, score: latestStat.score } : p)))}
              <div class="xs-text faint mt-8">公式：100 × 通过率 − 15 × P0 − 5 × P1（未复核自愈不计入分子）</div>
            </div>
          </section>

          <section class="card">
            <div class="card-head">
              <h3>${ic("devices")} 全局共享设备池速览</h3>
              <button class="btn sm ghost" data-act="go" data-hash="devices">设备中心</button>
            </div>
            <div class="card-body col" style="gap:8px">
              ${devices.map((d) => `
                <div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:9px">
                  <div>
                    <div class="row" style="gap:6px"><b>${esc(d.model)}</b>${badge(d.status)}</div>
                    <div class="xs-text faint">${esc(d.os)} · ${esc(d.abi)}${d.taskName ? " · " + esc(d.taskName) : ""}</div>
                  </div>
                  <button class="btn sm" data-act="open-remote" data-id="${d.id}" ${d.status === "OFFLINE" || d.status === "ERROR" ? "disabled" : ""}>${d.status === "BUSY" ? "只读查看" : "远控"}</button>
                </div>
              `).join("") || '<div class="muted sm-text">当前项目未绑定设备</div>'}
            </div>
          </section>
        </div>
      </div>`;
  }

  function renderTasksPage() {
    const tab = S.state.ui.tasksTab;
    const tasks = ofProj(S.state.db.tasks);
    const schedules = ofProj(S.state.db.schedules);
    const head = `
      <div class="page-head">
        <div>
          <h1>任务与执行</h1>
          <p class="sub">多设备 FIFO 并发调度；无异常确定性回归严格保持 0 次 LLM 调用</p>
        </div>
        <div class="actions">
          <button class="btn primary" data-act="open-wizard">${ic("plus")} 创建任务</button>
        </div>
      </div>
      <div class="tabs-bar">
        <button class="tab-btn ${tab === "list" ? "active" : ""}" data-act="tasks-tab" data-value="list">${ic("tasks")} 全部任务 <span class="tab-count">${tasks.length}</span></button>
        <button class="tab-btn ${tab === "schedules" ? "active" : ""}" data-act="tasks-tab" data-value="schedules">${ic("clock")} 定时计划 (Cron) <span class="tab-count">${schedules.length}</span></button>
      </div>`;

    if (tab === "schedules") return head + renderSchedulesBlock(schedules);

    const filtered = tasks.filter((t) => {
      const q = S.state.ui.taskQuery.trim().toLowerCase();
      const matchQ = !q || (t.name + t.appLabel + t.suiteName).toLowerCase().includes(q);
      const matchS = S.state.ui.taskStatus === "ALL" || t.status === S.state.ui.taskStatus;
      return matchQ && matchS;
    });
    const statusPills = [
      ["ALL", "全部"], ["RUNNING", "执行中"], ["PENDING", "排队中"], ["FINISHED", "已完成"], ["CANCELLED", "已取消"]
    ].map(([v, l]) => `<button class="${S.state.ui.taskStatus === v ? "active" : ""}" data-act="task-status-filter" data-value="${v}">${l}</button>`).join("");

    return head + `
      <div class="between">
        <div class="seg">${statusPills}</div>
        <input class="input" id="taskQueryInput" style="width:260px" placeholder="搜索任务名 / 安装包 / 套件…" value="${esc(S.state.ui.taskQuery)}" data-bind="ui.taskQuery" />
      </div>
      <div class="table-box">
        <table>
          <thead><tr><th>任务名称与被测包</th><th>类型</th><th>状态</th><th>设备数</th><th>执行结果 / 进度</th><th>LLM 成本</th><th>触发与耗时</th><th>操作</th></tr></thead>
          <tbody>
            ${filtered.map((t) => {
              const st = taskStats(t);
              const isExp = t.type === "EXPLORE";
              const em = t.exploreMetrics || { pages: 6, steps: 26, tokens: t.tokens, bugs: 1 };
              return `<tr class="clickable" data-act="${isExp ? "open-explore-task" : "go"}" data-id="${t.exploreId || ""}" data-hash="task/${t.id}">
                <td>
                  <b>${esc(t.name)}</b>
                  ${t.queueNote ? `<div class="xs-text" style="color:var(--healed)">${esc(t.queueNote)}</div>` : ""}
                  <div class="xs-text faint">${esc(t.appLabel)} · ${esc(LABEL[t.strategy] || t.strategy)}${t.credName ? ` · 凭证：${esc(t.credName)}` : ""}</div>
                </td>
                <td><span class="chip">${esc(LABEL[t.type] || t.type)}</span></td>
                <td>${badge(t.status)}</td>
                <td class="num">${t.devices.length} 台</td>
                <td>
                  ${isExp
                    ? `<div class="xs-text muted">覆盖 <b>${em.pages}</b> 页 · <b>${em.steps}</b> 步 · <b>${(em.tokens / 1000).toFixed(1)}k</b> tok · <b style="color:var(--fail)">${em.bugs}</b> Bug（不计通过率）</div>`
                    : (t.status === "RUNNING"
                      ? `<div class="row"><div class="progress run" style="width:110px"><i style="width:${t.progress}%"></i></div><span class="xs-text num">${t.progress}%</span></div>`
                      : `<div class="row" style="gap:6px"><span style="color:var(--pass);font-weight:600">${st.passed}通过</span>${st.healed ? `<span style="color:var(--healed);font-weight:600">${st.healed}自愈</span>` : ""}${st.failed ? `<span style="color:var(--fail);font-weight:600">${st.failed}失败</span>` : ""}${st.blocked ? `<span style="color:var(--block)">${st.blocked}阻塞</span>` : ""}${st.skipped ? `<span class="faint">${st.skipped}跳过</span>` : ""}</div>`)}
                </td>
                <td class="num">${t.aiCalls === 0 ? '<span class="badge pass nodot">0 Token</span>' : `${t.aiCalls}次 · ¥${t.cost.toFixed(2)}`}</td>
                <td><div class="sm-text">${esc(LABEL[t.trigger] || t.trigger)}</div><div class="xs-text faint">${esc(t.duration)}</div></td>
                <td>
                  <div class="row" style="gap:4px">
                    <button class="btn sm" data-act="rerun-task" data-id="${t.id}">复制重跑</button>
                    ${t.status === "RUNNING" ? `<button class="btn sm danger" data-act="cancel-task" data-id="${t.id}">取消</button>` : ""}
                  </div>
                </td>
              </tr>`;
            }).join("") || '<tr><td colspan="8" style="text-align:center;padding:32px" class="muted">没有符合筛选条件的任务</td></tr>'}
          </tbody>
        </table>
      </div>`;
  }

  function renderSchedulesBlock(schedules) {
    const suites = ofProj(S.state.db.suites);
    return `
      <div class="grid-main-side">
        <div class="table-box">
          <table>
            <thead><tr><th>计划名称</th><th>Cron 与时区</th><th>执行模板</th><th>下次触发</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              ${schedules.map((s) => `
                <tr>
                  <td><b>${esc(s.name)}</b><div class="xs-text faint mt-8">近期：${esc((s.history || []).slice(0, 2).join(" ｜ "))}</div></td>
                  <td><code class="mono" style="background:var(--bg-muted);padding:2px 6px;border-radius:4px">${esc(s.cron)}</code><div class="xs-text faint">${esc(s.tz)}</div></td>
                  <td class="sm-text">${esc(s.template)}</td>
                  <td class="sm-text">${esc(s.nextRun)}</td>
                  <td>${s.enabled ? badge("ACTIVE", "运行中") : badge("SKIPPED", "已暂停")}</td>
                  <td><button class="btn sm" data-act="toggle-schedule" data-id="${s.id}">${s.enabled ? "暂停" : "启用"}</button></td>
                </tr>
              `).join("") || '<tr><td colspan="6" class="muted">当前项目暂无定时计划</td></tr>'}
            </tbody>
          </table>
        </div>
        <form class="card" data-act="create-schedule">
          <div class="card-head"><h3>${ic("plus")} 新建定时任务</h3></div>
          <div class="card-body">
            <label class="field"><span>计划名称</span><input class="input" name="name" placeholder="例如：每晚 2 点冒烟回归" required /></label>
            <div class="field-row">
              <label class="field"><span>Cron 表达式</span><input class="input mono" name="cron" value="*/5 * * * *" required /></label>
              <label class="field"><span>时区</span><select class="select" name="tz"><option>Asia/Shanghai</option><option>UTC</option></select></label>
            </div>
            <label class="field"><span>关联套件</span><select class="select" name="suite">${suites.map((su) => `<option>${esc(su.name)}</option>`).join("") || "<option>默认套件</option>"}</select></label>
            <button class="btn primary" type="submit" style="width:100%">保存定时计划</button>
          </div>
        </form>
      </div>`;
  }

  function renderTaskDetail() {
    const task = taskById(S.state.routeId);
    if (!task || task.projectId !== S.state.projectId) {
      return `<div class="callout warn"><span>未找到该任务或已切换项目。</span><button class="btn sm" data-act="go" data-hash="tasks">返回任务列表</button></div>`;
    }
    const st = taskStats(task);
    const runs = runsOf(task.id);
    const devs = task.devices.map(deviceById).filter(Boolean);
    if (S.state.ui.runDeviceFilter && !task.devices.includes(S.state.ui.runDeviceFilter)) S.state.ui.runDeviceFilter = "";

    const filtered = runs.filter((r) => {
      if (S.state.ui.runDeviceFilter && r.deviceId !== S.state.ui.runDeviceFilter) return false;
      const f = S.state.ui.runFilter;
      if (f === "ALL") return true;
      if (f === "RUNNING") return r.status === "RUNNING" || r.status === "QUEUED";
      return r.status === f;
    });
    const selectedRun = filtered.find((r) => r.id === S.state.ui.selectedRunId)
      || filtered.find((r) => r.status === "HEALED_PASS" || r.status === "FAILED")
      || filtered[0] || runs[0];
    if (selectedRun) S.state.ui.selectedRunId = selectedRun.id;

    const kpiBtn = (key, num, lbl, tone) =>
      `<button class="kpi-btn ${tone} ${S.state.ui.runFilter === key ? "active" : ""}" data-act="run-filter" data-value="${key}"><span class="num">${num}</span><span class="lbl">${lbl}</span></button>`;

    const perDeviceBars = devs.map((d) => {
      const dr = runs.filter((r) => r.deviceId === d.id);
      const done = dr.filter((r) => !["RUNNING", "QUEUED"].includes(r.status)).length;
      const pct = dr.length ? Math.round((done / dr.length) * 100) : task.progress;
      return `<div class="row" style="gap:8px;min-width:210px">
        <span class="xs-text" style="font-weight:600">${esc(d.model)}</span>
        <div class="progress ${task.status === "RUNNING" ? "run" : ""}" style="flex:1"><i style="width:${pct}%"></i></div>
        <span class="xs-text num faint">${done}/${dr.length}</span>
      </div>`;
    }).join("");

    return `
      <div class="page-head">
        <div>
          <div class="row" style="gap:8px;margin-bottom:4px">
            <button class="btn sm ghost" data-act="go" data-hash="tasks">← 任务列表</button>
            ${badge(task.status)}
            ${task.aiCalls === 0 ? '<span class="badge pass nodot">0 Token 确定性执行</span>' : `<span class="badge brand nodot">LLM ${task.aiCalls} 次 · ${task.tokens} tok · ¥${task.cost.toFixed(2)}</span>`}
          </div>
          <h1>${esc(task.name)}</h1>
          <p class="sub">${esc(task.appLabel)} · ${esc(LABEL[task.strategy] || task.strategy)} · 套件「${esc(task.suiteName)}」 · 耗时 ${esc(task.duration)}</p>
        </div>
        <div class="actions">
          ${task.status === "PENDING" ? `<button class="btn primary" data-act="start-task" data-id="${task.id}">立即启动</button>` : ""}
          ${task.status === "RUNNING" ? `<button class="btn danger" data-act="cancel-task" data-id="${task.id}">取消任务</button>` : ""}
          <button class="btn" data-act="rerun-task" data-id="${task.id}">${ic("refresh")} 重新执行</button>
          <button class="btn primary" data-act="go" data-hash="report/${task.id}">${ic("reports")} 本次质量报告</button>
        </div>
      </div>

      <div class="kpi-strip">
        ${kpiBtn("PASSED", st.passed, "通过 (PASSED)", "tone-pass")}
        ${kpiBtn("HEALED_PASS", st.healed, "自愈通过 (待复核)", "tone-healed")}
        ${kpiBtn("FAILED", st.failed, "失败 (FAILED)", "tone-fail")}
        ${kpiBtn("BLOCKED", st.blocked, "阻塞 (BLOCKED)", "tone-block")}
        ${kpiBtn("SKIPPED", st.skipped, "跳过 (SKIPPED)", "")}
        ${kpiBtn("RUNNING", st.running, "执行中 / 排队", "tone-run")}
        <button class="kpi-btn ${st.p0 ? "tone-fail" : ""}" data-act="go" data-hash="bugs"><span class="num">${st.bugs}</span><span class="lbl">关联 Bug (${st.p0} P0)</span></button>
      </div>

      <div class="card">
        <div class="card-body between">
          <div class="col" style="gap:4px;flex:1;min-width:260px">
            <div class="row">
              <b>发版风险：${badge(st.risk === "高" ? "FAILED" : st.risk === "中" ? "HEALED_PASS" : "PASSED", st.risk + "风险")}</b>
              <span class="sm-text">通过率 <b>${st.rate == null ? "无有效结果" : Math.round(st.rate * 100) + "%"}</b></span>
              <span class="sm-text">质量分 <b>${st.score ?? "—"}</b></span>
            </div>
            <div class="xs-text muted">判定依据：${esc(st.riskReasons.join("；"))}</div>
          </div>
          <div class="col" style="gap:6px;min-width:260px">${perDeviceBars}</div>
        </div>
        ${(task.diagClusters || []).length ? `
          <div style="border-top:1px solid var(--border-subtle);padding:12px 16px;background:var(--bg-subtle)">
            <div class="xs-text" style="font-weight:700;color:var(--ink-secondary);margin-bottom:8px">任务级根因聚类（规则优先 · Diagnostician 补充）</div>
            <div class="grid-2">
              ${task.diagClusters.map((cl) => `
                <div style="background:#fff;border:1px solid var(--border);border-radius:8px;padding:10px 12px">
                  <div class="row" style="margin-bottom:4px">${badge(cl.category === "PRODUCT_BUG" ? "FAILED" : cl.category === "ENV_ISSUE" ? "BLOCKED" : "HEALED_PASS", cl.category)}<b class="sm-text">${esc(cl.title)}</b></div>
                  <div class="xs-text muted">${esc(cl.conclusion)}</div>
                </div>
              `).join("")}
            </div>
          </div>` : ""}
      </div>

      <div class="between">
        <div class="row">
          <select class="select" data-act="run-device-filter" ${devs.length < 2 ? "disabled" : ""}>
            <option value="">全部设备（${devs.length} 台）</option>
            ${devs.map((d) => `<option value="${d.id}" ${S.state.ui.runDeviceFilter === d.id ? "selected" : ""}>${esc(d.model)} (${esc(d.abi)})</option>`).join("")}
          </select>
          ${S.state.ui.runFilter !== "ALL" ? `<button class="btn sm ghost" data-act="run-filter" data-value="ALL">清除状态筛选</button>` : ""}
        </div>
        <div class="seg">
          <button class="${S.state.ui.runViewMode === "list" ? "active" : ""}" data-act="run-view-mode" data-value="list">用例列表</button>
          <button class="${S.state.ui.runViewMode === "matrix" ? "active" : ""}" data-act="run-view-mode" data-value="matrix">用例 × 设备矩阵</button>
        </div>
      </div>

      ${S.state.ui.runViewMode === "matrix" ? renderMatrix(task, runs) : renderRunList(filtered, selectedRun)}
      ${selectedRun ? renderInspector(selectedRun) : ""}`;
  }

  function renderRunList(runs, selectedRun) {
    return `<div class="table-box" style="max-height:230px">
      <table>
        <thead><tr><th>用例 & 执行版本</th><th>状态</th><th>执行设备</th><th>失败归因</th><th>耗时</th><th>诊断结论</th><th>操作</th></tr></thead>
        <tbody>
          ${runs.map((r) => {
            const c = caseById(r.caseId);
            const d = deviceById(r.deviceId);
            return `<tr class="clickable ${selectedRun && r.id === selectedRun.id ? "selected" : ""}" data-act="pick-run" data-id="${r.id}">
              <td>
                <b>${esc(c?.key || r.caseId)}</b> <span class="xs-text faint">v${r.caseVersion || 1}</span>
                ${r.dataRow ? `<span class="chip" style="margin-left:4px">数据集#${(r.rowIndex || 0) + 1}</span>` : ""}
                <div class="xs-text muted">${esc(c?.title || "")}</div>
              </td>
              <td>${badge(r.status)}${r.flaky ? ' <span class="badge healed nodot">flaky</span>' : ""}</td>
              <td class="sm-text">${esc(d?.model || r.deviceId)}</td>
              <td>${r.category ? `<span class="chip">${esc(r.category)} · ${esc(r.categorySource === "RULE" ? "规则" : r.categorySource === "AI" ? "AI" : "人工")}</span>` : '<span class="faint">—</span>'}</td>
              <td class="num sm-text">${esc(r.duration)}</td>
              <td class="sm-text muted" style="max-width:320px">${esc(r.conclusion)}</td>
              <td>${r.status === "FAILED" ? `<button class="btn sm" data-act="rerun-case" data-id="${r.id}">失败重跑</button>` : ""}</td>
            </tr>`;
          }).join("") || '<tr><td colspan="7" style="text-align:center;padding:24px" class="muted">当前筛选下没有用例运行</td></tr>'}
        </tbody>
      </table>
    </div>`;
  }

  function renderMatrix(task, runs) {
    const uniqCases = [...new Map(runs.map((r) => [r.caseId, caseById(r.caseId)])).values()].filter(Boolean);
    const expanded = S.state.ui.expandedMatrixCells || {};
    return `<div class="table-box">
      <table class="matrix">
        <thead><tr><th>用例（多行数据集默认折叠，点击单元格展开）</th>${task.devices.map((id) => `<th>${esc(deviceById(id)?.model || id)}</th>`).join("")}</tr></thead>
        <tbody>
          ${uniqCases.map((c) => `<tr>
            <td><b>${esc(c.key)}</b> <span class="xs-text muted">${esc(c.title)}</span></td>
            ${task.devices.map((did) => {
              const cellRuns = runs.filter((item) => item.caseId === c.id && item.deviceId === did);
              if (!cellRuns.length) return '<td class="faint">—</td>';
              if (cellRuns.length === 1) {
                return `<td><button class="btn sm ghost" data-act="pick-run" data-id="${cellRuns[0].id}">${badge(cellRuns[0].status)}</button></td>`;
              }
              const cellKey = `${c.id}__${did}`;
              const isOpen = Boolean(expanded[cellKey]);
              const p = cellRuns.filter((r) => r.status === "PASSED").length;
              const h = cellRuns.filter((r) => r.status === "HEALED_PASS").length;
              const f = cellRuns.filter((r) => r.status === "FAILED").length;
              const sumTone = f ? "fail" : h ? "healed" : "pass";
              return `<td>
                <button class="btn sm" data-act="toggle-matrix-cell" data-key="${cellKey}">
                  <span class="badge ${sumTone} nodot">数据集 ${cellRuns.length} 行 · ${p}通过${h ? "/" + h + "自愈" : ""}${f ? "/" + f + "失败" : ""}</span> ${isOpen ? "▾" : "▸"}
                </button>
                ${isOpen ? `<div class="col mt-8" style="align-items:center;gap:4px">
                  ${cellRuns.map((cr, idx) => `<button class="btn sm ghost" data-act="pick-run" data-id="${cr.id}"><span class="xs-text faint">行${idx + 1}${cr.dataRow ? "(" + esc(Object.values(cr.dataRow)[0]) + ")" : ""}</span> ${badge(cr.status)}</button>`).join("")}
                </div>` : ""}
              </td>`;
            }).join("")}
          </tr>`).join("")}
        </tbody>
      </table>
    </div>`;
  }

  function renderInspector(run) {
    const c = caseById(run.caseId);
    const steps = run.steps || [];
    const curStep = steps.find((s) => s.id === S.state.ui.selectedStepId)
      || steps.find((s) => s.healed || (s.signals || []).includes("CRASH") || s.aiAssert)
      || steps[steps.length - 1];
    if (curStep) S.state.ui.selectedStepId = curStep.id;
    const set = S.getSettings();

    const cats = ["", "PRODUCT_BUG", "ENV_ISSUE", "SCRIPT_OUTDATED", "DATA_ISSUE", "UNKNOWN"];
    const bugMatch = S.state.db.bugs.find((b) => b.runId === run.id || (b.taskId === run.taskId && (curStep?.signals || []).includes(b.type)));

    // Center visual stage
    let stageHtml = '<div class="muted sm-text" style="padding:40px">暂无步骤截图（用例排队中）</div>';
    if (curStep) {
      const mode = S.state.ui.shotMode;
      const modeBtns = [
        ["after", "动作后截图"],
        ["before", "动作前截图"],
        ["som", "SoM 标注图"],
        ...(curStep.healed ? [["compare", "自愈对照"]] : [])
      ].map(([m, l]) => `<button class="${mode === m ? "active" : ""}" data-act="shot-mode" data-value="${m}">${l}</button>`).join("");

      let visualBody = "";
      if (mode === "compare" && curStep.healed && curStep.healInfo) {
        visualBody = `
          <div class="row" style="gap:16px;justify-content:center;align-items:flex-start">
            <div class="col" style="align-items:center">
              <span class="badge fail nodot">基准切片（已失效）</span>
              ${window.MAT_PHONE.render(curStep.sceneBefore || "home", { size: "sm", bbox: { x: 74, y: 13, w: 18, h: 7, tone: "danger" } })}
              <code class="xs-text mono">${esc(curStep.healInfo.oldLocator)}</code>
            </div>
            <div class="col" style="align-items:center">
              <span class="badge healed nodot">Tier 5 命中 · 置信度 ${curStep.healInfo.confidence}</span>
              ${window.MAT_PHONE.render(curStep.sceneBefore || "home", { size: "sm", tap: curStep.tap, showSom: true, bbox: { x: 74, y: 13, w: 18, h: 7, tone: "heal" } })}
              <code class="xs-text mono" style="color:var(--pass)">${esc(curStep.healInfo.newLocator)}</code>
            </div>
          </div>`;
      } else {
        const scene = mode === "before" ? (curStep.sceneBefore || "home") : (curStep.sceneAfter || "home");
        const opts = {
          tap: mode === "before" ? null : curStep.tap,
          showSom: mode === "som",
          bbox: curStep.anomalyBox ? { ...curStep.anomalyBox, tone: "danger" } : null
        };
        visualBody = window.MAT_PHONE.render(scene, opts);
      }

      const somDetail = S.state.ui.selectedSom && mode === "som"
        ? `<div class="callout info" style="width:100%;padding:8px 10px"><div class="xs-text"><b>SoM #${S.state.ui.selectedSom.n}</b> · 来源 <code class="mono">${esc(S.state.ui.selectedSom.source)}</code> · ${esc(S.state.ui.selectedSom.type)} · id=<code class="mono">${esc(S.state.ui.selectedSom.id)}</code> · text=「${esc(S.state.ui.selectedSom.text)}」</div></div>`
        : "";

      stageHtml = `
        <div class="seg">${modeBtns}</div>
        ${visualBody}
        ${somDetail}
        <div class="xs-text faint" style="text-align:center">
          命中层级：<b>${esc(curStep.tier)}</b> · 定位器：<code class="mono">${esc(curStep.locator)}</code> · 耗时 ${curStep.durationMs}ms${curStep.visionQueueMs ? `（视觉队列等待 ${curStep.visionQueueMs}ms）` : ""}
        </div>`;
    }

    // Right pane tabs: Logs / Tree / AI
    const rTab = S.state.ui.inspRightTab;
    let rightBody = "";
    if (!curStep) {
      rightBody = '<div class="card-body muted sm-text">选择左侧步骤查看时间窗日志、控件树与 AI 推理详情。</div>';
    } else if (rTab === "logs") {
      rightBody = `
        <div class="card-body col" style="gap:10px">
          <div class="between">
            <span class="xs-text" style="font-weight:700">时间窗 logcat（起止前后各扩 1 秒）</span>
            <code class="xs-text mono faint">${esc(curStep.start)} ~ ${esc(curStep.end)}</code>
          </div>
          <div class="terminal">
            ${(curStep.logs || []).map((l) => `<div class="line ${/FATAL|Exception|Failure|CRASH/i.test(l) ? "err" : /Healer|Popup|Warn/i.test(l) ? "warn" : ""}">${esc(l)}</div>`).join("") || '<div class="line">该时间窗内无应用日志</div>'}
          </div>
          ${(run.categoryHistory || []).length ? `
            <div style="border-top:1px solid var(--border-subtle);padding-top:10px">
              <div class="xs-text" style="font-weight:700;margin-bottom:6px">归因变更记录</div>
              ${run.categoryHistory.map((h) => `<div class="xs-text muted">• [${esc(h.at)}] <b>${esc(h.source)}</b> → <code class="mono">${esc(h.value)}</code> ${esc(h.note || "")}</div>`).join("")}
            </div>` : ""}
        </div>`;
    } else if (rTab === "tree") {
      rightBody = `
        <div class="card-body col" style="gap:10px">
          <input class="input" id="inspTreeSearch" placeholder="按 resource-id / class / text 过滤控件…" data-live="insp-tree" />
          <div class="tree-box">
            ${(curStep.tree || []).map((n) => `
              <div class="tree-row" data-tree-text="${esc((n.cls + " " + n.id + " " + n.text).toLowerCase())}" style="padding-left:${8 + (n.depth || 0) * 14}px">
                <span><span class="cls">${esc(n.cls)}</span> ${n.id ? `<span class="id">#${esc(n.id)}</span>` : ""} ${n.text ? `<span class="txt">"${esc(n.text)}"</span>` : ""}</span>
              </div>
            `).join("") || '<div class="muted xs-text">该步骤未采集控件树快照</div>'}
          </div>
        </div>`;
    } else {
      let aiBlock = '<div class="muted sm-text">本步骤为确定性本地执行，未产生任何 LLM 调用（遵循宪章 P1）。</div>';
      if (curStep.healInfo) {
        const h = curStep.healInfo;
        aiBlock = `
          <div class="callout warn" style="flex-direction:column;gap:6px">
            <b>Tier 5 · Code & Healing 自愈门禁审计</b>
            <div class="xs-text">• 页面门禁：<code>${esc(h.pageHint)}</code>（未偏离）</div>
            <div class="xs-text">• 置信度：<b>${h.confidence}</b> ≥ 阈值 ${set.healMin}（放行）</div>
            <div class="xs-text">• 高危词护栏：<b>${esc(h.guardCheck)}</b></div>
            <div class="xs-text">• 平台提取真实控件：<code>${esc(h.newLocator)}</code>（文本「${esc(h.newText)}」）</div>
            <div class="xs-text muted">${esc(h.reason)}</div>
          </div>`;
      } else if (curStep.aiAssert) {
        const a = curStep.aiAssert;
        aiBlock = `
          <div class="callout ${a.passed ? "pass" : "danger"}" style="flex-direction:column;gap:6px">
            <b>AI_ASSERT · Smart Verifier 判定（永不缓存）</b>
            <div class="xs-text">• 结论：<b>${a.passed ? "通过 (PASSED)" : "失败 (FAILED)"}</b> · 置信度 <b>${a.confidence}</b>（门槛 ≥ ${set.assertMin}）</div>
            <div class="xs-text">• 断言提示：${esc(a.prompt)}</div>
            <div class="xs-text">• 模型理由：${esc(a.reason)}</div>
          </div>`;
      }
      rightBody = `<div class="card-body col" style="gap:10px">${aiBlock}</div>`;
    }

    return `
      <div class="col" style="gap:10px">
        <div class="card">
          <div class="card-body between">
            <div>
              <div class="row" style="gap:8px">
                <h3 style="font-size:15px">${esc(c?.key || "")} · ${esc(c?.title || "")}</h3>
                ${badge(run.status)}
                ${run.reviewStatus ? `<span class="badge healed nodot">${esc(run.reviewStatus)}</span>` : ""}
              </div>
              <div class="sm-text muted mt-8">${esc(run.conclusion)}</div>
              <div class="xs-text faint" style="margin-top:4px">
                本次回放版本：<b>v${run.caseVersion || 1}</b>（用例当前最新：v${c?.version || 1}）
                ${!set.heal ? ' · <span style="color:var(--healed)">项目当前已关闭自愈，新任务不再进入 Tier 5</span>' : ""}
              </div>
            </div>
            <div class="actions">
              ${run.status === "HEALED_PASS" ? `
                <button class="btn primary sm" data-act="heal-accept" data-id="${run.id}">${ic("check")} 确认是正常改版（写入新版本）</button>
                <button class="btn danger sm" data-act="heal-reject" data-id="${run.id}">确认是缺陷</button>` : ""}
              ${bugMatch ? `<button class="btn sm" data-act="open-bug" data-id="${bugMatch.id}">${ic("bugs")} 查看关联 Bug</button>` : ""}
              ${run.status === "FAILED" ? `<button class="btn sm" data-act="rerun-case" data-id="${run.id}">重跑本用例</button>` : ""}
              <select class="select" style="padding:4px 8px;font-size:12px" data-act="set-run-category" data-id="${run.id}" title="人工覆盖归因">
                ${cats.map((cat) => `<option value="${cat}" ${run.category === cat ? "selected" : ""}>${cat || "归因：未判定"}</option>`).join("")}
              </select>
            </div>
          </div>
        </div>

        <div class="inspector-shell">
          <div class="insp-pane">
            <div class="insp-pane-head"><span>步骤时间轴 (${steps.length})</span><span class="faint">点击切换证据</span></div>
            <div class="step-list">
              ${steps.map((s, idx) => `
                <button class="step-row ${curStep && s.id === curStep.id ? "active" : ""}" data-act="pick-step" data-id="${s.id}">
                  <div class="top-line">
                    <span class="act-pill">${idx + 1}. ${esc(s.action)}</span>
                    <span class="xs-text num faint">${s.durationMs}ms</span>
                  </div>
                  <div class="desc">${esc(s.desc)}</div>
                  <div class="meta">
                    <span>${esc(s.tier)}</span>
                    ${(s.signals || []).map((sig) => `<span class="badge ${sig === "CRASH" || sig === "PROCESS_DIED" ? "fail" : sig === "HEALED" ? "healed" : "brand"} nodot">${esc(sig)}</span>`).join("")}
                    ${s.aiAssert ? `<span class="badge ${s.aiAssert.passed ? "pass" : "fail"} nodot">AI断言 ${s.aiAssert.confidence}</span>` : ""}
                  </div>
                </button>
              `).join("") || '<div class="muted sm-text" style="padding:14px">等待执行步骤…</div>'}
            </div>
          </div>

          <div class="insp-pane">
            <div class="insp-pane-head"><span>视觉回放与标注画布</span><span class="faint">SoM 可点击查看真实控件</span></div>
            <div class="stage-body">${stageHtml}</div>
          </div>

          <div class="insp-pane">
            <div class="insp-pane-head" style="padding:6px 10px">
              <div class="seg">
                <button class="${rTab === "logs" ? "active" : ""}" data-act="insp-right-tab" data-value="logs">时间窗日志</button>
                <button class="${rTab === "tree" ? "active" : ""}" data-act="insp-right-tab" data-value="tree">控件树</button>
                <button class="${rTab === "ai" ? "active" : ""}" data-act="insp-right-tab" data-value="ai">AI / 门禁</button>
              </div>
            </div>
            ${rightBody}
          </div>
        </div>
      </div>`;
  }

  function renderWizardModal() {
    const w = S.state.ui.wizard;
    if (!w) return "";
    const steps = ["任务类型", "包与策略", "测试范围", "选择设备", "执行选项"];
    const suites = ofProj(S.state.db.suites);
    const cases = ofProj(S.state.db.cases);
    const devices = S.state.db.devices.filter((d) => d.status === "IDLE" || d.status === "BUSY"); // Q1 全局共享设备池
    const apps = ofProj(S.state.db.apps);
    const envCreds = ofProj(S.state.db.envCredentials || []);
    const allVers = apps.flatMap((a) => a.versions.map((v) => ({ label: `${a.name} ${v.version} (code ${v.code})`, id: v.id })));

    let body = "";
    if (w.step === 1) {
      body = `
        <div class="grid-2">
          <button type="button" class="card" style="text-align:left;padding:18px;border:2px solid ${w.type === "REGRESSION" ? "var(--brand)" : "var(--border)"};background:${w.type === "REGRESSION" ? "var(--brand-soft)" : "#fff"}" data-act="wizard-type" data-value="REGRESSION">
            <div class="row" style="margin-bottom:6px">${ic("tasks")} <b>确定性回归测试</b></div>
            <div class="sm-text muted">按套件或自选用例执行；支持数据集行展开；无异常严格 0 Token，失败按策略触发 Tier 5 自愈。</div>
          </button>
          <button type="button" class="card" style="text-align:left;padding:18px;border:2px solid ${w.type === "EXPLORE" ? "var(--brand)" : "var(--border)"};background:${w.type === "EXPLORE" ? "var(--brand-soft)" : "#fff"}" data-act="wizard-type" data-value="EXPLORE">
            <div class="row" style="margin-bottom:6px">${ic("explore")} <b>AI 自动探索与建模</b></div>
            <div class="sm-text muted">每个新页面指纹调用一次 Explorer 规划，自动构建页面状态图、发现崩溃/白屏并生成用例草稿。</div>
          </button>
        </div>`;
    } else if (w.step === 2) {
      body = `
        <label class="field"><span>被测包来源</span>
          <select class="select" data-bind="ui.wizard.sourceType" data-rerender="1">
            <option value="REPO" ${w.sourceType === "REPO" ? "selected" : ""}>仓库历史版本</option>
            <option value="URL" ${w.sourceType === "URL" ? "selected" : ""}>远程下载 URL（SHA256 自动缓存）</option>
            <option value="INSTALLED" ${w.sourceType === "INSTALLED" ? "selected" : ""}>设备已安装应用（仅填包名）</option>
          </select>
        </label>
        ${w.sourceType === "REPO" ? `<label class="field"><span>选择安装包版本</span><select class="select" data-bind="ui.wizard.appLabel">${allVers.map((v) => `<option ${w.appLabel === v.label ? "selected" : ""}>${esc(v.label)}</option>`).join("") || "<option>MAT Demo 1.4.0</option>"}</select></label>` : ""}
        ${w.sourceType === "URL" ? `<label class="field"><span>APK 远程 URL</span><input class="input" data-bind="ui.wizard.appLabel" value="${esc(w.appLabel)}" placeholder="https://builds.internal/demo-1.4.1.apk" /></label>` : ""}
        ${w.sourceType === "INSTALLED" ? `<label class="field"><span>已安装应用包名</span><input class="input mono" data-bind="ui.wizard.appLabel" value="${esc(w.appLabel)}" placeholder="com.matplatform.demo" /></label>` : ""}
        <label class="field"><span>安装策略</span>
          <select class="select" data-bind="ui.wizard.strategy">
            <option value="CLEAN_INSTALL" ${w.strategy === "CLEAN_INSTALL" ? "selected" : ""}>卸载后安装（CLEAN_INSTALL，最干净）</option>
            <option value="UPGRADE_INSTALL" ${w.strategy === "UPGRADE_INSTALL" ? "selected" : ""}>覆盖安装（UPGRADE_INSTALL，adb install -r）</option>
            <option value="LAUNCH_ONLY" ${w.strategy === "LAUNCH_ONLY" ? "selected" : ""}>仅启动（LAUNCH_ONLY，跳过安装）</option>
          </select>
        </label>
        <label class="check-row"><input type="checkbox" data-bind="ui.wizard.grantPerms" ${w.grantPerms ? "checked" : ""} /> 安装时自动授予全部运行时权限（install -g）</label>`;
    } else if (w.step === 3 && w.type === "REGRESSION") {
      body = `
        <label class="field"><span>任务名称</span><input class="input" data-bind="ui.wizard.name" value="${esc(w.name)}" /></label>
        <label class="field"><span>选择测试套件</span>
          <select class="select" data-bind="ui.wizard.suiteId">${suites.map((su) => `<option value="${su.id}" ${w.suiteId === su.id ? "selected" : ""}>${esc(su.name)}（${su.caseIds.length} 条用例）</option>`).join("")}</select>
        </label>
        <div class="field"><span>或自由勾选用例（勾选后优先使用勾选列表，关联数据集将自动按行展开）</span>
          <div style="max-height:170px;overflow:auto;border:1px solid var(--border);border-radius:8px;padding:8px 10px">
            ${cases.map((c) => {
              const ds = S.state.db.datasets.find((d) => d.id === c.datasetId);
              return `<label class="check-row"><input type="checkbox" data-act="wizard-toggle-case" data-id="${c.id}" ${w.caseIds.includes(c.id) ? "checked" : ""} /> <b>${esc(c.key)}</b> ${esc(c.title)} <span class="xs-text faint">v${c.version}</span> ${ds ? `<span class="badge brand nodot">数据集 ×${ds.rows.length}行</span>` : ""}</label>`;
            }).join("")}
          </div>
        </div>`;
    } else if (w.step === 3) {
      body = `
        <label class="field"><span>探索任务名称</span><input class="input" data-bind="ui.wizard.name" value="${esc(w.name || "连续探索 · 新版本")}" /></label>
        <label class="field"><span>测试意图（可选，留空默认按产品 UI 布局自由探索）</span><input class="input" data-bind="ui.wizard.testIntent" value="${esc(w.testIntent || "")}" placeholder="可留空自由探索；或输入如：重点测试搜索与购物车加购链路" /></label>
        <div class="field-row">
          <label class="field"><span>最大步数上限</span><input class="input" type="number" data-bind="ui.wizard.maxSteps" value="${w.maxSteps}" /></label>
          <label class="field"><span>最长时间（分钟）</span><input class="input" type="number" data-bind="ui.wizard.minutes" value="${w.minutes}" /></label>
        </div>
        <div class="field-row">
          <label class="field"><span>Token 上限</span><input class="input" type="number" data-bind="ui.wizard.tokenCap" value="${w.tokenCap}" /></label>
          <label class="field"><span>前置登录子用例（可选）</span><select class="select" data-bind="ui.wizard.loginCase"><option value="c-login">TC_DEMO_LOGIN（仅启动前运行 1 次）</option><option value="">不使用登录子用例</option></select></label>
        </div>
        <div class="callout info">探索为连续性自动探索，不计算通过率与质量分，仅统计覆盖页面数、步数、Token 与发现 Bug 数；高危词护栏自动生效。</div>`;
    } else if (w.step === 4) {
      body = `
        <div class="sm-text muted" style="margin-bottom:10px">从<b>全平台共享设备池</b>勾选目标设备（多机并发时支持从账号标签池动态领取空闲账号）；选择「任务占用」中的设备将自动 FIFO 排队。</div>
        <div class="col" style="gap:8px">
          ${devices.map((d) => `
            <label class="check-row" style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;justify-content:space-between">
              <span class="row"><input type="checkbox" data-act="wizard-toggle-dev" data-id="${d.id}" ${w.deviceIds.includes(d.id) ? "checked" : ""} /> <b>${esc(d.model)}</b> <span class="xs-text faint">${esc(d.os)} · ${esc(d.abi)} · ${esc(d.workerName)}</span></span>
              ${badge(d.status)}
            </label>
          `).join("") || '<div class="callout warn">当前平台没有在线可用设备，请先在设备中心排查异常或连接无线设备。</div>'}
        </div>`;
    } else {
      body = `
        <label class="field"><span>测试环境凭证（固定验证码 / 白名单账号，可选）</span>
          <select class="select" data-bind="ui.wizard.credId">
            <option value="">不绑定环境凭证</option>
            ${envCreds.map((ec) => `<option value="${ec.id}" ${w.credId === ec.id ? "selected" : ""}>${esc(ec.name)}（白名单 ${esc(ec.whitelistAccount)} / 固定码 ${esc(ec.fixedCaptcha)}）</option>`).join("")}
          </select>
        </label>
        <div class="col" style="gap:8px">
          ${w.type === "REGRESSION" ? `<label class="check-row"><input type="checkbox" data-bind="ui.wizard.autoRerun" ${w.autoRerun ? "checked" : ""} /> 失败用例结束后自动重跑 1 次（重跑通过标记 flaky）</label>` : ""}
          <label class="check-row"><input type="checkbox" data-bind="ui.wizard.patrol" ${w.patrol ? "checked" : ""} /> 开启关键页面首次视觉巡检（同页面指纹仅巡检一次）</label>
          <label class="check-row"><input type="checkbox" data-bind="ui.wizard.notify" ${w.notify ? "checked" : ""} /> 任务完成后按项目渠道推送报告与 P0 即时告警</label>
        </div>
        <div class="callout pass mt-12">
          <div><b>执行前确认</b>：将生成 <b>${w.deviceIds.length}</b> 个设备运行；套件前置用例单设备仅执行 1 次；单任务 AI 调用上限 <b>${S.getSettings().aiCap}</b> 次。</div>
        </div>`;
    }

    return `
      <div class="backdrop" data-act="close-modal">
        <div class="modal lg" data-act="noop">
          <div class="modal-head">
            <h3>创建测试任务向导</h3>
            <button class="btn sm ghost" data-act="close-modal">✕</button>
          </div>
          <div class="modal-body">
            <div class="wizard-steps">
              ${steps.map((s, i) => `<div class="w-step ${w.step === i + 1 ? "active" : w.step > i + 1 ? "done" : ""}"><i>${w.step > i + 1 ? "✓" : i + 1}</i><span>${s}</span></div>`).join("")}
            </div>
            ${body}
          </div>
          <div class="modal-foot">
            ${w.step > 1 ? `<button class="btn" data-act="wizard-nav" data-dir="-1">上一步</button>` : '<button class="btn ghost" data-act="close-modal">取消</button>'}
            <button class="btn primary" data-act="wizard-nav" data-dir="1">${w.step === 5 ? "立即创建任务" : "下一步"}</button>
          </div>
        </div>
      </div>`;
  }

  return { renderLogin, renderOverview, renderTasksPage, renderTaskDetail, renderWizardModal };
})();
