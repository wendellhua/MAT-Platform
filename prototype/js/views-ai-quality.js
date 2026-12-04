window.MAT_VIEWS_AI = (function () {
  const S = window.MAT_STORE;
  const { esc, badge, ofProj, taskById, deviceById, caseById, runsOf, taskStats } = S;

  function renderExplorePage() {
    const tab = S.state.ui.exploreTab;
    const exps = ofProj(S.state.db.explorations);
    const exp = exps.find((e) => e.id === S.state.ui.selectedExpId) || exps[0];
    if (exp) S.state.ui.selectedExpId = exp.id;
    const drafts = ofProj(S.state.db.drafts);

    const head = `
      <div class="page-head">
        <div>
          <h1>智能探索与用例生成</h1>
          <p class="sub">页面级一次规划 + 页内零 Token 确定性遍历；选状态图路径直接生成基于真实控件属性的用例草稿</p>
        </div>
        <div class="actions">
          ${exps.length > 1 ? `<select class="select" data-act="pick-exp">${exps.map((e) => `<option value="${e.id}" ${exp && e.id === exp.id ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select>` : ""}
          <button class="btn primary" data-act="open-explore-wizard">${ic("explore")} 发起新探索</button>
        </div>
      </div>
      <div class="tabs-bar">
        <button class="tab-btn ${tab === "graph" ? "active" : ""}" data-act="explore-tab" data-value="graph">页面状态图 (Flow) ${exp ? `<span class="tab-count">${exp.nodes.filter((n) => !n.hidden).length} 页</span>` : ""}</button>
        <button class="tab-btn ${tab === "monitor" ? "active" : ""}" data-act="explore-tab" data-value="monitor">实时监控与 SoM 推理</button>
        <button class="tab-btn ${tab === "drafts" ? "active" : ""}" data-act="explore-tab" data-value="drafts">用例草稿池 <span class="tab-count">${drafts.filter((d) => d.status === "DRAFT").length}</span></button>
      </div>`;

    if (tab === "drafts") return head + renderDraftsTab(drafts);
    if (!exp) {
      return head + `<div class="card"><div class="card-body between" style="padding:28px"><div><h3>当前项目尚未运行过自动探索</h3><p class="muted mt-8">发起一次探索任务后，系统将自动构建页面状态图并收集崩溃/白屏缺陷。</p></div><button class="btn primary" data-act="open-explore-wizard">立即发起探索</button></div></div>`;
    }

    const takeoverBanner = exp.takeover ? `
      <div class="callout danger">
        <div><b>人工接管暂停中</b> · ${esc(exp.takeoverReason || "遇到登录验证码，系统输入法已自动恢复。")} 请先到设备中心远控处理，再回到此处点击「继续探索」（将重新计算当前页面指纹）。</div>
        <div class="row">
          <button class="btn sm" data-act="jump-takeover-remote" data-dev="${exp.deviceId || "d1"}">前往设备中心远控</button>
          <button class="btn sm primary" data-act="resume-explore" data-id="${exp.id}">处理完成，继续探索</button>
        </div>
      </div>` : "";

    if (tab === "monitor") return head + takeoverBanner + renderExploreMonitor(exp);
    return head + takeoverBanner + renderExploreGraph(exp);
  }

  function renderExploreGraph(exp) {
    const visibleNodes = exp.nodes.filter((n) => !n.hidden);
    const byId = Object.fromEntries(exp.nodes.map((n) => [n.id, n]));
    const selectedNode = visibleNodes.find((n) => n.id === S.state.ui.selectedNodeId) || visibleNodes[0];
    if (selectedNode) S.state.ui.selectedNodeId = selectedNode.id;
    const pathSet = new Set(S.state.ui.selectedPath || []);

    const edgeSvg = (exp.edges || []).map((e) => {
      const a = byId[e.from], b = byId[e.to];
      if (!a || !b || a.hidden || b.hidden) return "";
      const sameCol = Math.abs(a.x - b.x) < 40;
      const inPath = pathSet.has(e.from) && pathSet.has(e.to);
      let dPath, lx, ly;
      if (sameCol) {
        const x1 = a.x + 73, y1 = a.y + 84, x2 = b.x + 73, y2 = b.y;
        dPath = `M${x1},${y1} L${x2},${y2}`;
        lx = x1; ly = (y1 + y2) / 2;
      } else {
        const x1 = a.x + 146, y1 = a.y + 42, x2 = b.x, y2 = b.y + 42;
        const cx = (x1 + x2) / 2;
        dPath = `M${x1},${y1} C${cx},${y1} ${cx},${y2} ${x2},${y2}`;
        lx = cx; ly = (y1 + y2) / 2 - 10;
      }
      return `
        <path d="${dPath}" fill="none" stroke="${inPath ? "#2563eb" : "#94a3b8"}" stroke-width="${inPath ? 2.4 : 1.5}" marker-end="url(#${inPath ? "flowArrBlue" : "flowArr"})"/>
        <rect x="${lx - 34}" y="${ly - 9}" width="68" height="17" rx="8.5" fill="${inPath ? "#eff6ff" : "#ffffff"}" stroke="${inPath ? "#93c5fd" : "#cbd5e1"}"/>
        <text x="${lx}" y="${ly + 3}" text-anchor="middle" class="flow-edge-label">${esc(e.label)}</text>`;
    }).join("");

    const mergeCandidates = visibleNodes.filter((n) => n.id !== selectedNode?.id);

    return `
      <div class="grid-main-side">
        <div class="col" style="gap:10px">
          <div class="between">
            <div class="row xs-text muted">
              <span>测试意图：<b>${esc(exp.testIntent || "未填（按产品 UI 布局自由探索）")}</b></span>
              <span>· 覆盖：<b>${visibleNodes.length} 页</b></span>
              <span>· 步数：<b>${exp.steps}/${exp.maxSteps}</b></span>
              <span>· Token：<b>${exp.tokens.toLocaleString()}</b></span>
              <span>· 发现 Bug：<b>${ofProj(S.state.db.bugs).filter((b) => b.taskId === exp.taskId || b.id === "b1").length} 个</b></span>
            </div>
            <div class="row">
              <button class="btn sm" data-act="clear-exp-path">清空已选路径</button>
              <button class="btn sm primary" data-act="gen-draft-from-path">${ic("spark")} 用已选路径生成草稿 (${(S.state.ui.selectedPath || []).length} 页)</button>
            </div>
          </div>

          <div class="flow-canvas">
            <div class="flow-stage">
            <svg>
              <defs>
                <marker id="flowArr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,1 L7,4 L0,7 Z" fill="#94a3b8"/></marker>
                <marker id="flowArrBlue" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,1 L7,4 L0,7 Z" fill="#2563eb"/></marker>
              </defs>
              ${edgeSvg}
            </svg>
            ${visibleNodes.map((n) => {
              const pIdx = (S.state.ui.selectedPath || []).indexOf(n.id);
              const cls = ["flow-node", selectedNode?.id === n.id ? "selected" : "", pIdx >= 0 ? "in-path" : "", n.skipped ? "skipped" : ""].filter(Boolean).join(" ");
              return `<button class="${cls}" style="left:${n.x}px;top:${n.y}px" data-act="click-flow-node" data-id="${n.id}">
                <div class="node-top">
                  <b>${esc(n.name)}</b>
                  ${pIdx >= 0 ? `<span class="badge run nodot">#${pIdx + 1}</span>` : n.skipped ? '<span class="badge fail nodot">护栏</span>' : ""}
                </div>
                <div class="act-sub">${esc(n.activity)} · ${esc(n.simhash)}</div>
                <div class="cov"><span>Tab: ${esc(n.tab || "无")}</span><span>覆盖 ${esc(n.cov)}</span></div>
              </button>`;
            }).join("")}
            </div>
          </div>
          <div class="xs-text faint">操作提示：点击页面节点查看指纹与控件详情，并按顺序加入路径；连选完成后点击右上角「用已选路径生成草稿」。</div>
        </div>

        <section class="card">
          <div class="card-head">
            <h3>${selectedNode ? esc(selectedNode.name) : "节点详情"}</h3>
            ${selectedNode?.skipped ? badge("FAILED", "高危跳过") : badge("PASSED", "已建模")}
          </div>
          <div class="card-body col" style="gap:12px">
            ${selectedNode ? `
              <div style="display:flex;justify-content:center">
                ${window.MAT_PHONE.render(selectedNode.scene || "home", { size: "sm", showSom: true })}
              </div>
              <div class="xs-text col" style="gap:4px">
                <div><b>页面摘要：</b>${esc(selectedNode.summary)}</div>
                <div><b>多重集指纹：</b><code class="mono">${esc(selectedNode.activity)}</code> · SimHash <code class="mono">${esc(selectedNode.simhash)}</code> · 底部 Tab「${esc(selectedNode.tab || "无")}」</div>
                <div><b>代表控件属性：</b><code class="mono">${esc(selectedNode.locator || "OCR+网格补盲")}</code></div>
              </div>
              ${selectedNode.skipped ? `<div class="callout danger" style="padding:8px 10px">${esc(selectedNode.skipReason)}</div>` : ""}
              <div style="border-top:1px solid var(--border-subtle);padding-top:10px" class="col">
                <span class="xs-text" style="font-weight:700">人工指纹别名治理（合并 / 拆分）</span>
                <div class="row">
                  <select class="select" style="flex:1;padding:5px 8px;font-size:12px" data-bind="ui.mergeTargetId">
                    ${mergeCandidates.map((m) => `<option value="${m.id}" ${S.state.ui.mergeTargetId === m.id ? "selected" : ""}>把「${esc(m.name)}」并入当前页</option>`).join("")}
                  </select>
                  <button class="btn sm" data-act="merge-flow-nodes">合并</button>
                  ${selectedNode.mergedFrom ? `<button class="btn sm warn" data-act="split-flow-node">拆分</button>` : ""}
                </div>
              </div>
            ` : ""}
          </div>
        </section>
      </div>`;
  }

  function renderExploreMonitor(exp) {
    const bugs = ofProj(S.state.db.bugs).slice(0, 3);
    const activeNode = exp.nodes.find((n) => n.id === S.state.ui.selectedNodeId) || exp.nodes[1];
    return `
      <div class="grid-main-side">
        <section class="card">
          <div class="card-head">
            <h3>${ic("spark")} 实时双图视觉与 SoM 编号画布（支持 Hybrid 容器补盲）</h3>
            <div class="row">
              <button class="btn sm" data-act="pick-monitor-scene" data-id="n2">首页 (原生)</button>
              <button class="btn sm" data-act="pick-monitor-scene" data-id="n6">活动页 (WebView 补盲)</button>
              <button class="btn sm" data-act="pick-monitor-scene" data-id="n7">订单页 (高危护栏)</button>
            </div>
          </div>
          <div class="card-body">
            <div class="row" style="justify-content:center;gap:20px;align-items:flex-start">
              <div class="col" style="align-items:center">
                <span class="badge brand nodot">1. 干净原图 (短边≤720px)</span>
                ${window.MAT_PHONE.render(activeNode?.scene || "home", { size: "sm" })}
              </div>
              <div class="col" style="align-items:center">
                <span class="badge pass nodot">2. SoM 标注图 (绿原生 / 蓝输入 / 橙OCR / 紫网格)</span>
                ${window.MAT_PHONE.render(activeNode?.scene || "home", { size: "sm", showSom: true })}
              </div>
            </div>
            <div class="callout info mt-12"><div><b>Explorer 规划摘要：</b>${esc(exp.reasoning)}</div></div>
          </div>
        </section>

        <div class="col" style="gap:14px">
          <section class="card">
            <div class="card-head"><h3>资源上限保护</h3></div>
            <div class="card-body col" style="gap:10px">
              <div>
                <div class="between xs-text"><span>步数配额</span><b class="num">${exp.steps} / ${exp.maxSteps}</b></div>
                <div class="progress mt-8"><i style="width:${Math.round((exp.steps / exp.maxSteps) * 100)}%"></i></div>
              </div>
              <div>
                <div class="between xs-text"><span>Token 消耗</span><b class="num">${exp.tokens.toLocaleString()} / ${exp.tokenCap.toLocaleString()}</b></div>
                <div class="progress mt-8"><i style="width:${Math.min(100, Math.round((exp.tokens / exp.tokenCap) * 100))}%"></i></div>
              </div>
              <div class="xs-text muted">新页面规划仅调 1 次模型（共 ${exp.llmCalls} 次），回退重放每跳均核对指纹并挂接弹窗规则库。</div>
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h3>探索过程 Bug 发现流</h3></div>
            <div class="card-body col" style="gap:8px">
              ${bugs.map((b) => `
                <div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px">
                  <div>
                    <div class="row" style="gap:6px">${badge(b.severity)} <b class="sm-text">${esc(b.title)}</b></div>
                    <div class="xs-text faint">${esc(b.stepDesc)} · ${esc(b.lastSeen)}</div>
                  </div>
                  <button class="btn sm ghost" data-act="open-bug" data-id="${b.id}">证据</button>
                </div>
              `).join("")}
            </div>
          </section>
        </div>
      </div>`;
  }

  function renderDraftsTab(drafts) {
    const cur = drafts.find((d) => d.id === S.state.ui.selectedDraftId) || drafts[0];
    if (cur) S.state.ui.selectedDraftId = cur.id;
    return `
      <div class="callout info">
        <div><b>宪章 P5 & 采纳门禁</b>：草稿的定位器与 <code>page_hint</code> 均由平台从探索录制时的真实控件树生成（非 LLM 自由输出）；<b>至少包含 1 个断言</b>的草稿才允许采纳为 <code>ACTIVE</code> 用例。</div>
      </div>
      <div class="grid-main-side">
        <div class="col" style="gap:10px">
          ${drafts.map((d) => `
            <article class="card clickable" style="cursor:pointer;border-color:${cur?.id === d.id ? "var(--brand)" : "var(--border)"}" data-act="pick-draft" data-id="${d.id}">
              <div class="card-body col" style="gap:6px">
                <div class="between">
                  <b>${esc(d.title)}</b>
                  ${d.status === "ADOPTED" ? badge("ACTIVE", "已采纳") : (d.asserts > 0 ? badge("PASSED", "可采纳 · " + d.asserts + "断言") : badge("FAILED", "缺断言 · 禁止采纳"))}
                </div>
                <div class="xs-text muted">来源路径：${esc(d.pathLabel)} · 共 ${d.steps.length} 步</div>
                ${d.trial ? `<div class="xs-text" style="color:var(--brand);font-weight:600">试运行：${esc(d.trial)}</div>` : ""}
              </div>
            </article>
          `).join("") || '<div class="callout">草稿池为空，请在「页面状态图」中选择路径生成草稿。</div>'}
        </div>

        ${cur ? `
          <section class="card">
            <div class="card-head">
              <h3>草稿预览与审核</h3>
              <div class="row" style="gap:6px">
                <button class="btn sm" data-act="add-draft-assert" data-id="${cur.id}">+ 补充断言</button>
                <button class="btn sm" data-act="trial-draft" data-id="${cur.id}">真机试运行</button>
                <button class="btn sm primary" data-act="adopt-draft" data-id="${cur.id}" ${cur.status === "ADOPTED" ? "disabled" : ""}>采纳为正式用例</button>
                <button class="btn sm danger" data-act="delete-draft" data-id="${cur.id}">删除</button>
              </div>
            </div>
            <div class="card-body col" style="gap:12px">
              <div class="row" style="overflow:auto;padding-bottom:6px;gap:10px;flex-wrap:nowrap">
                ${cur.steps.map((st, i) => `
                  <div class="col" style="align-items:center;min-width:130px">
                    ${window.MAT_PHONE.render(st.scene || "home", { size: "xs" })}
                    <span class="xs-text" style="font-weight:600;text-align:center">${i + 1}. ${esc(st.action)}</span>
                    <span class="xs-text faint" style="text-align:center">${esc(st.desc)}</span>
                  </div>
                `).join("")}
              </div>
              <div class="table-box">
                <table>
                  <thead><tr><th>步骤</th><th>真实控件定位器（平台提取）</th><th>page_hint</th></tr></thead>
                  <tbody>
                    ${cur.steps.map((st, i) => `
                      <tr>
                        <td><b>${i + 1}. ${esc(st.action)}</b> ${esc(st.desc)}</td>
                        <td><code class="xs-text mono">${esc(st.locator)}</code></td>
                        <td><code class="xs-text mono faint">${esc(st.pageHint)}</code></td>
                      </tr>
                    `).join("")}
                  </tbody>
                </table>
              </div>
            </div>
          </section>` : ""}
      </div>`;
  }

  function renderBugsPage() {
    const bugs = ofProj(S.state.db.bugs);
    const filtered = bugs.filter((b) => {
      const okS = S.state.ui.bugSeverity === "ALL" || b.severity === S.state.ui.bugSeverity;
      const okT = S.state.ui.bugType === "ALL" || b.type === S.state.ui.bugType;
      const okSt = S.state.ui.bugStatus === "ALL" || b.status === S.state.ui.bugStatus;
      return okS && okT && okSt;
    });
    const cur = filtered.find((b) => b.id === S.state.ui.selectedBugId) || filtered[0];
    if (cur) S.state.ui.selectedBugId = cur.id;

    return `
      <div class="page-head">
        <div>
          <h1>Bug 缺陷池</h1>
          <p class="sub">按「类型 + 页面指纹 + 归一化文本/堆栈首帧」自动去重合并；支持前 5 步连环证据与一键写入忽略规则</p>
        </div>
      </div>

      <div class="between">
        <div class="row">
          <div class="seg">
            ${[["ALL", "全部级别"], ["P0", "P0"], ["P1", "P1"], ["P2", "P2"]].map(([v, l]) => `<button class="${S.state.ui.bugSeverity === v ? "active" : ""}" data-act="bug-sev" data-value="${v}">${l}</button>`).join("")}
          </div>
          <select class="select" style="padding:5px 9px" data-act="bug-type">
            <option value="ALL">全部缺陷类型</option>
            ${["CRASH", "BLANK_SCREEN", "LONG_LOADING", "ERROR_TEXT", "AI_HEAL"].map((t) => `<option value="${t}" ${S.state.ui.bugType === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
        </div>
        <div class="seg">
          ${[["ALL", "全部状态"], ["PENDING", "待确认"], ["CONFIRMED", "已确认"], ["FALSE_POSITIVE", "误报"], ["CLOSED", "已关闭"]].map(([v, l]) => `<button class="${S.state.ui.bugStatus === v ? "active" : ""}" data-act="bug-stat" data-value="${v}">${l}</button>`).join("")}
        </div>
      </div>

      <div class="grid-main-side">
        <div class="table-box">
          <table>
            <thead><tr><th>级别</th><th>缺陷标题与指纹</th><th>类型</th><th>状态</th><th>复现次数</th><th>最近出现</th></tr></thead>
            <tbody>
              ${filtered.map((b) => `
                <tr class="clickable ${cur?.id === b.id ? "selected" : ""}" data-act="pick-bug" data-id="${b.id}">
                  <td>${badge(b.severity)}</td>
                  <td><b>${esc(b.title)}</b><div class="xs-text mono faint">${esc(b.fingerprint)}</div></td>
                  <td><span class="chip mono">${esc(b.type)}</span></td>
                  <td>${badge(b.status, b.status === "PENDING" ? "待确认" : undefined)}</td>
                  <td class="num"><b>× ${b.count}</b></td>
                  <td class="xs-text faint">${esc(b.lastSeen)}</td>
                </tr>
              `).join("") || '<tr><td colspan="6" style="text-align:center;padding:28px" class="muted">没有符合筛选条件的缺陷</td></tr>'}
            </tbody>
          </table>
        </div>

        ${cur ? `
          <section class="card">
            <div class="card-head">
              <h3>${badge(cur.severity)} 缺陷证据详情</h3>
              <button class="btn sm" data-act="jump-run" data-task="${cur.taskId}" data-run="${cur.runId || ""}">跳回对应任务步骤 →</button>
            </div>
            <div class="card-body col" style="gap:12px">
              <div>
                <b style="font-size:15px">${esc(cur.title)}</b>
                <div class="xs-text muted mt-8">设备：${esc(cur.device)} · 包版本：${esc(cur.app)} · 触发步骤：「${esc(cur.stepDesc)}」</div>
              </div>
              <div class="row" style="gap:6px">
                <button class="btn sm primary" data-act="bug-set-status" data-id="${cur.id}" data-val="CONFIRMED">确认缺陷</button>
                <button class="btn sm" data-act="bug-false-pos" data-id="${cur.id}" data-mode="once">误报（仅本次）</button>
                <button class="btn sm warn" data-act="bug-false-pos" data-id="${cur.id}" data-mode="rule">误报并加入忽略规则</button>
                <button class="btn sm ghost" data-act="bug-set-status" data-id="${cur.id}" data-val="CLOSED">关闭</button>
              </div>
              ${cur.ignoredRule ? '<div class="callout pass" style="padding:8px 10px">该指纹已写入项目「忽略规则」，后续执行将自动静默不再上报。</div>' : ""}
              <div>
                <div class="xs-text" style="font-weight:700;margin-bottom:6px">复现前序步骤截图证据链</div>
                <div class="row" style="overflow:auto;flex-wrap:nowrap;gap:8px;padding-bottom:4px">
                  ${(cur.evidenceScenes || [cur.scene]).map((sc, idx, arr) => `
                    <div class="col" style="align-items:center">
                      ${window.MAT_PHONE.render(sc, { size: "xs", bbox: idx === arr.length - 1 ? { x: 8, y: 26, w: 84, h: 42, tone: "danger" } : null })}
                      <span class="xs-text faint">${idx === arr.length - 1 ? "异常帧" : "前序 #" + (idx + 1)}</span>
                    </div>
                  `).join("")}
                </div>
              </div>
              <div>
                <div class="xs-text" style="font-weight:700;margin-bottom:6px">时间窗 logcat / 崩溃堆栈</div>
                <div class="terminal">${(cur.logs || []).map((l) => `<div class="line err">${esc(l)}</div>`).join("")}</div>
              </div>
              <div>
                <div class="xs-text" style="font-weight:700;margin-bottom:6px">同指纹合并出现记录（共 ${cur.count} 次）</div>
                <div class="col" style="gap:4px">
                  ${(cur.occurrences || []).map((o) => `<div class="xs-text muted">• ${esc(o.at)} · ${esc(o.task)} · ${esc(o.device)}</div>`).join("")}
                </div>
              </div>
            </div>
          </section>` : ""}
      </div>`;
  }

  function scoreRingSvg(score, risk) {
    const val = score == null ? 0 : score;
    const r = 42, c = 2 * Math.PI * r;
    const off = c * (1 - val / 100);
    const col = risk === "高" ? "#c81e1e" : risk === "中" ? "#b45309" : "#057a55";
    return `<svg width="110" height="110" viewBox="0 0 110 110">
      <circle cx="55" cy="55" r="${r}" fill="none" stroke="#e2e8f0" stroke-width="9"/>
      <circle cx="55" cy="55" r="${r}" fill="none" stroke="${col}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 55 55)"/>
      <text x="55" y="54" text-anchor="middle" font-size="24" font-weight="800" fill="${col}">${score == null ? "—" : score}</text>
      <text x="55" y="71" text-anchor="middle" font-size="10.5" fill="#64748b">质量评分</text>
    </svg>`;
  }

  function renderReportsPage() {
    if (S.state.route === "report" && S.state.routeId) S.state.ui.reportTaskId = S.state.routeId;
    const finTasks = ofProj(S.state.db.tasks).filter((t) => t.type === "REGRESSION" && (t.status === "FINISHED" || t.status === "CANCELLED"));
    const task = finTasks.find((t) => t.id === S.state.ui.reportTaskId) || finTasks[0];
    if (task) S.state.ui.reportTaskId = task.id;
    const channels = ofProj(S.state.db.channels);

    const head = `
      <div class="page-head">
        <div>
          <h1>质量报告与推送</h1>
          <p class="sub">回归任务结束自动冻结首版快照；人工复核自愈或修改缺陷后，可手动生成新版本报告（保留历史快照）</p>
        </div>
        ${task ? `<div class="actions">
          <button class="btn" data-act="export-report" data-kind="html">${ic("download")} 离线 HTML</button>
          <button class="btn" data-act="export-report" data-kind="md">${ic("download")} Markdown</button>
          <button class="btn primary" data-act="export-report" data-kind="json">${ic("download")} summary.json</button>
        </div>` : ""}
      </div>`;

    if (!task) return head + '<div class="callout">当前项目还没有已完成或已取消的回归任务报告（探索任务无质量评分报告）。</div>';
    const snaps = S.getReportSnapshots(task);
    const snapIdx = Math.min(S.state.ui.reportVersionIdx || 0, snaps.length - 1);
    const activeSnap = snaps[snapIdx];
    const st = activeSnap.stats;
    const liveSt = taskStats(task);
    const hasDrift = liveSt.score !== snaps[0].stats.score || liveSt.risk !== snaps[0].stats.risk || liveSt.healed !== snaps[0].stats.healed || liveSt.bugs !== snaps[0].stats.bugs;
    const runs = runsOf(task.id);
    const bugs = S.state.db.bugs.filter((b) => b.taskId === task.id);
    const prevTask = finTasks.find((t) => t.id !== task.id && t.suiteName === task.suiteName);
    const prevSt = prevTask ? S.getReportSnapshots(prevTask)[0].stats : null;

    const catMap = {};
    runs.forEach((r) => {
      const k = r.category || (r.status === "PASSED" ? "通过 (无异常)" : S.LABEL[r.status] || r.status);
      catMap[k] = (catMap[k] || 0) + 1;
    });

    return head + `
      <div class="between">
        <div class="row">
          <span class="xs-text faint">回归任务：</span>
          ${finTasks.map((t) => `<button class="btn sm ${t.id === task.id ? "primary" : ""}" data-act="pick-report-task" data-id="${t.id}">${esc(t.name)}</button>`).join("")}
        </div>
        <div class="row">
          <span class="xs-text faint">报告快照版本：</span>
          ${snaps.map((sn, i) => `<button class="btn sm ${i === snapIdx ? "primary" : ""}" data-act="pick-report-ver" data-idx="${i}">v${sn.version} (${esc(sn.createdAt)})</button>`).join("")}
          <button class="btn sm warn" data-act="regen-report" data-id="${task.id}">${ic("refresh")} 手动生成新版报告 (v${snaps.length + 1})</button>
        </div>
      </div>

      ${hasDrift ? `
        <div class="callout warn">
          <div><b>检测到任务复核/缺陷状态已更新</b> · 当前展示的是冻结快照 <b>v${activeSnap.version}</b>（质量分 ${st.score ?? "—"} / 风险 ${st.risk}）；最新实时状态为（质量分 <b>${liveSt.score ?? "—"}</b> / 风险 <b>${liveSt.risk}</b>）。为保留审计历史，不自动覆盖原报告。</div>
          <button class="btn sm primary" data-act="regen-report" data-id="${task.id}">立即生成 v${snaps.length + 1} 新报告</button>
        </div>` : ""}

      <div class="card">
        <div class="card-body row" style="gap:24px;align-items:center">
          ${scoreRingSvg(st.score, st.risk)}
          <div class="col" style="flex:1;gap:6px">
            <div class="row" style="gap:10px">
              <h2 style="font-size:18px">${esc(task.name)}</h2>
              <span class="badge brand nodot">快照 v${activeSnap.version} · ${esc(activeSnap.note)}</span>
              ${badge(st.risk === "高" ? "FAILED" : st.risk === "中" ? "HEALED_PASS" : "PASSED", "发版风险：" + st.risk)}
              ${task.aiCalls === 0 ? '<span class="badge pass nodot">LLM 0 次</span>' : `<span class="badge brand nodot">AI 成本 ¥${task.cost.toFixed(2)}</span>`}
            </div>
            <div class="sm-text muted">判定依据：${esc(st.riskReasons.join("；"))}</div>
            <div class="row mt-8" style="gap:16px">
              <span class="sm-text">有效通过率：<b>${st.rate == null ? "无有效结果" : Math.round(st.rate * 100) + "%"}</b></span>
              <span class="sm-text">通过 <b>${st.passed}</b> / 自愈 <b>${st.healed}</b> / 失败 <b>${st.failed}</b> / 阻塞 <b>${st.blocked}</b></span>
              <span class="sm-text">对比上次（${prevTask ? esc(prevTask.name) : "无"}）：<b>${prevSt ? `失败 ${st.failed - prevSt.failed >= 0 ? "+" : ""}${st.failed - prevSt.failed}，质量分 ${st.score != null && prevSt.score != null ? (st.score - prevSt.score >= 0 ? "+" : "") + (st.score - prevSt.score) : "—"}` : "首次基线"}</b></span>
            </div>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <section class="card">
          <div class="card-head"><h3>归因分布</h3></div>
          <div class="card-body col" style="gap:8px">
            ${Object.entries(catMap).map(([k, v]) => `
              <div>
                <div class="between xs-text"><span>${esc(k)}</span><b class="num">${v} 条 (${Math.round((v / Math.max(1, runs.length)) * 100)}%)</b></div>
                <div class="progress mt-8"><i style="width:${Math.round((v / Math.max(1, runs.length)) * 100)}%;background:${k === "PRODUCT_BUG" ? "var(--fail)" : k.includes("通过") ? "var(--pass)" : "var(--healed)"}"></i></div>
              </div>
            `).join("")}
          </div>
        </section>

        <section class="card">
          <div class="card-head"><h3>本次缺陷清单 (${bugs.length})</h3></div>
          <div class="card-body col" style="gap:8px">
            ${bugs.map((b) => `<div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px">
              <div class="row" style="gap:6px">${badge(b.severity)} <span class="sm-text">${esc(b.title)}</span></div>
              <button class="btn sm ghost" data-act="open-bug" data-id="${b.id}">×${b.count} 证据</button>
            </div>`).join("") || '<div class="muted sm-text">本次任务未发现缺陷。</div>'}
          </div>
        </section>
      </div>

      <section class="card">
        <div class="card-head">
          <h3>推送渠道与失败重试日志（10s / 30s / 90s）</h3>
          <span class="xs-text mono faint">Webhook Header: X-MATPlatform-Signature: sha256=&lt;HMAC&gt;</span>
        </div>
        <div class="card-body col" style="gap:12px">
          ${channels.map((ch) => `
            <div style="border:1px solid var(--border);border-radius:10px;padding:12px">
              <div class="between">
                <div class="row" style="gap:8px">
                  <b>${esc(ch.type)}</b>
                  <code class="xs-text mono muted">${esc(ch.target)}</code>
                  ${ch.triggers.map((tr) => `<span class="chip">${esc(tr)}</span>`).join("")}
                  ${ch.lastStatus === "OK" ? badge("PASSED", "推送正常") : badge("FAILED", "重试 3 次失败")}
                </div>
                <button class="btn sm" data-act="resend-channel" data-id="${ch.id}">手动重发</button>
              </div>
              <div class="col mt-8" style="gap:3px">
                ${(ch.logs || []).map((lg) => `<div class="xs-text muted">• [${esc(lg.at)}] <b>${esc(lg.status)}</b> — ${esc(lg.detail)}</div>`).join("")}
              </div>
            </div>
          `).join("")}
        </div>
      </section>`;
  }

  function renderModelsPage() {
    const set = S.getSettings();
    const models = S.state.db.models; // Q1: 全平台共享模型供应商
    const devices = S.state.db.devices; // Q1: 全平台共享物理设备池
    const logs = S.state.db.callLogs.filter((l) => l.projectId === S.state.projectId && (S.state.ui.logAgentFilter === "ALL" || l.agent === S.state.ui.logAgentFilter));
    const totalCost = logs.reduce((a, b) => a + b.cost, 0);
    const totalTok = logs.reduce((a, b) => a + b.inTok + b.outTok, 0);
    const modelName = (id) => (S.state.db.models.find((m) => m.id === id)?.name || id);

    return `
      <div class="page-head">
        <div>
          <h1>AI 模型与调用成本 <span class="badge brand nodot" style="vertical-align:middle">全平台共享模型池</span></h1>
          <p class="sub">首选云端视觉大模型（DeepSeek 4.1 Flash / HY 4 Flash），同时保留本地私有部署备选；新模型须通过坐标校准后启用</p>
        </div>
        <div class="actions">
          ${set.localOnly ? '<span class="badge warn nodot">当前项目已开启：仅允许本地模型</span>' : ""}
          <button class="btn primary" data-act="open-new-model">${ic("plus")} 接入新供应商</button>
        </div>
      </div>

      <div class="grid-cards">
        ${models.map((m) => {
          const blocked = set.localOnly && !m.isLocal;
          return `<article class="card">
            <div class="card-body col" style="gap:8px">
              <div class="between">
                <b>${esc(m.name)}</b>
                ${blocked ? badge("FAILED", "已被本地策略拦截") : badge(m.ok ? "ONLINE" : "ERROR", m.ok ? `连通 ${m.latencyMs}ms` : "不可达")}
              </div>
              <div class="xs-text mono muted">${esc(m.model)} · ${esc(m.base)}</div>
              <div class="row" style="gap:6px">
                <span class="chip">坐标模式：${esc(m.coordMode)}</span>
                <span class="chip">${m.isLocal ? "本地内网" : "云端 API"}</span>
                <span class="chip">¥${m.inPrice} / ¥${m.outPrice} (1k)</span>
              </div>
              <div class="between mt-8">
                <span class="xs-text faint">API Key: sk-••••••••</span>
                <button class="btn sm" data-act="test-model" data-id="${m.id}" ${blocked ? "disabled" : ""}>连通性测试</button>
              </div>
            </div>
          </article>`;
        }).join("")}
      </div>

      <section class="card">
        <div class="card-head">
          <h3>四 Agent 路由与自动故障切换</h3>
          ${S.state.ui.modelFailover ? '<span class="badge warn nodot">已自动切换至备用模型（主模型超时/5xx）</span>' : '<span class="xs-text faint">主模型失败自动切备用</span>'}
        </div>
        <div style="overflow:auto">
          <table>
            <thead><tr><th>Agent</th><th>职责边界</th><th>主模型</th><th>备用模型</th><th>温度</th><th>Max Token</th><th>当前实际生效</th></tr></thead>
            <tbody>
              ${S.state.db.agentRoutes.map((r, i) => {
                const effId = S.state.ui.modelFailover || (set.localOnly && !S.state.db.models.find((m) => m.id === r.primaryId)?.isLocal) ? r.backupId : r.primaryId;
                return `<tr>
                  <td><b>${esc(r.agent)}</b></td>
                  <td class="xs-text muted">${esc(r.role)}</td>
                  <td><select class="select" style="padding:4px 6px;font-size:12px" data-route-edit="${i}" data-key="primaryId">${models.map((m) => `<option value="${m.id}" ${r.primaryId === m.id ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></td>
                  <td><select class="select" style="padding:4px 6px;font-size:12px" data-route-edit="${i}" data-key="backupId">${models.map((m) => `<option value="${m.id}" ${r.backupId === m.id ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></td>
                  <td class="mono">${r.temp}</td>
                  <td class="mono">${r.maxTokens}</td>
                  <td>${badge("ONLINE", modelName(effId))}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </section>

      <div class="grid-main-side">
        <section class="card">
          <div class="card-head">
            <h3>坐标可视化校准台 (FR-F10-04)</h3>
            <span class="badge brand nodot">已验证 ${S.state.ui.coordHistory} / 5 次</span>
          </div>
          <div class="card-body grid-2" style="align-items:center">
            <form class="col" data-act="run-coord-test">
              <label class="field"><span>采样设备当前截图</span>
                <select class="select" data-bind="ui.coordDeviceId">${devices.map((d) => `<option value="${d.id}" ${S.state.ui.coordDeviceId === d.id ? "selected" : ""}>${esc(d.model)} (${esc(d.resolution)})</option>`).join("")}</select>
              </label>
              <label class="field"><span>测试模型与 coord_mode</span>
                <select class="select" data-bind="ui.coordModelId">${models.map((m) => `<option value="${m.id}" ${S.state.ui.coordModelId === m.id ? "selected" : ""}>${esc(m.name)} (${esc(m.coordMode)})</option>`).join("")}</select>
              </label>
              <label class="field"><span>目标自然语言描述</span>
                <input class="input" data-bind="ui.coordQuery" value="${esc(S.state.ui.coordQuery)}" placeholder="例如：搜索框 / 底部我的 / 第一条商品 / 确认支付" />
              </label>
              <button class="btn primary" type="submit">调用模型并在截图上画框</button>
              ${S.state.ui.coordResult ? `<div class="callout pass mt-8"><div class="xs-text">换算原图坐标：<b>(${S.state.ui.coordResult.px}, ${S.state.ui.coordResult.py})</b> · 模式 <code>${esc(S.state.ui.coordResult.mode)}</code></div></div>` : ""}
            </form>
            <div style="display:flex;justify-content:center">
              ${window.MAT_PHONE.render("home", {
                size: "sm",
                showSom: true,
                tap: S.state.ui.coordResult ? { x: S.state.ui.coordResult.x, y: S.state.ui.coordResult.y } : null,
                bbox: S.state.ui.coordResult ? S.state.ui.coordResult.bbox : null
              })}
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h3>调用明细与成本统计</h3>
            <select class="select" style="padding:4px 8px;font-size:12px" data-act="log-agent-filter">
              <option value="ALL">全部 Agent</option>
              ${["Explorer", "Code & Healing", "Smart Verifier", "Diagnostician"].map((a) => `<option value="${a}" ${S.state.ui.logAgentFilter === a ? "selected" : ""}>${a}</option>`).join("")}
            </select>
          </div>
          <div class="card-body" style="padding:12px 16px;border-bottom:1px solid var(--border-subtle);background:var(--bg-subtle)">
            <div class="between sm-text">
              <span>筛选记录：<b>${logs.length} 次</b></span>
              <span>总 Token：<b class="num">${totalTok.toLocaleString()}</b></span>
              <span>总费用：<b class="num" style="color:var(--brand)">¥${totalCost.toFixed(3)}</b></span>
            </div>
          </div>
          <div style="overflow:auto">
            <table>
              <thead><tr><th>时间 / 任务</th><th>Agent</th><th>模型</th><th>Token</th><th>费用</th></tr></thead>
              <tbody>
                ${logs.map((l) => `<tr>
                  <td><div class="xs-text faint">${esc(l.at)}</div><b class="xs-text">${esc(l.taskName)}</b></td>
                  <td class="xs-text">${esc(l.agent)}</td>
                  <td class="xs-text mono">${esc(l.model)}</td>
                  <td class="xs-text num">${l.inTok}+${l.outTok}</td>
                  <td class="xs-text num">¥${l.cost.toFixed(3)}</td>
                </tr>`).join("") || '<tr><td colspan="5" class="muted">无调用记录</td></tr>'}
              </tbody>
            </table>
          </div>
        </section>
      </div>`;
  }

  function renderSettingsPage() {
    const tab = S.state.ui.settingsTab;
    const set = S.getSettings();
    const head = `
      <div class="page-head">
        <div>
          <h1>平台设置与 CI 接入</h1>
          <p class="sub">项目级 AI 策略、安全护栏、CI 流水线令牌与分层存储保留规则</p>
        </div>
      </div>
      <div class="tabs-bar">
        <button class="tab-btn ${tab === "policy" ? "active" : ""}" data-act="settings-tab" data-value="policy">项目策略与护栏</button>
        <button class="tab-btn ${tab === "ci" ? "active" : ""}" data-act="settings-tab" data-value="ci">CI 接口与令牌</button>
        <button class="tab-btn ${tab === "retention" ? "active" : ""}" data-act="settings-tab" data-value="retention">产物分层与清理</button>
        <button class="tab-btn ${tab === "projects" ? "active" : ""}" data-act="settings-tab" data-value="projects">项目管理</button>
      </div>`;

    if (tab === "ci") return head + renderCiTab();
    if (tab === "retention") return head + renderRetentionTab(set);
    if (tab === "projects") return head + renderProjectsTab();

    return head + `
      <div class="grid-2">
        <section class="card">
          <div class="card-head"><h3>AI 开关与算法阈值（实时生效）</h3></div>
          <div class="card-body col" style="gap:10px">
            <label class="check-row"><input type="checkbox" data-setting-flag="heal" ${set.heal ? "checked" : ""} /> <b>启用 Tier 5 自愈</b>（关闭后定位失败直接判 FAILED）</label>
            <label class="check-row"><input type="checkbox" data-setting-flag="l2" ${set.l2 ? "checked" : ""} /> <b>启用 L2 异常二次确认与未知弹窗处理</b></label>
            <label class="check-row"><input type="checkbox" data-setting-flag="patrol" ${set.patrol ? "checked" : ""} /> <b>启用关键页面首次视觉巡检</b></label>
            <label class="check-row"><input type="checkbox" data-setting-flag="localOnly" ${set.localOnly ? "checked" : ""} /> <b>仅允许本地模型</b>（自动禁用云端供应商）</label>
            <div class="field-row mt-8">
              <label class="field"><span>单任务 AI 调用上限</span><input class="input num" type="number" data-setting-num="aiCap" value="${set.aiCap}" /></label>
              <label class="field"><span>页面指纹汉明距离上限</span><input class="input num" type="number" data-setting-num="fingerprintDist" value="${set.fingerprintDist}" /></label>
            </div>
            <div class="field-row">
              <label class="field"><span>Tier 5 自愈最低置信度</span><input class="input num" type="number" step="0.01" data-setting-num="healMin" value="${set.healMin}" /></label>
              <label class="field"><span>AI_ASSERT 最低置信度</span><input class="input num" type="number" step="0.01" data-setting-num="assertMin" value="${set.assertMin}" /></label>
            </div>
          </div>
        </section>

        <div class="col" style="gap:14px">
          <section class="card">
            <div class="card-head"><h3>高危操作护栏 (6.8 · 同时约束探索与自愈)</h3></div>
            <div class="card-body col" style="gap:10px">
              <div class="row">${set.highRiskWords.map((w, i) => `<span class="chip">${esc(w)} <button data-act="del-rule-word" data-list="highRiskWords" data-i="${i}">×</button></span>`).join("")}</div>
              <form class="row" data-act="add-rule-word" data-list="highRiskWords"><input class="input" name="val" placeholder="新增高危词（如：解绑银行卡）" style="flex:1" /><button class="btn sm" type="submit">添加</button></form>
              <div class="xs-text faint">说明：回归脚本里人工明确编写的 TAP 不受此表拦截，避免「退出登录」用例本身无法执行。</div>
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h3>弹窗规则库 (6.7 · 优先于 L2)</h3></div>
            <div class="card-body col" style="gap:10px">
              <div class="row">${set.popupRules.map((w, i) => `<span class="chip">${esc(w)} <button data-act="del-rule-word" data-list="popupRules" data-i="${i}">×</button></span>`).join("")}</div>
              <form class="row" data-act="add-rule-word" data-list="popupRules"><input class="input" name="val" placeholder="新增弹窗关闭词" style="flex:1" /><button class="btn sm" type="submit">添加</button></form>
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h3>异常文本规则 & 已配置忽略规则 (${set.ignoreRules.length})</h3></div>
            <div class="card-body col" style="gap:8px">
              <div class="row">${set.errorTextRules.map((w, i) => `<span class="chip">${esc(w)} <button data-act="del-rule-word" data-list="errorTextRules" data-i="${i}">×</button></span>`).join("")}</div>
              ${set.ignoreRules.map((ig) => `<div class="between xs-text" style="padding:6px 8px;background:var(--bg-subtle);border-radius:6px"><span>忽略 <b>${esc(ig.type)}</b> · <code>${esc(ig.pattern)}</code> (${esc(ig.page)})</span><button class="btn sm ghost" data-act="del-ignore" data-id="${ig.id}">移除</button></div>`).join("") || '<div class="xs-text faint">暂无误报忽略规则</div>'}
            </div>
          </section>
        </div>
      </div>`;
  }

  function renderCiTab() {
    const tokens = ofProj(S.state.db.ciTokens);
    const suites = ofProj(S.state.db.suites);
    const lang = S.state.ui.ciScriptLang;
    const psScript = `$headers = @{ "X-API-Token" = "mat_live_xxxx" }
$body = @{ app_id="${S.state.ui.ciPackage}"; suite_id="${S.state.ui.ciSuiteId}"; device_tag="${S.state.ui.ciDeviceTag}"; wait=${S.state.ui.ciWait ? "$true" : "$false"} } | ConvertTo-Json
$res = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/ci/trigger" -Headers $headers -ContentType "application/json" -Body $body
while ($res.status -eq "RUNNING" -or $res.status -eq "PENDING") {
  Start-Sleep -Seconds 5
  $res = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/ci/tasks/$($res.task_id)" -Headers $headers
}
$res | ConvertTo-Json -Depth 5`;

    const bashScript = `TASK_ID=$(curl -sS -X POST "http://127.0.0.1:8000/api/v1/ci/trigger" \\
  -H "X-API-Token: mat_live_xxxx" -H "Content-Type: application/json" \\
  -d '{"app_id":"${S.state.ui.ciPackage}","suite_id":"${S.state.ui.ciSuiteId}","device_tag":"${S.state.ui.ciDeviceTag}","wait":false}' | jq -r .task_id)
while true; do
  RES=$(curl -sS -H "X-API-Token: mat_live_xxxx" "http://127.0.0.1:8000/api/v1/ci/tasks/$TASK_ID")
  STATUS=$(echo "$RES" | jq -r .status)
  [ "$STATUS" != "RUNNING" ] && [ "$STATUS" != "PENDING" ] && echo "$RES" && break
  sleep 5
done`;

    const activeScript = lang === "ps" ? psScript : bashScript;

    return `
      <div class="grid-2">
        <div class="col" style="gap:14px">
          <section class="card">
            <div class="card-head">
              <h3>项目 API Token</h3>
              <button class="btn sm primary" data-act="issue-ci-token">${ic("plus")} 签发新令牌</button>
            </div>
            <div class="card-body col" style="gap:8px">
              ${tokens.map((t) => `<div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px">
                <div><b>${esc(t.name)}</b> <code class="xs-text mono">${t.revoked ? "已吊销" : esc(t.preview) + "••••"}</code><div class="xs-text faint">创建于 ${esc(t.created)} · 最近使用 ${esc(t.lastUsed)}</div></div>
                <button class="btn sm danger" data-act="revoke-ci-token" data-id="${t.id}" ${t.revoked ? "disabled" : ""}>${t.revoked ? "已吊销" : "吊销"}</button>
              </div>`).join("")}
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h3>POST /api/v1/ci/trigger 在线联调</h3></div>
            <div class="card-body col" style="gap:10px">
              <div class="field-row">
                <label class="field" style="margin:0"><span>包名 app_id</span><input class="input mono" data-bind="ui.ciPackage" value="${esc(S.state.ui.ciPackage)}" /></label>
                <label class="field" style="margin:0"><span>套件 suite_id</span><select class="select" data-bind="ui.ciSuiteId">${suites.map((su) => `<option value="${su.id}" ${S.state.ui.ciSuiteId === su.id ? "selected" : ""}>${esc(su.name)}</option>`).join("")}</select></label>
              </div>
              <div class="field-row">
                <label class="field" style="margin:0"><span>设备标签</span><input class="input" data-bind="ui.ciDeviceTag" value="${esc(S.state.ui.ciDeviceTag)}" /></label>
                <label class="field" style="margin:0"><span>callback_url</span><input class="input mono" data-bind="ui.ciCallback" value="${esc(S.state.ui.ciCallback)}" /></label>
              </div>
              <label class="check-row"><input type="checkbox" data-bind="ui.ciWait" ${S.state.ui.ciWait ? "checked" : ""} /> 启用 <code>wait=true</code>（服务端最多阻塞 55 秒，未结束返回 HTTP 202 + task_id）</label>
              <div class="row">
                <button class="btn primary" data-act="ci-run-trigger">发送触发请求</button>
                <button class="btn" data-act="ci-run-poll" ${S.state.ui.ciTaskId ? "" : "disabled"}>轮询 GET /ci/tasks/{id}</button>
              </div>
              <div class="terminal">${esc(S.state.ui.ciResponse || "// 点击「发送触发请求」查看实时响应体")}</div>
            </div>
          </section>
        </div>

        <section class="card">
          <div class="card-head">
            <h3>标准轮询脚本示例（抗网关 60s 断连）</h3>
            <div class="row" style="gap:6px">
              <div class="seg">
                <button class="${lang === "ps" ? "active" : ""}" data-act="ci-lang" data-value="ps">PowerShell</button>
                <button class="${lang === "bash" ? "active" : ""}" data-act="ci-lang" data-value="bash">Bash</button>
              </div>
              <button class="btn sm" data-act="copy-ci-script">${ic("copy")} 复制脚本</button>
            </div>
          </div>
          <div class="card-body">
            <div class="terminal" id="ciScriptBox" style="max-height:420px">${esc(activeScript)}</div>
          </div>
        </section>
      </div>`;
  }

  function renderRetentionTab(set) {
    return `
      <section class="card" style="max-width:760px">
        <div class="card-head"><h3>Windows NTFS 分层保留与归档策略 (4.4 / FR-F15-04)</h3></div>
        <div class="card-body col" style="gap:12px">
          <div class="callout info">为防止 Windows 下百万零碎小文件拖慢磁盘扫描，单个 <code>case_run</code> 结束后所有控件树 XML 打包为单个归档文件，截图按结果分层清理。</div>
          <div class="field-row">
            <label class="field"><span>PASSED 通过用例步骤截图保留（天）</span><input class="input num" type="number" data-setting-num="passedDays" value="${set.passedDays}" /></label>
            <label class="field"><span>FAILED / HEALED_PASS / Bug 证据保留（天）</span><input class="input num" type="number" data-setting-num="issueDays" value="${set.issueDays}" /></label>
          </div>
          <div><button class="btn primary" data-act="run-cleanup">立即执行一次分层清理</button></div>
          ${S.state.ui.cleanupReport ? `<div class="callout pass">${esc(S.state.ui.cleanupReport)}</div>` : ""}
        </div>
      </section>`;
  }

  function renderProjectsTab() {
    const projs = S.state.db.projects;
    return `
      <div class="grid-main-side">
        <div class="table-box">
          <table>
            <thead><tr><th>项目名称</th><th>标识 ID</th><th>描述</th><th>创建日期</th><th>操作</th></tr></thead>
            <tbody>
              ${projs.map((p) => `<tr>
                <td><b>${esc(p.name)}</b> ${p.id === S.state.projectId ? '<span class="badge brand nodot">当前</span>' : ""}</td>
                <td class="mono">${esc(p.id)}</td>
                <td class="sm-text muted">${esc(p.desc || "—")}</td>
                <td class="xs-text faint">${esc(p.created)}</td>
                <td>
                  <div class="row" style="gap:4px">
                    <button class="btn sm" data-act="switch-project-btn" data-id="${p.id}">切换</button>
                    <button class="btn sm danger" data-act="delete-project" data-id="${p.id}" ${projs.length <= 1 ? "disabled" : ""}>删除</button>
                  </div>
                </td>
              </tr>`).join("")}
            </tbody>
          </table>
        </div>
        <form class="card" data-act="create-project">
          <div class="card-head"><h3>${ic("plus")} 新建项目</h3></div>
          <div class="card-body">
            <label class="field"><span>项目名称</span><input class="input" name="name" placeholder="例如：直播互动 App" required /></label>
            <label class="field"><span>项目简介</span><input class="input" name="desc" placeholder="简述被测范围与环境" /></label>
            <button class="btn primary" type="submit" style="width:100%">创建项目并初始化默认护栏</button>
          </div>
        </form>
      </div>`;
  }

  return { renderExplorePage, renderBugsPage, renderReportsPage, renderModelsPage, renderSettingsPage };
})();
