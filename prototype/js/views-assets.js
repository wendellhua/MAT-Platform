window.MAT_VIEWS_ASSETS = (function () {
  const S = window.MAT_STORE;
  const { esc, badge, ofProj, deviceById, caseById, runsOf, ACTIONS_META } = S;

  function latestDeviceScene(dev) {
    if (!dev.taskId) return "home";
    const runs = runsOf(dev.taskId).filter((r) => r.deviceId === dev.id && (r.steps || []).length);
    const last = runs[runs.length - 1];
    return last?.steps?.[last.steps.length - 1]?.sceneAfter || "result";
  }

  function renderDevices() {
    const plat = S.state.ui.devicePlatform;
    const workers = S.state.db.workers;
    const devices = S.state.db.devices; // Q1: 全平台共享物理设备池
    const allTags = ["ALL", ...Array.from(new Set(devices.flatMap((d) => d.tags || [])))];

    const platformTabs = [
      ["ANDROID", "Android（本轮支持）"],
      ["IOS", "iOS 真机（后续支持）"],
      ["HARMONY", "HarmonyOS NEXT（后续支持）"]
    ].map(([k, l]) => `<button class="tab-btn ${plat === k ? "active" : ""}" data-act="dev-platform" data-value="${k}">${l}</button>`).join("");

    const head = `
      <div class="page-head">
        <div>
          <h1>设备与远控中心 <span class="badge brand nodot" style="vertical-align:middle">全平台共享资源池</span></h1>
          <p class="sub">跨项目共享物理 Android 真机与模拟器；多项目任务通过独占租约锁按 FIFO 排队复用，30 秒失联自动释放</p>
        </div>
        <div class="actions">
          <button class="btn" data-act="open-wireless">${ic("plus")} 添加无线设备 (adb connect)</button>
        </div>
      </div>
      <div class="tabs-bar">${platformTabs}</div>`;

    if (plat !== "ANDROID") {
      return head + `
        <div class="card">
          <div class="card-body col" style="gap:10px;padding:28px">
            <h3>${plat === "IOS" ? "iOS 真机（go-ios + WDA / iPhone 镜像模式）" : "HarmonyOS NEXT（hmdriver2 + hdc）"}</h3>
            <p class="muted">遵循宪章 P10（范围纪律），本轮只交付 Windows + Android 完整闭环。驱动接口 <code>MobileDeviceDriver</code> 与数据库 <code>platform/driver_type</code> 字段已预留，扩展方案见 PRD 附录 A。</p>
          </div>
        </div>`;
    }

    const filtered = devices.filter((d) => {
      const okSt = S.state.ui.deviceStatus === "ALL" || d.status === S.state.ui.deviceStatus;
      const okTag = S.state.ui.deviceTag === "ALL" || (d.tags || []).includes(S.state.ui.deviceTag);
      return okSt && okTag;
    });

    const statusSeg = [
      ["ALL", "全部"], ["IDLE", "空闲"], ["BUSY", "任务占用"], ["DEBUGGING", "远控调试"], ["ERROR", "自检异常"], ["OFFLINE", "离线"]
    ].map(([v, l]) => `<button class="${S.state.ui.deviceStatus === v ? "active" : ""}" data-act="dev-status" data-value="${v}">${l}</button>`).join("");

    const workerStrip = `
      <div class="grid-2">
        ${workers.map((w) => `
          <div class="card">
            <div class="card-body between" style="padding:12px 16px">
              <div class="row" style="gap:10px">
                <span class="status-dot ${w.online ? "" : "off"}"></span>
                <div>
                  <div class="row" style="gap:6px"><b>Worker · ${esc(w.name)}</b> ${badge(w.online ? "ONLINE" : "OFFLINE")}</div>
                  <div class="xs-text faint">${esc(w.host)} · adb ${esc(w.adbVer)} · 视觉并发槽 ${esc(w.visionSlots)} · 心跳 ${esc(w.heartbeat)}</div>
                </div>
              </div>
              <button class="btn sm ${w.online ? "" : "primary"}" data-act="toggle-worker" data-id="${w.id}">${w.online ? "下线 Worker" : "恢复上线"}</button>
            </div>
          </div>
        `).join("")}
      </div>`;

    const cards = filtered.map((d) => `
      <article class="card">
        <div class="card-body col" style="gap:10px">
          <div class="between">
            <div>
              <div class="row" style="gap:6px"><b>${esc(d.model)}</b>${badge(d.status)}</div>
              <div class="xs-text mono faint" style="margin-top:2px">${esc(d.serial)}</div>
            </div>
            <div class="battery">
              <span class="battery-bar ${d.battery < 25 ? "low" : ""}"><i style="width:${d.battery}%"></i></span>
              <span class="num">${d.battery}%</span>
            </div>
          </div>
          <div class="row" style="gap:6px">
            <span class="chip">${esc(d.os)} (API ${d.api})</span>
            <span class="chip">${esc(d.resolution)}</span>
            <span class="chip mono">${esc(d.abi)}</span>
            ${(d.tags || []).map((t) => `<span class="chip" style="background:var(--brand-soft);color:var(--brand);border-color:var(--brand-border)">${esc(t)}</span>`).join("")}
          </div>
          <div class="xs-text muted">
            Worker：<b>${esc(d.workerName)}</b> · 输入法：${esc(d.currentIme)}
            ${d.taskName ? `<br>占用任务：<a href="#task/${d.taskId}" data-act="go" data-hash="task/${d.taskId}">${esc(d.taskName)}</a>（${esc(d.leaseExpires || "租约中")}）` : ""}
          </div>
          ${d.reason ? `<div class="callout danger" style="padding:7px 10px;font-size:12px">${esc(d.reason)}</div>` : ""}
          <div class="between" style="border-top:1px solid var(--border-subtle);padding-top:10px;margin-top:2px">
            <div class="row" style="gap:6px">
              ${d.status === "OFFLINE" || d.status === "ERROR"
                ? `<button class="btn sm" disabled>不可远控</button>`
                : `<button class="btn sm primary" data-act="open-remote" data-id="${d.id}">${d.status === "BUSY" ? "只读步骤流" : "进入远控"}</button>`}
              <button class="btn sm" data-act="dev-tool" data-id="${d.id}" data-tool="重新自检">重新自检</button>
            </div>
            <div class="row" style="gap:4px">
              <button class="btn sm ghost" data-act="dev-tool" data-id="${d.id}" data-tool="恢复默认输入法" title="恢复进入前的系统输入法">恢复键盘</button>
              ${d.status !== "OFFLINE" ? `<button class="btn sm ghost" data-act="dev-unplug" data-id="${d.id}" style="color:var(--fail)">断开连接</button>` : `<button class="btn sm" data-act="dev-replug" data-id="${d.id}">重新接入</button>`}
            </div>
          </div>
        </div>
      </article>`).join("");

    const remoteHtml = S.state.ui.remoteDeviceId ? renderRemoteWorkbench() : "";

    return head + workerStrip + `
      <div class="between">
        <div class="seg">${statusSeg}</div>
        <div class="row">
          <span class="xs-text faint">按标签筛选：</span>
          <select class="select" style="padding:5px 9px" data-act="dev-tag">
            ${allTags.map((t) => `<option value="${t}" ${S.state.ui.deviceTag === t ? "selected" : ""}>${t === "ALL" ? "全部标签" : t}</option>`).join("")}
          </select>
        </div>
      </div>
      ${remoteHtml}
      <div class="grid-cards">${cards || '<div class="callout">没有符合当前筛选条件的设备。</div>'}</div>`;
  }

  function renderRemoteWorkbench() {
    const dev = deviceById(S.state.ui.remoteDeviceId);
    if (!dev) return "";
    const ro = S.state.ui.remoteReadonly;
    const rTab = S.state.ui.remoteTab;
    const scene = ro ? latestDeviceScene(dev) : "home";
    const taps = ro ? [{ x: 46, y: 17 }] : S.state.ui.remoteClicks;

    let rightPanel = "";
    if (rTab === "control") {
      rightPanel = `
        <div class="col" style="gap:12px">
          <div class="callout ${ro ? "warn" : "info"}">
            ${ro
              ? `<div><b>只读监视模式</b> · 设备正执行「${esc(dev.taskName)}」，画面实时同步最新步骤与点击标注，已禁止手动输入干扰。</div>`
              : `<div><b>租约已锁定 (DEBUGGING)</b> · 支持画面<b>鼠标点击</b>与<b>按住拖拽滑动</b>；关闭本面板或 5 分钟无操作将自动释放。</div>`}
          </div>
          <div class="row">
            <button class="btn sm" data-act="remote-key" data-key="BACK" ${ro ? "disabled" : ""}>◀ BACK</button>
            <button class="btn sm" data-act="remote-key" data-key="HOME" ${ro ? "disabled" : ""}>● HOME</button>
            <button class="btn sm" data-act="remote-key" data-key="RECENT" ${ro ? "disabled" : ""}>■ RECENT</button>
            <button class="btn sm" data-act="remote-clear-marks" ${ro ? "disabled" : ""}>清除轨迹</button>
          </div>
          <div class="row">
            <input class="input" style="flex:1" placeholder="输入文本并发送到当前焦点控件…" value="${esc(S.state.ui.remoteInputText)}" data-bind="ui.remoteInputText" ${ro ? "disabled" : ""} />
            <button class="btn primary" data-act="remote-send-text" ${ro ? "disabled" : ""}>发送文本</button>
          </div>
          <div class="xs-text muted">
            最近交互：${S.state.ui.remoteSwipe ? `拖拽滑动 (${S.state.ui.remoteSwipe.x1}%, ${S.state.ui.remoteSwipe.y1}%) → (${S.state.ui.remoteSwipe.x2}%, ${S.state.ui.remoteSwipe.y2}%)` : (taps.length ? `点击 (${taps[taps.length - 1].x}%, ${taps[taps.length - 1].y}%)，误差 ≤ 1%` : "直接在左侧手机画面点击或按住拖拽")}
          </div>
        </div>`;
    } else if (rTab === "toolbox") {
      const tools = [
        ["重连 adb / u2", "重置 socket 与 uiautomator 服务"],
        ["唤醒并滑动解锁", "点亮屏幕并执行标准上滑解锁"],
        ["停止被测 App", "am force-stop com.matplatform.demo"],
        ["清空 App 数据", "pm clear com.matplatform.demo"],
        ["授予运行时权限", "pm grant 相机/存储/通知权限"],
        ["恢复默认输入法", "退出 FastInputIME 切回系统键盘"],
        ["重新执行设备自检", "校验点击注入、分辨率与电量"]
      ];
      rightPanel = `
        <div class="col" style="gap:8px">
          ${tools.map(([name, desc]) => `
            <div class="between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px">
              <div><b class="sm-text">${name}</b><div class="xs-text faint">${desc}</div></div>
              <button class="btn sm" data-act="dev-tool" data-id="${dev.id}" data-tool="${name}">执行</button>
            </div>
          `).join("")}
        </div>`;
    } else {
      rightPanel = `
        <div class="col" style="gap:8px">
          <div class="between">
            <span class="xs-text muted">logcat -b main -b system -b crash（最近 200 行流式缓冲）</span>
            <button class="btn sm" data-act="dev-tool" data-id="${dev.id}" data-tool="刷新 logcat">刷新</button>
          </div>
          <div class="terminal" style="max-height:360px">
            ${(dev.logcat || []).map((l) => `<div class="line ${/denied|FATAL|Exception/i.test(l) ? "err" : /Popup|Warn/i.test(l) ? "warn" : ""}">${esc(l)}</div>`).join("") || '<div class="line">暂无日志输出</div>'}
          </div>
        </div>`;
    }

    return `
      <section class="card" style="border-color:var(--brand);box-shadow:var(--shadow-sm)">
        <div class="card-head" style="background:var(--brand-soft)">
          <h3>${ic("devices")} ${esc(dev.model)} · ${ro ? "任务执行只读监视" : "实时交互远控"} ${badge(dev.status)}</h3>
          <div class="row">
            <span class="xs-text muted">推流 4 fps · JPEG 60 · 租约 ${ro ? esc(dev.leaseExpires || "任务持有") : "自动续期中 (5min 超时)"}</span>
            <button class="btn sm" data-act="close-remote">释放并关闭</button>
          </div>
        </div>
        <div class="card-body grid-main-side">
          <div class="col" style="align-items:center;background:var(--bg-subtle);padding:16px;border-radius:12px;border:1px solid var(--border)">
            ${window.MAT_PHONE.render(scene, {
              interactive: !ro,
              taps,
              swipe: ro ? null : S.state.ui.remoteSwipe,
              screenAttr: ro ? "" : 'data-remote-canvas="1"'
            })}
            <span class="xs-text faint">${ro ? "点击标注来自当前执行步骤" : "提示：轻点发送 TAP，按住拖动发送 SWIPE"}</span>
          </div>
          <div class="col" style="gap:12px">
            <div class="seg">
              <button class="${rTab === "control" ? "active" : ""}" data-act="remote-tab" data-value="control">实时交互</button>
              <button class="${rTab === "toolbox" ? "active" : ""}" data-act="remote-tab" data-value="toolbox">维护工具箱</button>
              <button class="${rTab === "logcat" ? "active" : ""}" data-act="remote-tab" data-value="logcat">最近 200 行 logcat</button>
            </div>
            ${rightPanel}
          </div>
        </div>
      </section>`;
  }

  function renderApps() {
    const apps = ofProj(S.state.db.apps);
    const up = S.state.ui.uploadResult;
    const srcTab = S.state.ui.appSourceTab;

    return `
      <div class="page-head">
        <div>
          <h1>应用与安装包仓库</h1>
          <p class="sub">上传 APK（≤1GB）后独立子进程通过 <code>aapt2</code> / 二进制 XML 仅解析 Manifest 与图标，严禁在服务主进程加载 DEX</p>
        </div>
        <div class="actions">
          <button class="btn primary" data-act="trigger-apk-input">${ic("upload")} 上传 APK 安装包</button>
          <input type="file" id="apkUploadInput" accept=".apk" hidden />
        </div>
      </div>

      ${up ? `
        <div class="callout ${up.ok ? "pass" : "danger"}" style="flex-direction:column;gap:8px">
          <div class="between" style="width:100%">
            <b>${up.ok ? "APK Manifest 子进程解析成功" : "安装预检拦截：" + esc(up.code)}</b>
            <button class="btn sm ghost" data-act="clear-upload">关闭提示</button>
          </div>
          <div class="sm-text">${esc(up.message)}</div>
          ${up.ok ? `<div class="row xs-text">
            <span class="chip">耗时 ${up.parseMs}ms（无 DEX 加载）</span>
            <span class="chip mono">SHA256: ${esc(up.sha)}</span>
            <span class="chip">ABI: ${esc(up.abis.join(", "))}</span>
            <span class="chip">minSdk ${up.minSdk} / targetSdk ${up.targetSdk}</span>
          </div>` : ""}
        </div>` : ""}

      <div class="grid-main-side">
        <div class="col" style="gap:14px">
          ${apps.map((app) => `
            <section class="card">
              <div class="card-head">
                <div class="row" style="gap:10px">
                  <div style="width:36px;height:36px;border-radius:9px;background:${app.color};color:#fff;display:grid;place-items:center;font-weight:800">${esc(app.name.slice(0, 1))}</div>
                  <div>
                    <h3 style="margin:0">${esc(app.name)}</h3>
                    <div class="xs-text mono faint">${esc(app.appId)} · 共 ${app.versions.length} 个版本</div>
                  </div>
                </div>
                <button class="btn sm" data-act="open-wizard">用此应用建任务</button>
              </div>
              <div class="card-body col" style="gap:10px">
                ${app.versions.map((v) => `
                  <div style="border:1px solid var(--border);border-radius:10px;padding:12px">
                    <div class="between">
                      <div class="row" style="gap:8px">
                        <b>v${esc(v.version)}</b>
                        <span class="xs-text faint">code ${v.code} · ${esc(v.size)} · 解析 ${v.parseMs}ms</span>
                        <span class="chip mono">${esc(v.sha)}</span>
                      </div>
                      <div class="row" style="gap:6px">
                        ${(v.referencedBy || []).length ? `<button class="btn sm" data-act="show-ver-refs" data-refs="${esc(v.referencedBy.join("、"))}">被 ${v.referencedBy.length} 个任务引用</button>` : '<span class="xs-text faint">未被任务引用</span>'}
                        <button class="btn sm danger" data-act="delete-apk-ver" data-app="${app.id}" data-ver="${v.id}" ${(v.referencedBy || []).length ? "disabled" : ""}>删除</button>
                      </div>
                    </div>
                    <div class="xs-text muted mt-8">启动 Activity：<code class="mono">${esc(v.activity)}</code> · SDK：${v.minSdk}–${v.targetSdk} · 来源：${esc(v.source)}</div>
                    <div class="row mt-8" style="gap:6px">
                      ${v.abis.map((a) => `<span class="badge brand nodot mono">${esc(a)}</span>`).join("")}
                      ${v.perms.map((p) => `<span class="chip mono">${esc(p)}</span>`).join("")}
                    </div>
                  </div>
                `).join("")}
              </div>
            </section>
          `).join("")}
        </div>

        <div class="col" style="gap:14px">
          <section class="card">
            <div class="card-head"><h3>${ic("upload")} 上传与被测来源配置</h3></div>
            <div class="card-body col" style="gap:12px">
              <div class="seg">
                <button class="${srcTab === "UPLOAD" ? "active" : ""}" data-act="app-src-tab" data-value="UPLOAD">上传本地 APK</button>
                <button class="${srcTab === "URL" ? "active" : ""}" data-act="app-src-tab" data-value="URL">远程 URL 拉取</button>
                <button class="${srcTab === "INSTALLED" ? "active" : ""}" data-act="app-src-tab" data-value="INSTALLED">已安装应用</button>
              </div>
              ${srcTab === "UPLOAD" ? `
                <div class="dropzone" data-act="trigger-apk-input">
                  <div style="color:var(--brand);margin-bottom:6px">${ic("upload")}</div>
                  <b>点击选择 .apk 文件上传（≤ 1GB）</b>
                  <div class="xs-text faint mt-8">相同 SHA256 自动去重；文件名含 arm64-only / nosign / downgrade / conflict 等可测试对应错误映射</div>
                </div>` : ""}
              ${srcTab === "URL" ? `
                <form class="col" data-act="pull-apk-url">
                  <label class="field"><span>APK 下载地址</span><input class="input" name="url" placeholder="https://ci.internal/builds/demo-1.4.1.apk" required /></label>
                  <button class="btn primary" type="submit">下载并按 SHA256 缓存解析</button>
                </form>` : ""}
              ${srcTab === "INSTALLED" ? `
                <div class="col">
                  <label class="field"><span>包名 (Package ID)</span><input class="input mono" value="com.matplatform.demo" /></label>
                  <label class="field"><span>启动 Activity（可选）</span><input class="input mono" placeholder=".MainActivity" /></label>
                  <div class="xs-text faint">可在创建任务第 2 步直接选用「已安装应用」并配合「仅启动 / 清数据」策略。</div>
                </div>` : ""}
            </div>
          </section>

          <section class="card">
            <div class="card-head"><h3>安装失败中文诊断映射表 (FR-F04-06)</h3></div>
            <div style="overflow:auto">
              <table>
                <thead><tr><th>adb 错误码</th><th>中文原因提示</th></tr></thead>
                <tbody>
                  ${S.state.db.installErrors.map((e) => `<tr><td><code class="xs-text mono">${esc(e.code)}</code></td><td class="xs-text muted">${esc(e.cn)}</td></tr>`).join("")}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </div>`;
  }

  function renderAssetsPage() {
    const tab = S.state.ui.assetsTab;
    const cases = ofProj(S.state.db.cases);
    const suites = ofProj(S.state.db.suites);
    const datasets = ofProj(S.state.db.datasets);
    const accounts = ofProj(S.state.db.accounts);
    const envCreds = ofProj(S.state.db.envCredentials || []);

    const head = `
      <div class="page-head">
        <div>
          <h1>用例与测试资产</h1>
          <p class="sub">集中维护 MobileDSL v1 用例、有序套件、数据集、动态账号池及白名单/固定验证码凭证</p>
        </div>
        <div class="actions">
          ${tab === "cases" ? `<button class="btn" data-act="export-all-cases">${ic("download")} 导出项目 YAML</button><button class="btn primary" data-act="create-case">${ic("plus")} 新建用例</button>` : ""}
          ${tab === "accounts" ? `<button class="btn primary" data-act="open-new-account">${ic("plus")} 新增测试账号</button>` : ""}
        </div>
      </div>
      <div class="tabs-bar">
        <button class="tab-btn ${tab === "cases" ? "active" : ""}" data-act="assets-tab" data-value="cases">测试用例 <span class="tab-count">${cases.length}</span></button>
        <button class="tab-btn ${tab === "suites" ? "active" : ""}" data-act="assets-tab" data-value="suites">测试套件 <span class="tab-count">${suites.length}</span></button>
        <button class="tab-btn ${tab === "datasets" ? "active" : ""}" data-act="assets-tab" data-value="datasets">数据集 <span class="tab-count">${datasets.length}</span></button>
        <button class="tab-btn ${tab === "accounts" ? "active" : ""}" data-act="assets-tab" data-value="accounts">账号保险箱 <span class="tab-count">${accounts.length}</span></button>
        <button class="tab-btn ${tab === "envcreds" ? "active" : ""}" data-act="assets-tab" data-value="envcreds">白名单与固定验证码 <span class="tab-count">${envCreds.length}</span></button>
      </div>`;

    if (tab === "suites") return head + renderSuitesTab(suites, cases);
    if (tab === "datasets") return head + renderDatasetsTab(datasets, cases);
    if (tab === "accounts") return head + renderAccountsTab(accounts);
    if (tab === "envcreds") return head + renderEnvCredsTab(envCreds);

    const q = S.state.ui.caseSearch.trim().toLowerCase();
    const list = cases.filter((c) => !q || (c.key + c.title + (c.tags || []).join(" ")).toLowerCase().includes(q));
    return head + `
      <div class="between">
        <input class="input" id="caseSearchInput" style="width:280px" placeholder="按编号 / 标题 / 标签搜索用例…" value="${esc(S.state.ui.caseSearch)}" data-bind="ui.caseSearch" />
        <span class="xs-text faint">点击任意用例行进入双栏 IDE 编辑器</span>
      </div>
      <div class="table-box">
        <table>
          <thead><tr><th>用例编号</th><th>标题与步骤数</th><th>优先级</th><th>数据集</th><th>状态</th><th>版本</th><th>最近更新</th></tr></thead>
          <tbody>
            ${list.map((c) => {
              const ds = datasets.find((d) => d.id === c.datasetId);
              return `<tr class="clickable" data-act="go" data-hash="case/${c.id}">
                <td><b class="mono">${esc(c.key)}</b></td>
                <td><b>${esc(c.title)}</b><div class="xs-text faint">${c.steps.length} 步 · 标签：${(c.tags || []).join(", ") || "无"}</div></td>
                <td>${badge(c.priority === "P0" ? "FAILED" : c.priority === "P1" ? "HEALED_PASS" : "SKIPPED", c.priority)}</td>
                <td>${ds ? `<span class="badge brand nodot">${esc(ds.name)} (${ds.rows.length}行)</span>` : '<span class="faint">—</span>'}</td>
                <td>${badge(c.status)}</td>
                <td class="mono">v${c.version}</td>
                <td class="xs-text faint">${esc(c.updated)}</td>
              </tr>`;
            }).join("") || '<tr><td colspan="7" class="muted">没有匹配的用例</td></tr>'}
          </tbody>
        </table>
      </div>`;
  }

  function renderCaseEditor() {
    const c = caseById(S.state.routeId);
    if (!c || c.projectId !== S.state.projectId) {
      return `<div class="callout warn"><span>用例不存在。</span><button class="btn sm" data-act="go" data-hash="cases">返回用例列表</button></div>`;
    }
    if (S.state.ui.yamlCaseId !== c.id) {
      S.state.ui.yamlCaseId = c.id;
      S.state.ui.yamlText = S.caseToYaml(c);
      S.state.ui.yamlDirty = false;
      S.state.ui.yamlError = "";
    }
    const datasets = ofProj(S.state.db.datasets);
    const yamlLines = S.state.ui.yamlText.split("\n");
    const lineNums = yamlLines.map((_, i) => i + 1).join("\n");

    return `
      <div class="page-head">
        <div>
          <div class="row" style="gap:8px;margin-bottom:4px">
            <button class="btn sm ghost" data-act="go" data-hash="cases">← 用例列表</button>
            <code class="mono" style="font-weight:700">${esc(c.key)}</code>
            ${badge(c.status)}
            <span class="chip mono">v${c.version}</span>
          </div>
          <h1>${esc(c.title)}</h1>
        </div>
        <div class="actions">
          <button class="btn" data-act="open-picker">${ic("devices")} 设备控件树取点</button>
          <button class="btn" data-act="open-diff">${ic("clock")} 版本历史与 Diff (${c.versions.length})</button>
          <button class="btn" data-act="download-case-yaml">${ic("download")} 导出 YAML</button>
          <button class="btn primary" data-act="save-case-version">${ic("check")} 保存为 v${c.version + 1}</button>
        </div>
      </div>

      <div class="card">
        <div class="card-body row" style="gap:14px">
          <label class="field" style="margin:0;flex:1;min-width:200px"><span>用例标题</span><input class="input" value="${esc(c.title)}" data-case-meta="title" /></label>
          <label class="field" style="margin:0;width:110px"><span>优先级</span>
            <select class="select" data-case-meta="priority">${["P0", "P1", "P2", "P3"].map((p) => `<option ${c.priority === p ? "selected" : ""}>${p}</option>`).join("")}</select>
          </label>
          <label class="field" style="margin:0;width:120px"><span>生命周期状态</span>
            <select class="select" data-case-meta="status">${[["DRAFT", "草稿"], ["ACTIVE", "已启用"], ["ARCHIVED", "已归档"]].map(([k, l]) => `<option value="${k}" ${c.status === k ? "selected" : ""}>${l}</option>`).join("")}</select>
          </label>
          <label class="field" style="margin:0;width:200px"><span>数据驱动数据集</span>
            <select class="select" data-case-meta="datasetId">
              <option value="">不关联（单次运行）</option>
              ${datasets.map((d) => `<option value="${d.id}" ${c.datasetId === d.id ? "selected" : ""}>${esc(d.name)} (${d.rows.length} 行)</option>`).join("")}
            </select>
          </label>
        </div>
      </div>

      <div class="ide-split">
        <div>
          <div class="between" style="margin-bottom:10px">
            <span class="sm-text" style="font-weight:700">结构化步骤编辑器（权威数据源 · 支持拖拽或按钮排序）</span>
            <button class="btn sm primary" data-act="add-case-step">${ic("plus")} 添加步骤</button>
          </div>
          ${c.steps.map((s, idx) => {
            const meta = ACTIONS_META.find((m) => m.name === s.action) || ACTIONS_META[0];
            return `
            <div class="step-card" draggable="true" data-drag-step="${idx}">
              <div class="step-card-head">
                <span class="step-idx" title="拖动排序">${idx + 1}</span>
                <input class="input mono" style="width:74px;padding:4px 7px" value="${esc(s.id)}" data-step-edit="${idx}" data-key="id" />
                <select class="select" style="flex:1;padding:4px 8px" data-step-edit="${idx}" data-key="action">
                  ${ACTIONS_META.map((a) => `<option value="${a.name}" ${s.action === a.name ? "selected" : ""}>${esc(a.label)}</option>`).join("")}
                </select>
                <button class="btn sm ghost" data-act="move-case-step" data-idx="${idx}" data-dir="-1" ${idx === 0 ? "disabled" : ""}>↑</button>
                <button class="btn sm ghost" data-act="move-case-step" data-idx="${idx}" data-dir="1" ${idx === c.steps.length - 1 ? "disabled" : ""}>↓</button>
                <button class="btn sm danger" data-act="del-case-step" data-idx="${idx}">删</button>
              </div>
              <div class="field-row">
                <label class="field" style="margin-bottom:8px"><span>步骤语义说明 desc（AI 自愈核心输入）</span><input class="input" value="${esc(s.desc || "")}" data-step-edit="${idx}" data-key="desc" /></label>
                <div class="field-row" style="gap:8px">
                  <label class="field" style="margin-bottom:8px"><span>超时(ms)</span><input class="input num" type="number" value="${s.timeoutMs || 8000}" data-step-edit="${idx}" data-key="timeoutMs" /></label>
                  <label class="field" style="margin-bottom:8px"><span>失败策略</span>
                    <select class="select" data-step-edit="${idx}" data-key="onFail"><option value="stop" ${s.onFail !== "continue" ? "selected" : ""}>stop</option><option value="continue" ${s.onFail === "continue" ? "selected" : ""}>continue</option></select>
                  </label>
                </div>
              </div>
              ${(s.action === "INPUT_TEXT" || s.action === "OPEN_DEEPLINK" || s.action === "ASSERT_TEXT" || s.action === "HTTP_HOOK") ? `
                <label class="field" style="margin-bottom:8px"><span>${s.action === "OPEN_DEEPLINK" ? "DeepLink URI" : s.action === "HTTP_HOOK" ? "内网请求 URL" : "输入 / 期望文本（支持 {{var}} 与 {{account.x.password}}）"}</span>
                  <input class="input mono" value="${esc(s.text || "")}" data-step-edit="${idx}" data-key="text" />
                </label>` : ""}
              ${s.action === "AI_ASSERT" ? `
                <label class="field" style="margin-bottom:8px"><span>VLM 断言描述 Prompt（永不缓存，置信度 ≥ ${S.getSettings().assertMin} 通过）</span>
                  <input class="input" value="${esc(s.prompt || "")}" data-step-edit="${idx}" data-key="prompt" />
                </label>` : ""}
              ${s.action === "EXTRACT_TEXT" ? `
                <div class="field-row">
                  <label class="field" style="margin-bottom:8px"><span>保存变量名 save_as</span><input class="input mono" value="${esc(s.saveAs || "")}" data-step-edit="${idx}" data-key="saveAs" /></label>
                  <label class="field" style="margin-bottom:8px"><span>正则捕获 pattern</span><input class="input mono" value="${esc(s.pattern || "")}" data-step-edit="${idx}" data-key="pattern" /></label>
                </div>` : ""}
              ${s.action === "ASSERT_PAGE" ? `
                <label class="field" style="margin-bottom:8px"><span>预期 Activity</span><input class="input mono" value="${esc(s.activity || "")}" data-step-edit="${idx}" data-key="activity" /></label>` : ""}
              ${s.action === "CALL_CASE" ? `
                <label class="field" style="margin-bottom:8px"><span>引用子用例 case_ref（禁止循环，≤3 层）</span><input class="input mono" value="${esc(s.caseRef || "")}" data-step-edit="${idx}" data-key="caseRef" /></label>` : ""}
              ${meta.needsLoc ? `
                <div style="background:var(--bg-subtle);border:1px solid var(--border);border-radius:8px;padding:8px 10px">
                  <div class="between" style="margin-bottom:6px">
                    <span class="xs-text" style="font-weight:700;color:var(--ink-secondary)">五级定位器列表（按顺序尝试）</span>
                    <button class="btn sm ghost" data-act="add-locator" data-idx="${idx}">+ 添加后备定位器</button>
                  </div>
                  ${(s.locators || []).map((l, li) => `
                    <div class="row" style="gap:6px;margin-bottom:5px">
                      <select class="select" style="width:128px;padding:4px 6px;font-size:12px" data-loc-edit="${idx}" data-li="${li}" data-key="by">
                        ${["id", "text", "text_contains", "desc", "xpath", "ocr_text", "image", "point"].map((b) => `<option ${l.by === b ? "selected" : ""}>${b}</option>`).join("")}
                      </select>
                      <input class="input mono" style="flex:1;padding:4px 8px;font-size:12px" value="${esc(l.value)}" data-loc-edit="${idx}" data-li="${li}" data-key="value" />
                      <input class="input num" style="width:54px;padding:4px 6px;font-size:12px" placeholder="idx" value="${l.index ?? ""}" data-loc-edit="${idx}" data-li="${li}" data-key="index" title="多个匹配时的 index" />
                      <button class="btn sm ghost" data-act="del-locator" data-idx="${idx}" data-li="${li}">✕</button>
                    </div>
                  `).join("") || '<div class="xs-text faint">尚未配置定位器，可手动添加或点击顶部「设备控件树取点」。</div>'}
                </div>` : ""}
              ${s.pageHint?.activity ? `<div class="xs-text faint mt-8">平台写入 page_hint：<code class="mono">${esc(s.pageHint.activity)}</code> · simhash=<code class="mono">${esc(s.pageHint.simhash || "—")}</code></div>` : ""}
            </div>`;
          }).join("")}
        </div>

        <div class="code-editor-wrap">
          <div class="code-editor-head">
            <span class="mono">MobileDSL v1 · ${esc(c.key)}.yaml</span>
            <div class="row" style="gap:6px">
              <button class="btn sm" style="background:#1e293b;border-color:#334155;color:#e2e8f0" data-act="apply-yaml">应用合法 YAML 到表单</button>
            </div>
          </div>
          <div class="code-editor-body">
            <pre class="line-nums" id="yamlLineNums" style="margin:0">${lineNums}</pre>
            <textarea class="yaml-input" id="yamlEditor" spellcheck="false">${esc(S.state.ui.yamlText)}</textarea>
          </div>
          <div class="yaml-status ${S.state.ui.yamlError ? "error" : "ok"}" id="yamlStatus">
            <span>${esc(S.state.ui.yamlError || (S.state.ui.yamlDirty ? "YAML 已编辑且语法合法，点击「应用合法 YAML 到表单」或直接保存" : "Schema 校验通过 · 表单与源码同步"))}</span>
          </div>
        </div>
      </div>`;
  }

  function renderSuitesTab(suites, cases) {
    return `<div class="grid-2">
      ${suites.map((su) => `
        <section class="card">
          <div class="card-head">
            <h3>${esc(su.name)}</h3>
            <span class="chip">${su.caseIds.length} 条用例</span>
          </div>
          <div class="card-body col" style="gap:10px">
            <div class="field-row">
              <label class="field" style="margin:0"><span>前置用例 Setup（单设备仅执行 1 次）</span>
                <select class="select" data-act="suite-setup" data-id="${su.id}">
                  <option value="">无前置用例</option>
                  ${cases.map((c) => `<option value="${c.id}" ${su.setupCaseId === c.id ? "selected" : ""}>${esc(c.key)}</option>`).join("")}
                </select>
              </label>
              <label class="field" style="margin:0"><span>失败策略</span>
                <select class="select" data-act="suite-fail" data-id="${su.id}">
                  <option value="continue" ${su.failStrategy === "continue" ? "selected" : ""}>继续执行后续用例</option>
                  <option value="stop" ${su.failStrategy === "stop" ? "selected" : ""}>遇到失败立即停止</option>
                </select>
              </label>
            </div>
            <div class="col" style="gap:6px">
              ${su.caseIds.map((cid, idx) => {
                const c = caseById(cid);
                return `<div class="between" style="padding:7px 10px;border:1px solid var(--border);border-radius:8px">
                  <span><b>${idx + 1}.</b> <code class="mono">${esc(c?.key || cid)}</code> ${esc(c?.title || "")}</span>
                  <div class="row" style="gap:4px">
                    <button class="btn sm ghost" data-act="suite-move" data-id="${su.id}" data-idx="${idx}" data-dir="-1">↑</button>
                    <button class="btn sm ghost" data-act="suite-move" data-id="${su.id}" data-idx="${idx}" data-dir="1">↓</button>
                    <button class="btn sm ghost" data-act="suite-remove-case" data-id="${su.id}" data-idx="${idx}" style="color:var(--fail)">移除</button>
                  </div>
                </div>`;
              }).join("")}
            </div>
            <div class="row">
              <select class="select" id="addSuiteCase_${su.id}" style="flex:1">
                ${cases.filter((c) => !su.caseIds.includes(c.id)).map((c) => `<option value="${c.id}">${esc(c.key)} · ${esc(c.title)}</option>`).join("") || '<option value="">全部用例均已在套件中</option>'}
              </select>
              <button class="btn sm" data-act="suite-add-case" data-id="${su.id}">加入套件</button>
            </div>
          </div>
        </section>
      `).join("")}
    </div>`;
  }

  function renderDatasetsTab(datasets, cases) {
    return `<div class="grid-main-side">
      <div class="col" style="gap:14px">
        ${datasets.map((ds) => {
          const usedBy = cases.filter((c) => c.datasetId === ds.id);
          return `<section class="card">
            <div class="card-head">
              <h3>${esc(ds.name)}</h3>
              <span class="xs-text faint">${ds.rows.length} 行数据 · 已关联 ${usedBy.length} 条用例</span>
            </div>
            <div style="overflow:auto">
              <table>
                <thead><tr><th>#</th>${ds.columns.map((col) => `<th class="mono">{{${esc(col)}}}</th>`).join("")}</tr></thead>
                <tbody>${ds.rows.map((r, i) => `<tr><td class="faint">${i + 1}</td>${ds.columns.map((col) => `<td>${esc(r[col])}</td>`).join("")}</tr>`).join("")}</tbody>
              </table>
            </div>
          </section>`;
        }).join("") || '<div class="callout">暂无数据集。</div>'}
      </div>
      <form class="card" data-act="import-dataset">
        <div class="card-head"><h3>${ic("upload")} 导入 CSV 数据集</h3></div>
        <div class="card-body">
          <label class="field"><span>数据集名称</span><input class="input" name="name" placeholder="例如：促销搜索词集" required /></label>
          <label class="field"><span>CSV 内容（首行为变量列名）</span>
            <textarea class="textarea mono" name="csv" rows="6">keyword,expect_brand\n机械键盘,青轴\n显示器,4K</textarea>
          </label>
          <button class="btn primary" type="submit" style="width:100%">解析并保存数据集</button>
        </div>
      </form>
    </div>`;
  }

  function renderAccountsTab(accounts) {
    const poolTags = Array.from(new Set(accounts.flatMap((a) => a.tags || [])));
    return `
      <div class="callout info">
        <div><b>AES-256-GCM 密文保险箱 · 支持动态账号池领取</b>：既支持固定别名 <code>{{account.&lt;别名&gt;.password}}</code>，也支持多设备并发按标签池 <code>{{account_pool.&lt;标签&gt;.username}}</code> 动态领取任意空闲账号（自动加锁，结束后释放）。密码全程脱敏为 <code>******</code>。</div>
      </div>
      <div class="row">
        <span class="xs-text faint">当前可用动态标签池：</span>
        ${poolTags.map((tg) => {
          const idle = accounts.filter((a) => (a.tags || []).includes(tg) && !a.occupiedBy).length;
          const total = accounts.filter((a) => (a.tags || []).includes(tg)).length;
          return `<span class="badge ${idle > 0 ? "pass" : "warn"} nodot">池「${esc(tg)}」空闲 ${idle}/${total}</span>`;
        }).join("")}
      </div>
      <div class="table-box">
        <table>
          <thead><tr><th>别名 / 动态池引用</th><th>用户名</th><th>密码</th><th>扩展字段与标签池</th><th>占用锁状态</th><th>操作</th></tr></thead>
          <tbody>
            ${accounts.map((a) => `
              <tr>
                <td><code class="mono" style="font-weight:700">{{account.${esc(a.alias)}.*}}</code></td>
                <td>${esc(a.username)}</td>
                <td class="mono faint">******</td>
                <td><span class="xs-text muted">${esc(a.extra || "—")}</span> ${(a.tags || []).map((t) => `<span class="chip">${esc(t)}</span>`).join(" ")}</td>
                <td>${a.occupiedBy ? `${badge("BUSY", "占用中")} <span class="xs-text muted">${esc(a.occupiedBy)}</span>` : badge("IDLE", "空闲可动态领取")}</td>
                <td><button class="btn sm" data-act="toggle-account-lock" data-id="${a.id}">${a.occupiedBy ? "手动释放锁" : "模拟动态领取"}</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>`;
  }

  function renderEnvCredsTab(envCreds) {
    return `
      <div class="callout info">
        <div><b>测试环境白名单账号与固定验证码</b>：针对真实被测 App 的测试环境提供手动录入入口，创建「回归」或「探索」任务时可作为可选项直接绑定，避免登录验证码频繁阻塞自动化执行。</div>
      </div>
      <div class="grid-main-side">
        <div class="table-box">
          <table>
            <thead><tr><th>凭证名称</th><th>白名单账号</th><th>固定验证码</th><th>备注说明</th><th>操作</th></tr></thead>
            <tbody>
              ${envCreds.map((ec) => `
                <tr>
                  <td><b>${esc(ec.name)}</b></td>
                  <td class="mono">${esc(ec.whitelistAccount)}</td>
                  <td><span class="badge brand nodot mono">${esc(ec.fixedCaptcha || "免验证码")}</span></td>
                  <td class="xs-text muted">${esc(ec.note || "—")}</td>
                  <td><button class="btn sm danger" data-act="del-env-cred" data-id="${ec.id}">删除</button></td>
                </tr>
              `).join("") || '<tr><td colspan="5" class="muted">尚未录入白名单账号或固定验证码，可在右侧表单添加。</td></tr>'}
            </tbody>
          </table>
        </div>
        <form class="card" data-act="add-env-cred">
          <div class="card-head"><h3>${ic("plus")} 手动录入白名单 / 固定验证码</h3></div>
          <div class="card-body">
            <label class="field"><span>配置名称</span><input class="input" name="name" placeholder="例如：预发环境白名单账号" required /></label>
            <label class="field"><span>白名单测试账号（手机号 / 用户名）</span><input class="input mono" name="whitelistAccount" placeholder="13800001234" required /></label>
            <label class="field"><span>固定短信 / 登录验证码（可选）</span><input class="input mono" name="fixedCaptcha" placeholder="123456" /></label>
            <label class="field"><span>备注说明</span><input class="input" name="note" placeholder="说明适用环境或登录方式" /></label>
            <button class="btn primary" type="submit" style="width:100%">保存凭证（创建任务时可选）</button>
          </div>
        </form>
      </div>`;
  }

  return { renderDevices, renderApps, renderAssetsPage, renderCaseEditor };
})();
