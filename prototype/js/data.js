window.MAT_SEED = {
  projects: [
    { id: "demo", name: "MAT Demo 商城", desc: "电商核心链路回归与自动探索基准项目", created: "2026-11-20" },
    { id: "pay", name: "钱包与收银台", desc: "支付安全键盘、DeepLink 唤起与本地视觉模型验证", created: "2026-11-26" }
  ],
  settings: {
    demo: {
      heal: true,
      l2: true,
      patrol: false,
      localOnly: false,
      aiCap: 200,
      healMin: 0.80,
      assertMin: 0.70,
      fingerprintDist: 6,
      passedDays: 7,
      issueDays: 30,
      highRiskWords: ["注销", "删除账号", "确认支付", "立即支付", "免密支付", "退出登录", "清空", "恢复出厂"],
      popupRules: ["以后再说", "暂不更新", "跳过", "我知道了", "知道了", "关闭", "取消", "不再提示"],
      errorTextRules: ["系统繁忙", "网络异常", "网络错误", "服务器错误", "请稍后重试", "加载失败", "Something went wrong"],
      ignoreRules: [
        { id: "ig1", type: "ERROR_TEXT", pattern: "¥500", page: ".MainActivity", added: "11-28 14:10" }
      ]
    },
    pay: {
      heal: true,
      l2: false,
      patrol: true,
      localOnly: true,
      aiCap: 80,
      healMin: 0.85,
      assertMin: 0.75,
      fingerprintDist: 5,
      passedDays: 7,
      issueDays: 30,
      highRiskWords: ["确认支付", "立即支付", "免密支付", "解除绑定"],
      popupRules: ["我知道了", "稍后再说", "取消"],
      errorTextRules: ["支付失败", "风控拦截", "余额不足"],
      ignoreRules: []
    }
  },
  workers: [
    { id: "w1", name: "win-lab-01", host: "192.168.10.21 (Win11 x64)", version: "0.4.1", online: true, heartbeat: "2 秒前", visionSlots: "1 / 2", adbVer: "1.0.41 (35.0.2)", devicesCount: 4 },
    { id: "w2", name: "win-lab-02", host: "192.168.10.22 (Win11 x64)", version: "0.4.1", online: true, heartbeat: "4 秒前", visionSlots: "0 / 2", adbVer: "1.0.41 (35.0.2)", devicesCount: 1 }
  ],
  devices: [
    {
      id: "d1", projectId: "demo", model: "Pixel 6 (AVD)", serial: "emulator-5554",
      os: "Android 14", api: 34, resolution: "1080×2400", abi: "x86_64", battery: 100,
      status: "IDLE", homeStatus: "IDLE", reason: "", workerId: "w1", workerName: "win-lab-01",
      taskId: "", taskName: "", leaseOwner: "", leaseExpires: "",
      kind: "模拟器", tags: ["冒烟", "x86_64", "Demo"], currentIme: "Gboard",
      logcat: [
        "12-01 09:58:10.112  2411  2411 I ActivityTaskManager: START u0 {cmp=com.matplatform.demo/.MainActivity}",
        "12-01 09:58:10.420  2411  2411 I Choreographer: Frame rendered in 14ms",
        "12-01 09:58:11.005  1802  1820 D u2-agent: waitForIdleTimeout=100ms, hierarchy ready (380ms)"
      ]
    },
    {
      id: "d2", projectId: "demo", model: "Xiaomi 14", serial: "a1b2c3d4",
      os: "Android 15", api: 35, resolution: "1200×2670", abi: "arm64-v8a", battery: 68,
      status: "BUSY", homeStatus: "BUSY", reason: "", workerId: "w1", workerName: "win-lab-01",
      taskId: "t-run", taskName: "实时回归 · 搜索与广告弹窗", leaseOwner: "task:t-run", leaseExpires: "24s 后续期",
      kind: "真机", tags: ["真机", "arm64", "高刷"], currentIme: "FastInputIME",
      logcat: [
        "12-01 10:02:11.210  3912  3912 I PopupGuard: 命中规则库文案「以后再说」，点击关闭广告弹窗",
        "12-01 10:02:12.408  3912  3912 I Executor: s2 INPUT_TEXT 耳机 via FastInputIME (1.1s)"
      ]
    },
    {
      id: "d3", projectId: "demo", model: "MuMu 模拟器 12", serial: "127.0.0.1:7555",
      os: "Android 12", api: 31, resolution: "1080×1920", abi: "x86_64", battery: 100,
      status: "ERROR", homeStatus: "ERROR", reason: "点击注入被拦截：请开启「USB 调试（安全设置）」并重新自检",
      workerId: "w1", workerName: "win-lab-01", taskId: "", taskName: "", leaseOwner: "", leaseExpires: "",
      kind: "模拟器", tags: ["备选", "x86_64"], currentIme: "系统键盘",
      logcat: [
        "12-01 09:30:02.011   901   920 W InputManager: INJECT_EVENTS permission denied for shell"
      ]
    },
    {
      id: "d4", projectId: "demo", model: "Pixel Tablet", serial: "emulator-5556",
      os: "Android 14", api: 34, resolution: "1600×2560", abi: "x86_64", battery: 42,
      status: "OFFLINE", homeStatus: "OFFLINE", reason: "USB 线缆断开（adb 设备丢失）",
      workerId: "w1", workerName: "win-lab-01", taskId: "", taskName: "", leaseOwner: "", leaseExpires: "",
      kind: "平板", tags: ["大屏"], currentIme: "Gboard", logcat: []
    },
    {
      id: "d5", projectId: "pay", model: "Pixel 7 (Local VLM)", serial: "emulator-5558",
      os: "Android 14", api: 34, resolution: "1080×2400", abi: "x86_64", battery: 91,
      status: "IDLE", homeStatus: "IDLE", reason: "", workerId: "w2", workerName: "win-lab-02",
      taskId: "", taskName: "", leaseOwner: "", leaseExpires: "",
      kind: "模拟器", tags: ["支付", "内网"], currentIme: "Gboard", logcat: []
    }
  ],
  apps: [
    {
      id: "app-demo", projectId: "demo", name: "MAT Demo 商城", appId: "com.matplatform.demo", color: "#0d7a72",
      versions: [
        {
          id: "v14", version: "1.4.0", code: 14, sha: "9f3a81e04b7c21e", size: "38.4 MB", parseMs: 42,
          abis: ["arm64-v8a", "x86_64"], activity: "com.matplatform.demo.MainActivity",
          minSdk: 24, targetSdk: 34, uploaded: "11-30 18:40", source: "UPLOAD",
          perms: ["INTERNET", "CAMERA", "POST_NOTIFICATIONS", "ACCESS_NETWORK_STATE"],
          referencedBy: ["夜间回归 #128", "冒烟回归 · 零模型调用", "实时回归 · 搜索与广告弹窗"]
        },
        {
          id: "v13", version: "1.3.2", code: 13, sha: "11ab408c2f90de2", size: "36.1 MB", parseMs: 39,
          abis: ["arm64-v8a", "x86_64"], activity: "com.matplatform.demo.MainActivity",
          minSdk: 24, targetSdk: 34, uploaded: "11-26 11:15", source: "URL",
          perms: ["INTERNET", "ACCESS_NETWORK_STATE"],
          referencedBy: []
        }
      ]
    },
    {
      id: "app-pay", projectId: "pay", name: "钱包收银台", appId: "com.matplatform.pay", color: "#1d4ed8",
      versions: [
        {
          id: "pv1", version: "2.0.1", code: 201, sha: "77c091a5d2aa120", size: "52.8 MB", parseMs: 48,
          abis: ["arm64-v8a", "x86_64"], activity: "com.matplatform.pay.CashierActivity",
          minSdk: 26, targetSdk: 35, uploaded: "11-29 20:05", source: "UPLOAD",
          perms: ["INTERNET", "USE_BIOMETRIC"],
          referencedBy: []
        }
      ]
    }
  ],
  installErrors: [
    { code: "INSTALL_FAILED_UPDATE_INCOMPATIBLE", cn: "签名不一致，需先卸载旧包或改用「卸载后安装」策略" },
    { code: "INSTALL_FAILED_VERSION_DOWNGRADE", cn: "安装包版本低于设备当前版本（版本降级）" },
    { code: "INSTALL_FAILED_INSUFFICIENT_STORAGE", cn: "设备存储空间不足，请清理缓存后重试" },
    { code: "INSTALL_FAILED_USER_RESTRICTED", cn: "手机拒绝 USB 安装，请检查开发者选项「USB 安装」开关" },
    { code: "INSTALL_FAILED_NO_MATCHING_ABIS", cn: "CPU 架构不匹配（常见于 x86_64 模拟器安装仅含 arm64-v8a 的包）" },
    { code: "INSTALL_FAILED_TEST_ONLY", cn: "测试专用包（testOnly=true），需启用允许 test-only 安装" },
    { code: "INSTALL_PARSE_FAILED_NO_CERTIFICATES", cn: "APK 未签名或签名损坏" }
  ],
  datasets: [
    {
      id: "ds1", projectId: "demo", name: "高频商品搜索词",
      columns: ["keyword", "expect_brand"],
      rows: [
        { keyword: "耳机", expect_brand: "头戴耳机" },
        { keyword: "手机壳", expect_brand: "磁吸手机壳" },
        { keyword: "充电器", expect_brand: "氮化镓快充" }
      ]
    },
    {
      id: "ds2", projectId: "pay", name: "收银台测试金额",
      columns: ["order_id", "amount"],
      rows: [
        { order_id: "ORD-1001", amount: "89.00" },
        { order_id: "ORD-1002", amount: "199.00" }
      ]
    }
  ],
  accounts: [
    { id: "a1", projectId: "demo", alias: "demo", username: "demo", extra: "role=buyer, vip=1", tags: ["冒烟", "白名单"], occupiedBy: "" },
    { id: "a1b", projectId: "demo", alias: "demo_02", username: "demo02", extra: "role=buyer, vip=1", tags: ["冒烟"], occupiedBy: "" },
    { id: "a2", projectId: "demo", alias: "buyer_02", username: "buyer02", extra: "coupon=50", tags: ["下单"], occupiedBy: "实时回归 · 搜索与广告弹窗" },
    { id: "a3", projectId: "pay", alias: "payer_test", username: "payer01", extra: "pin=******", tags: ["支付"], occupiedBy: "" }
  ],
  envCredentials: [
    { id: "ec1", projectId: "demo", name: "商城测试白名单 + 固定验证码", whitelistAccount: "13800008888", fixedCaptcha: "123456", note: "测试环境短信固定码，供登录与探索任务可选绑定" },
    { id: "ec2", projectId: "demo", name: "免风控回归白名单账号", whitelistAccount: "13900009999", fixedCaptcha: "888888", note: "跳过图形滑块，适用于无人值守定时回归" },
    { id: "ec3", projectId: "pay", name: "支付沙箱白名单凭证", whitelistAccount: "13700007777", fixedCaptcha: "000000", note: "沙箱测试专用" }
  ],
  cases: [
    {
      id: "c-login", projectId: "demo", key: "TC_DEMO_LOGIN", title: "测试账号密码登录", priority: "P0", status: "ACTIVE",
      version: 2, tags: ["smoke", "auth"], datasetId: "", variables: { user: "demo" }, updated: "11-28 16:20",
      setup: [], teardown: [],
      versions: [
        { version: 2, note: "补充登录页 page_hint 与安全密码引用", at: "11-28 16:20", steps: null },
        { version: 1, note: "初始版本", at: "11-25 10:00", steps: null }
      ],
      steps: [
        { id: "s1", action: "INPUT_TEXT", desc: "输入登录账号", text: "{{user}}", clear: true, submit: false, secure: false, timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".LoginActivity", simhash: "8a1f02b4" }, locators: [{ by: "id", value: "com.matplatform.demo:id/username" }] },
        { id: "s2", action: "INPUT_TEXT", desc: "输入保险箱密码", text: "{{account.demo.password}}", clear: true, submit: false, secure: true, timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".LoginActivity", simhash: "8a1f02b4" }, locators: [{ by: "id", value: "com.matplatform.demo:id/password" }] },
        { id: "s3", action: "TAP", desc: "点击登录按钮", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".LoginActivity", simhash: "8a1f02b4" }, locators: [{ by: "id", value: "com.matplatform.demo:id/btn_login" }, { by: "text", value: "登录" }] },
        { id: "s4", action: "ASSERT_EXISTS", desc: "断言进入首页", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_bar" }] }
      ]
    },
    {
      id: "c-search", projectId: "demo", key: "TC_DEMO_SEARCH_001", title: "搜索商品并语义校验结果", priority: "P1", status: "ACTIVE",
      version: 4, tags: ["smoke", "search"], datasetId: "ds1", variables: { keyword: "耳机" }, updated: "11-30 09:12",
      setup: [{ id: "pre1", action: "CALL_CASE", caseRef: "TC_DEMO_LOGIN" }], teardown: [{ id: "td1", action: "STOP_APP" }],
      versions: [
        { version: 4, note: "探索草稿采纳并增加 AI_ASSERT", at: "11-30 09:12", steps: null },
        { version: 3, note: "补充 OCR 后备定位器与 page_hint", at: "11-29 15:40", steps: null }
      ],
      steps: [
        { id: "s1", action: "TAP_IF_EXISTS", desc: "关闭偶发开屏活动弹窗", timeoutMs: 1500, onFail: "continue", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "text", value: "以后再说" }] },
        { id: "s2", action: "TAP", desc: "点击首页顶部搜索框", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_bar" }, { by: "ocr_text", value: "搜索商品" }] },
        { id: "s3", action: "INPUT_TEXT", desc: "输入搜索词并提交", text: "{{keyword}}", clear: true, submit: true, secure: false, timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_input" }] },
        { id: "s4", action: "TAP", desc: "点击搜索按钮", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".MainActivity", simhash: "3c7d91e2" }, locators: [{ by: "id", value: "com.matplatform.demo:id/search_btn" }, { by: "ocr_text", value: "搜索" }] },
        { id: "s5", action: "ASSERT_EXISTS", desc: "搜索结果列表已显示", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".SearchActivity", simhash: "6e2a10f9" }, locators: [{ by: "id", value: "com.matplatform.demo:id/result_list" }] },
        { id: "s6", action: "AI_ASSERT", desc: "语义校验搜索相关性", prompt: "当前页面为搜索结果列表，第一条商品名称包含“耳机”，且页面无异常报错", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".SearchActivity", simhash: "6e2a10f9" }, locators: [] }
      ]
    },
    {
      id: "c-detail", projectId: "demo", key: "TC_DEMO_DETAIL", title: "打开商品详情并校验价格提取", priority: "P0", status: "ACTIVE",
      version: 2, tags: ["detail", "p0"], datasetId: "", variables: {}, updated: "11-29 11:00",
      setup: [], teardown: [],
      versions: [{ version: 2, note: "新增价格正则提取", at: "11-29 11:00", steps: null }],
      steps: [
        { id: "s1", action: "TAP", desc: "点击列表第一条商品", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".SearchActivity", simhash: "6e2a10f9" }, locators: [{ by: "id", value: "com.matplatform.demo:id/goods_card", index: 0 }] },
        { id: "s2", action: "ASSERT_PAGE", desc: "断言停留在商品详情页", activity: ".DetailActivity", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".DetailActivity", simhash: "91bc44d0" }, locators: [] },
        { id: "s3", action: "EXTRACT_TEXT", desc: "正则提取商品售价", saveAs: "first_price", pattern: "¥(\\d+)", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".DetailActivity", simhash: "91bc44d0" }, locators: [{ by: "id", value: "com.matplatform.demo:id/detail_price" }] }
      ]
    },
    {
      id: "c-web", projectId: "demo", key: "TC_DEMO_WEBVIEW", title: "DeepLink 唤起活动 H5 页", priority: "P2", status: "DRAFT",
      version: 1, tags: ["webview", "deeplink"], datasetId: "", variables: {}, updated: "11-30 14:22",
      setup: [], teardown: [],
      versions: [{ version: 1, note: "初稿", at: "11-30 14:22", steps: null }],
      steps: [
        { id: "s1", action: "OPEN_DEEPLINK", desc: "DeepLink 直达活动页", text: "matdemo://promo/double12", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".WebViewActivity", simhash: "7d3e98a1" }, locators: [] },
        { id: "s2", action: "TAP", desc: "点击 H5 内「立即参与」", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".WebViewActivity", simhash: "7d3e98a1" }, locators: [{ by: "ocr_text", value: "立即参与" }] }
      ]
    },
    {
      id: "c-pay", projectId: "pay", key: "TC_PAY_CASHIER", title: "收银台页金额校验（禁止触发支付）", priority: "P0", status: "ACTIVE",
      version: 1, tags: ["cashier", "p0"], datasetId: "ds2", variables: { order_id: "ORD-1001" }, updated: "11-30 20:10",
      setup: [], teardown: [],
      versions: [{ version: 1, note: "初始版本", at: "11-30 20:10", steps: null }],
      steps: [
        { id: "s1", action: "OPEN_DEEPLINK", desc: "唤起收银台订单", text: "matpay://cashier/{{order_id}}", timeoutMs: 8000, onFail: "stop", pageHint: { activity: ".CashierActivity", simhash: "4a11c8e2" }, locators: [] },
        { id: "s2", action: "ASSERT_EXISTS", desc: "断言确认支付按钮可见", timeoutMs: 5000, onFail: "stop", pageHint: { activity: ".CashierActivity", simhash: "4a11c8e2" }, locators: [{ by: "text", value: "确认支付" }] }
      ]
    }
  ],
  suites: [
    { id: "s-smoke", projectId: "demo", name: "核心冒烟套件", failStrategy: "continue", setupCaseId: "c-login", variables: { env: "staging" }, caseIds: ["c-login", "c-search", "c-detail"] },
    { id: "s-full", projectId: "demo", name: "全量回归（含 H5）", failStrategy: "continue", setupCaseId: "c-login", variables: { env: "staging" }, caseIds: ["c-login", "c-search", "c-detail", "c-web"] },
    { id: "s-pay", projectId: "pay", name: "支付安全校验套件", failStrategy: "stop", setupCaseId: "", variables: { channel: "local" }, caseIds: ["c-pay"] }
  ],
  tasks: [
    {
      id: "t-128", projectId: "demo", name: "夜间回归 #128", type: "REGRESSION", status: "FINISHED",
      appLabel: "MAT Demo 商城 1.4.0 (code 14)", strategy: "CLEAN_INSTALL", suiteName: "核心冒烟套件",
      devices: ["d1", "d2"], trigger: "SCHEDULE", createdAt: "今天 02:00", duration: "14 分 32 秒",
      aiCalls: 2, tokens: 1840, cost: 0.05, progress: 100, queueNote: "",
      diagClusters: [
        { category: "PRODUCT_BUG", title: "DetailActivity 主线程未捕获异常崩溃（2 台设备共现）", caseIds: ["c-detail"], conclusion: "两台设备均在点击首个商品进入详情页时抛出 IllegalStateException，logcat 捕获完整 Java 堆栈，规则归因 PRODUCT_BUG。" },
        { category: "SCRIPT_OUTDATED", title: "搜索按钮 resource-id 变更为 search_go（Tier 5 自愈通过）", caseIds: ["c-search"], conclusion: "原定位器 id/search_btn 失效，Code & Healing 以 0.86 置信度命中真实原生节点 search_go，待人工确认改版。" }
      ]
    },
    {
      id: "t-clean", projectId: "demo", name: "冒烟回归 · 零模型调用", type: "REGRESSION", status: "FINISHED",
      appLabel: "MAT Demo 商城 1.4.0 (code 14)", strategy: "UPGRADE_INSTALL", suiteName: "核心冒烟套件",
      devices: ["d1"], trigger: "MANUAL", createdAt: "昨天 18:10", duration: "3 分 48 秒",
      aiCalls: 0, tokens: 0, cost: 0, progress: 100, queueNote: "",
      diagClusters: []
    },
    {
      id: "t-run", projectId: "demo", name: "实时回归 · 搜索与广告弹窗", type: "REGRESSION", status: "RUNNING",
      appLabel: "MAT Demo 商城 1.4.0 (code 14)", strategy: "LAUNCH_ONLY", suiteName: "核心冒烟套件",
      devices: ["d2"], trigger: "MANUAL", createdAt: "今天 10:01", duration: "进行中 02:18",
      aiCalls: 0, tokens: 0, cost: 0, progress: 55, queueNote: "",
      diagClusters: []
    },
    {
      id: "t-exp-1", projectId: "demo", name: "自动探索 · Demo 商城 v1.4", type: "EXPLORE", status: "FINISHED",
      exploreId: "e1", testIntent: "",
      appLabel: "MAT Demo 商城 1.4.0 (code 14)", strategy: "LAUNCH_ONLY", suiteName: "自由探索（按产品 UI 布局）",
      devices: ["d1"], trigger: "MANUAL", createdAt: "昨天 19:00", duration: "11 分 15 秒",
      aiCalls: 6, tokens: 18200, cost: 0.14, progress: 100, queueNote: "",
      exploreMetrics: { pages: 7, steps: 26, tokens: 18200, bugs: 1 },
      diagClusters: []
    },
    {
      id: "t-abi", projectId: "demo", name: "CI 触发 · 仅 arm64 包校验", type: "REGRESSION", status: "FINISHED",
      appLabel: "demo-arm64-only.apk", strategy: "CLEAN_INSTALL", suiteName: "核心冒烟套件",
      devices: ["d1"], trigger: "CI", createdAt: "昨天 14:20", duration: "18 秒",
      aiCalls: 0, tokens: 0, cost: 0, progress: 100, queueNote: "",
      diagClusters: [
        { category: "ENV_ISSUE", title: "x86_64 模拟器安装 arm64 包失败（INSTALL_FAILED_NO_MATCHING_ABIS）", caseIds: ["c-login", "c-search", "c-detail"], conclusion: "安装包缺少 x86_64 ABI，所有用例标记 BLOCKED。" }
      ]
    }
  ],
  caseRuns: [
    // t-128 (Pixel 6 + Xiaomi 14)
    {
      id: "r-128-1", taskId: "t-128", deviceId: "d1", caseId: "c-login", caseVersion: 2,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "4.1s", reviewStatus: "", conclusion: "全部 4 步 Tier 1 命中，LLM 调用为 0。",
      steps: [
        { id: "s1", action: "INPUT_TEXT", desc: "输入登录账号", tier: "Tier 1", locator: "id/username", durationMs: 780, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "login", tap: { x: 50, y: 31 }, signals: [], warnings: [], start: "02:01:02.120", end: "02:01:02.900", logs: ["02:01:02.210 Executor: Tier 1 id/username 命中 (320ms)", "02:01:02.450 IME: 输入 demo 完成"], tree: [{ cls: "EditText", id: "username", text: "demo", depth: 1 }, { cls: "EditText", id: "password", text: "******", depth: 1 }, { cls: "Button", id: "btn_login", text: "登录", depth: 1 }] },
        { id: "s3", action: "TAP", desc: "点击登录按钮", tier: "Tier 1", locator: "id/btn_login", durationMs: 1120, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "home", tap: { x: 50, y: 54 }, signals: [], warnings: [], start: "02:01:03.100", end: "02:01:04.220", logs: ["02:01:03.320 Executor: 点击 (540, 1296)", "02:01:03.890 ActivityTaskManager: Displayed .MainActivity (+410ms)"], tree: [{ cls: "LinearLayout", id: "search_bar", text: "搜索商品", depth: 1 }, { cls: "RecyclerView", id: "goods_list", text: "", depth: 1 }] }
      ]
    },
    {
      id: "r-128-2", taskId: "t-128", deviceId: "d1", caseId: "c-search", caseVersion: 4,
      dataRow: { keyword: "耳机", expect_brand: "头戴耳机" }, rowIndex: 0,
      status: "HEALED_PASS", flaky: false, category: "SCRIPT_OUTDATED", categorySource: "AI",
      categoryHistory: [{ source: "AI", value: "SCRIPT_OUTDATED", at: "02:01:36", note: "id 由 search_btn 变更为 search_go" }],
      duration: "11.8s", reviewStatus: "待人工复核", conclusion: "数据集第 1 行（耳机）：第 4 步触发 Tier 5 自愈（置信度 0.86 ≥ 0.80），命中真实控件 id/search_go；AI_ASSERT 置信度 0.94 通过。",
      steps: [
        { id: "s1", action: "TAP_IF_EXISTS", desc: "关闭偶发开屏活动弹窗", tier: "规则库", locator: "text/以后再说", durationMs: 620, visionQueueMs: 0, sceneBefore: "popup", sceneAfter: "home", tap: { x: 35, y: 58 }, signals: ["POPUP_RULE"], warnings: ["规则库处理广告弹窗"], start: "02:01:10.050", end: "02:01:10.670", logs: ["02:01:10.210 PopupRule: 命中「以后再说」，点击后页面恢复 .MainActivity"], tree: [{ cls: "TextView", id: "ad_close", text: "以后再说", depth: 2 }] },
        { id: "s2", action: "TAP", desc: "点击首页顶部搜索框", tier: "Tier 1", locator: "id/search_bar", durationMs: 840, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "home", tap: { x: 46, y: 17 }, signals: [], warnings: [], start: "02:01:11.000", end: "02:01:11.840", logs: ["02:01:11.220 Executor: Tier 1 id/search_bar 命中"], tree: [{ cls: "EditText", id: "search_bar", text: "搜索商品", depth: 1 }] },
        { id: "s4", action: "TAP", desc: "点击搜索按钮", tier: "Tier 5 (AI自愈)", locator: "mark#4 → id/search_go", durationMs: 4120, visionQueueMs: 320, sceneBefore: "home", sceneAfter: "result", tap: { x: 83, y: 17 }, healed: true, healInfo: { oldLocator: "com.matplatform.demo:id/search_btn", newLocator: "com.matplatform.demo:id/search_go", newText: "搜索", markId: 4, confidence: 0.86, pageHint: ".MainActivity · simhash:3c7d91e2", guardCheck: "未命中高危词", reason: "原 resource-id 失效，右上角绿色 SoM #4 文案为「搜索」且位于搜索框右侧，属于同一功能按钮。" }, signals: ["HEALED"], warnings: ["Tier 1–4 均未命中，经门禁通过后由 Tier 5 定位"], start: "02:01:14.010", end: "02:01:18.130", logs: ["02:01:14.200 Locator: Tier 1 轮询 600ms 超时未命中 id/search_btn", "02:01:15.100 VisionPool: OCR排队 320ms，未找到唯一精确项", "02:01:16.400 Healer: page_hint 匹配(.MainActivity)，双图发送 deepseek4.1flash", "02:01:17.880 Healer: mark_id=4 confidence=0.86 >= 0.80，通过高危词护栏 -> 点击真实节点 id/search_go"], tree: [{ cls: "TextView", id: "search_go", text: "搜索", depth: 2 }, { cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] },
        { id: "s6", action: "AI_ASSERT", desc: "语义校验搜索相关性", tier: "Smart Verifier", locator: "VLM 判定（永不缓存）", durationMs: 2150, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "result", tap: null, aiAssert: { passed: true, confidence: 0.94, prompt: "当前页面为搜索结果列表，第一条商品名称包含“耳机”，且页面无异常报错", reason: "首条商品卡片标题为「头戴式降噪耳机 Pro ¥500」，页面结构完整且无错误弹窗或空白区域。" }, signals: [], warnings: [], start: "02:01:20.000", end: "02:01:22.150", logs: ["02:01:20.110 Verifier: AI_ASSERT 永不缓存，发送原图(720×1600)", "02:01:22.020 Verifier: passed=true confidence=0.94 >= 0.70"], tree: [{ cls: "TextView", id: "goods_title", text: "头戴式降噪耳机 Pro", depth: 3 }, { cls: "TextView", id: "price", text: "¥500", depth: 3 }] }
      ]
    },
    {
      id: "r-128-2b", taskId: "t-128", deviceId: "d1", caseId: "c-search", caseVersion: 4,
      dataRow: { keyword: "手机壳", expect_brand: "磁吸手机壳" }, rowIndex: 1,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "6.4s", reviewStatus: "", conclusion: "数据集第 2 行（手机壳）：全部步骤确定性通过，0 Token。",
      steps: [
        { id: "s2", action: "INPUT_TEXT", desc: "输入数据集搜索词「手机壳」", tier: "Tier 1", locator: "id/search_bar", durationMs: 890, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "result", tap: { x: 46, y: 17 }, signals: [], warnings: [], start: "02:01:23.100", end: "02:01:23.990", logs: ["02:01:23.420 Executor: 数据集第 2 行 keyword=手机壳 命中 Tier 1"], tree: [{ cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] }
      ]
    },
    {
      id: "r-128-3", taskId: "t-128", deviceId: "d1", caseId: "c-detail", caseVersion: 2,
      status: "FAILED", flaky: false, category: "PRODUCT_BUG", categorySource: "RULE",
      categoryHistory: [{ source: "规则", value: "PRODUCT_BUG", at: "02:01:31", note: "logcat 命中 AndroidRuntime FATAL EXCEPTION" }],
      duration: "3.2s", reviewStatus: "", conclusion: "进入商品详情页触发 P0 Java 崩溃（IllegalStateException），进程意外退出。",
      steps: [
        { id: "s1", action: "TAP", desc: "点击列表第一条商品", tier: "Tier 1", locator: "id/goods_card[0]", durationMs: 1450, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "crash", tap: { x: 48, y: 34 }, anomalyBox: { x: 10, y: 34, w: 80, h: 30 }, signals: ["CRASH", "PROCESS_DIED"], warnings: [], start: "02:01:28.100", end: "02:01:29.550", logs: ["02:01:28.340 Executor: 点击 goods_card[0]", "02:01:28.912 AndroidRuntime: FATAL EXCEPTION: main", "02:01:28.913 AndroidRuntime: Process: com.matplatform.demo, PID: 2411", "02:01:28.914 AndroidRuntime: java.lang.IllegalStateException: crash_on_submit enabled", "02:01:29.105 L1Detector: pidof com.matplatform.demo 为空 -> 升级为 P0 CRASH"], tree: [{ cls: "Dialog", id: "aerr_close", text: "MAT Demo 屡次停止运行", depth: 1 }] }
      ]
    },
    {
      id: "r-128-4", taskId: "t-128", deviceId: "d2", caseId: "c-login", caseVersion: 2,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "4.6s", reviewStatus: "", conclusion: "真机 Tier 1 全部通过，0 Token。",
      steps: [
        { id: "s1", action: "TAP", desc: "登录并进入首页", tier: "Tier 1", locator: "id/btn_login", durationMs: 1200, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "home", tap: { x: 50, y: 54 }, signals: [], warnings: [], start: "02:01:05.000", end: "02:01:06.200", logs: ["02:01:05.410 Executor: 真机 Xiaomi 14 登录成功"], tree: [{ cls: "LinearLayout", id: "search_bar", text: "搜索商品", depth: 1 }] }
      ]
    },
    {
      id: "r-128-5", taskId: "t-128", deviceId: "d2", caseId: "c-search", caseVersion: 4,
      status: "PASSED", flaky: true, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "8.9s", reviewStatus: "", conclusion: "首次因网络抖动超时，失败自动重跑 1 次通过（已标 flaky）。",
      steps: [
        { id: "s2", action: "TAP", desc: "搜索商品并校验结果", tier: "Tier 1", locator: "id/search_bar", durationMs: 1050, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "result", tap: { x: 46, y: 17 }, signals: [], warnings: ["重跑第 1 次通过"], start: "02:02:10.000", end: "02:02:11.050", logs: ["02:02:10.300 Executor: 重跑通过，0 Token"], tree: [{ cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] }
      ]
    },
    {
      id: "r-128-6", taskId: "t-128", deviceId: "d2", caseId: "c-detail", caseVersion: 2,
      status: "FAILED", flaky: false, category: "PRODUCT_BUG", categorySource: "RULE",
      categoryHistory: [{ source: "规则", value: "PRODUCT_BUG", at: "02:02:20", note: "合并到同指纹 P0 崩溃" }],
      duration: "3.5s", reviewStatus: "", conclusion: "与模拟器命中相同崩溃指纹 CRASH|DetailActivity|IllegalStateException。",
      steps: [
        { id: "s1", action: "TAP", desc: "点击列表第一条商品", tier: "Tier 1", locator: "id/goods_card[0]", durationMs: 1380, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "crash", tap: { x: 48, y: 34 }, anomalyBox: { x: 10, y: 34, w: 80, h: 30 }, signals: ["CRASH"], warnings: [], start: "02:02:18.100", end: "02:02:19.480", logs: ["02:02:18.880 AndroidRuntime: FATAL EXCEPTION: main (同指纹合并计数=3)"], tree: [{ cls: "Dialog", id: "aerr_close", text: "MAT Demo 屡次停止运行", depth: 1 }] }
      ]
    },
    // t-clean (0 Token)
    {
      id: "r-cl-1", taskId: "t-clean", deviceId: "d1", caseId: "c-login", caseVersion: 2,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "3.9s", reviewStatus: "", conclusion: "确定性回放通过，LLM 调用为 0。",
      steps: [{ id: "s1", action: "TAP", desc: "登录并进入首页", tier: "Tier 1", locator: "id/btn_login", durationMs: 920, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "home", tap: { x: 50, y: 54 }, signals: [], warnings: [], start: "18:10:02.000", end: "18:10:02.920", logs: ["18:10:02.410 Executor: Tier 1 命中，0 Token"], tree: [{ cls: "LinearLayout", id: "search_bar", text: "搜索商品", depth: 1 }] }]
    },
    {
      id: "r-cl-2", taskId: "t-clean", deviceId: "d1", caseId: "c-search", caseVersion: 4,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "7.2s", reviewStatus: "", conclusion: "确定性回放通过，LLM 调用为 0。",
      steps: [{ id: "s2", action: "TAP", desc: "搜索「耳机」结果正常", tier: "Tier 1", locator: "id/search_bar", durationMs: 860, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "result", tap: { x: 46, y: 17 }, signals: [], warnings: [], start: "18:10:08.000", end: "18:10:08.860", logs: ["18:10:08.300 Executor: Tier 1 命中，0 Token"], tree: [{ cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] }]
    },
    {
      id: "r-cl-3", taskId: "t-clean", deviceId: "d1", caseId: "c-detail", caseVersion: 2,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "5.1s", reviewStatus: "", conclusion: "详情页与售价提取通过，LLM 调用为 0。",
      steps: [{ id: "s1", action: "EXTRACT_TEXT", desc: "提取售价 first_price=500", tier: "Tier 1", locator: "id/detail_price", durationMs: 740, visionQueueMs: 0, sceneBefore: "result", sceneAfter: "detail", tap: { x: 48, y: 34 }, signals: [], warnings: [], start: "18:10:15.000", end: "18:10:15.740", logs: ["18:10:15.510 Extract: ¥500 -> 捕获组 500（不触发 ERROR_TEXT）"], tree: [{ cls: "TextView", id: "detail_price", text: "¥500", depth: 2 }] }]
    },
    // t-run (live running)
    {
      id: "r-run-1", taskId: "t-run", deviceId: "d2", caseId: "c-login", caseVersion: 2,
      status: "PASSED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "4.4s", reviewStatus: "", conclusion: "登录通过。",
      steps: [{ id: "s1", action: "TAP", desc: "完成测试账号登录", tier: "Tier 1", locator: "id/btn_login", durationMs: 1100, visionQueueMs: 0, sceneBefore: "login", sceneAfter: "home", tap: { x: 50, y: 54 }, signals: [], warnings: [], start: "10:01:12.000", end: "10:01:13.100", logs: ["10:01:12.800 Executor: 登录完成"], tree: [{ cls: "LinearLayout", id: "search_bar", text: "搜索商品", depth: 1 }] }]
    },
    {
      id: "r-run-2", taskId: "t-run", deviceId: "d2", caseId: "c-search", caseVersion: 4,
      status: "RUNNING", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "进行中", reviewStatus: "", conclusion: "正在执行第 2 步：搜索输入中…",
      steps: [
        { id: "s1", action: "TAP_IF_EXISTS", desc: "关闭开屏广告弹窗", tier: "规则库", locator: "text/以后再说", durationMs: 590, visionQueueMs: 0, sceneBefore: "popup", sceneAfter: "home", tap: { x: 35, y: 58 }, signals: ["POPUP_RULE"], warnings: ["规则库自动消除弹窗"], start: "10:02:11.000", end: "10:02:11.590", logs: ["10:02:11.210 PopupGuard: 命中规则「以后再说」"], tree: [{ cls: "TextView", id: "ad_close", text: "以后再说", depth: 2 }] },
        { id: "s2", action: "INPUT_TEXT", desc: "输入搜索词「耳机」", tier: "Tier 1", locator: "id/search_bar", durationMs: 1120, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "result", tap: { x: 46, y: 17 }, signals: [], warnings: [], start: "10:02:12.000", end: "10:02:13.120", logs: ["10:02:12.408 FastInputIME: 输入 耳机 并提交"], tree: [{ cls: "RecyclerView", id: "result_list", text: "", depth: 1 }] }
      ]
    },
    {
      id: "r-run-3", taskId: "t-run", deviceId: "d2", caseId: "c-detail", caseVersion: 2,
      status: "QUEUED", flaky: false, category: "", categorySource: "RULE", categoryHistory: [],
      duration: "—", reviewStatus: "", conclusion: "排队等待前序用例完成。",
      steps: []
    },
    // t-abi (BLOCKED)
    {
      id: "r-abi-1", taskId: "t-abi", deviceId: "d1", caseId: "c-login", caseVersion: 2,
      status: "BLOCKED", flaky: false, category: "ENV_ISSUE", categorySource: "RULE",
      categoryHistory: [{ source: "规则", value: "ENV_ISSUE", at: "14:20:15", note: "INSTALL_FAILED_NO_MATCHING_ABIS" }],
      duration: "—", reviewStatus: "", conclusion: "安装失败：CPU 架构不匹配（x86_64 模拟器安装仅含 arm64-v8a 的包）。",
      steps: [{ id: "s0", action: "INSTALL", desc: "安装 demo-arm64-only.apk", tier: "—", locator: "adb install -g", durationMs: 420, visionQueueMs: 0, sceneBefore: "home", sceneAfter: "home", tap: null, signals: [], warnings: ["INSTALL_FAILED_NO_MATCHING_ABIS"], start: "14:20:14.100", end: "14:20:14.520", logs: ["14:20:14.410 PackageManager: Failure [INSTALL_FAILED_NO_MATCHING_ABIS: Failed to extract native libraries]"], tree: [] }]
    }
  ],
  bugs: [
    {
      id: "b1", projectId: "demo", taskId: "t-128", runId: "r-128-3",
      title: "商品详情页主线程 IllegalStateException 崩溃", type: "CRASH", severity: "P0", status: "PENDING",
      count: 3, fingerprint: "CRASH|DetailActivity|IllegalStateException",
      firstSeen: "昨天 19:02", lastSeen: "今天 02:02", stepDesc: "点击列表第一条商品",
      device: "Pixel 6 (AVD) / Xiaomi 14", app: "MAT Demo 1.4.0", scene: "crash",
      evidenceScenes: ["login", "home", "result", "crash"],
      logs: [
        "02:01:28.912 E AndroidRuntime: FATAL EXCEPTION: main",
        "02:01:28.913 E AndroidRuntime: Process: com.matplatform.demo, PID: 2411",
        "02:01:28.914 E AndroidRuntime: java.lang.IllegalStateException: crash_on_submit enabled",
        "02:01:28.915 E AndroidRuntime:   at com.matplatform.demo.DetailActivity.onCreate(DetailActivity.kt:84)"
      ],
      occurrences: [
        { at: "今天 02:02:18", task: "夜间回归 #128", device: "Xiaomi 14 (Android 15)" },
        { at: "今天 02:01:28", task: "夜间回归 #128", device: "Pixel 6 AVD (Android 14)" },
        { at: "昨天 19:02:11", task: "自动探索 · 遍历 Demo 商城", device: "Pixel 6 AVD (Android 14)" }
      ]
    },
    {
      id: "b2", projectId: "demo", taskId: "t-128", runId: "r-128-3",
      title: "详情内容区白屏（顶栏与底栏仍正常渲染）", type: "BLANK_SCREEN", severity: "P1", status: "CONFIRMED",
      count: 2, fingerprint: "BLANK_SCREEN|DetailActivity|content_roi",
      firstSeen: "11-29 21:14", lastSeen: "昨天 19:20", stepDesc: "断言停留在商品详情页",
      device: "Pixel 6 (AVD)", app: "MAT Demo 1.4.0", scene: "blank",
      evidenceScenes: ["home", "result", "blank"],
      logs: [
        "19:20:04.210 W L1Blank: 剔除顶栏(12%)与底栏(12%)后，内容区主色占比=0.991 >= 0.97, Canny边缘密度=0.0004 < 0.002",
        "19:20:05.712 W L1Blank: 连续两次(间隔1.5s)确认空白 -> 产出 P1 BLANK_SCREEN"
      ],
      occurrences: [
        { at: "昨天 19:20:05", task: "故障注入验收 #125", device: "Pixel 6 AVD" },
        { at: "11-29 21:14:30", task: "故障注入验收 #121", device: "Xiaomi 14" }
      ]
    },
    {
      id: "b3", projectId: "demo", taskId: "t-128", runId: "r-128-2",
      title: "搜索结果列表 ProgressBar 连续加载超过 15 秒", type: "LONG_LOADING", severity: "P2", status: "PENDING",
      count: 1, fingerprint: "LONG_LOADING|SearchActivity|ProgressBar",
      firstSeen: "昨天 16:40", lastSeen: "昨天 16:40", stepDesc: "等待搜索结果列表",
      device: "Xiaomi 14", app: "MAT Demo 1.4.0", scene: "loading",
      evidenceScenes: ["home", "loading"],
      logs: [
        "16:40:18.100 W L1Loading: 同一页面指纹 6e2a10f9 上 ProgressBar 已连续存在 15.6s (>= 15s)"
      ],
      occurrences: [
        { at: "昨天 16:40:18", task: "弱网专项巡检", device: "Xiaomi 14" }
      ]
    },
    {
      id: "b4", projectId: "demo", taskId: "t-clean", runId: "r-cl-3",
      title: "商品价格「¥500」曾被旧规则误判（已忽略）", type: "ERROR_TEXT", severity: "P1", status: "FALSE_POSITIVE",
      count: 1, fingerprint: "ERROR_TEXT|MainActivity|¥500",
      firstSeen: "11-28 14:05", lastSeen: "11-28 14:05", stepDesc: "首页商品列表",
      device: "Pixel 6 (AVD)", app: "MAT Demo 1.3.2", scene: "home",
      evidenceScenes: ["home"], ignoredRule: true,
      logs: ["14:05:11.002 I IgnoreRule: 已加入项目忽略规则，后续不重复上报"],
      occurrences: [{ at: "11-28 14:05:11", task: "旧规则验证", device: "Pixel 6 AVD" }]
    }
  ],
  explorations: [
    {
      id: "e1", projectId: "demo", taskId: "t-exp-1", name: "全量遍历 · Demo 商城 v1.4", mode: "连续自由探索", testIntent: "", status: "已完成",
      deviceId: "d1", steps: 26, maxSteps: 80, minutes: 20, tokenCap: 200000, llmCalls: 6, tokens: 18200,
      takeover: false, takeoverReason: "",
      reasoning: "采用「每新页面指纹仅调用 1 次 Explorer」策略：发现 6 个有效业务页面，共调用模型 6 次（页内 20 次点击均为 0 Token 确定性推进）。WebView 盲区自动启用 OCR+网格补标；命中高危词「确认支付」已拦截跳过。",
      nodes: [
        { id: "n1", name: "登录页", activity: ".LoginActivity", simhash: "8a1f02b4", tab: "", scene: "login", x: 18, y: 170, cov: "4/4", summary: "账号密码与固定验证码登录入口", locator: "com.matplatform.demo:id/btn_login" },
        { id: "n2", name: "商城首页", activity: ".MainActivity", simhash: "3c7d91e2", tab: "首页", scene: "home", x: 230, y: 58, cov: "5/6", summary: "顶部搜索框、轮播 Banner、推荐商品流与三栏底部 Tab", locator: "com.matplatform.demo:id/search_bar" },
        { id: "n3", name: "搜索结果", activity: ".SearchActivity", simhash: "6e2a10f9", tab: "首页", scene: "result", x: 452, y: 42, cov: "3/4", summary: "商品搜索结果列表与价格排序筛选", locator: "com.matplatform.demo:id/result_list" },
        { id: "n4", name: "商品详情", activity: ".DetailActivity", simhash: "91bc44d0", tab: "首页", scene: "detail", x: 672, y: 42, cov: "2/3", summary: "商品大图、售价展示与加购/下单入口", locator: "com.matplatform.demo:id/detail_price" },
        { id: "n5", name: "个人设置", activity: ".SettingsActivity", simhash: "1f90c2a8", tab: "我的", scene: "home", x: 230, y: 310, cov: "2/4", summary: "同为 MainActivity 但底部 Tab 为「我的」，指纹已正确区分", locator: "com.matplatform.demo:id/nav_mine" },
        { id: "n6", name: "活动 WebView", activity: ".WebViewActivity", simhash: "7d3e98a1", tab: "首页", scene: "webview", x: 452, y: 290, cov: "2/2", summary: "混合容器占屏 78% 且无子节点，已局部启用 OCR + 网格补盲", locator: "ocr:立即参与" },
        { id: "n7", name: "订单支付页", activity: ".OrderActivity", simhash: "5c81a904", tab: "首页", scene: "danger", x: 672, y: 290, cov: "0/1", skipped: true, skipReason: "控件「确认支付」命中项目高危词护栏（6.8），已拦截且未点击", summary: "包含高危支付按钮，探索自动止步", locator: "com.matplatform.demo:id/pay_confirm" }
      ],
      edges: [
        { from: "n1", to: "n2", label: "TAP 登录", dsl: "TAP id/btn_login" },
        { from: "n2", to: "n3", label: "INPUT 耳机", dsl: "INPUT_TEXT id/search_bar" },
        { from: "n3", to: "n4", label: "TAP 首条商品", dsl: "TAP id/goods_card[0]" },
        { from: "n2", to: "n5", label: "TAP 我的Tab", dsl: "TAP id/nav_mine" },
        { from: "n2", to: "n6", label: "TAP 促销横幅", dsl: "TAP id/promo_banner" },
        { from: "n4", to: "n7", label: "TAP 去结算", dsl: "TAP id/go_checkout" }
      ]
    }
  ],
  drafts: [
    {
      id: "dr1", projectId: "demo", title: "首页搜索「耳机」进入详情页",
      pathLabel: "商城首页 → 搜索结果 → 商品详情", asserts: 1, status: "DRAFT", trial: "",
      steps: [
        { action: "TAP", desc: "点击首页顶部搜索框", locator: "id/search_bar（真实控件）", pageHint: ".MainActivity · 3c7d91e2", scene: "home" },
        { action: "INPUT_TEXT", desc: "输入「耳机」并提交", locator: "id/search_input（真实控件）", pageHint: ".MainActivity · 3c7d91e2", scene: "result" },
        { action: "TAP", desc: "打开第一条搜索结果", locator: "id/goods_card[0]（真实控件）", pageHint: ".SearchActivity · 6e2a10f9", scene: "detail" },
        { action: "ASSERT_EXISTS", desc: "断言商品售价控件可见", locator: "id/detail_price（真实控件）", pageHint: ".DetailActivity · 91bc44d0", scene: "detail", isAssert: true }
      ]
    },
    {
      id: "dr2", projectId: "demo", title: "点击首页 Banner 进入 H5 活动页（缺少断言）",
      pathLabel: "商城首页 → 活动 WebView", asserts: 0, status: "DRAFT", trial: "",
      steps: [
        { action: "TAP", desc: "点击促销 Banner", locator: "id/promo_banner（真实控件）", pageHint: ".MainActivity · 3c7d91e2", scene: "home" },
        { action: "TAP", desc: "点击 H5 按钮「立即参与」", locator: "ocr_text/立即参与（混合容器补盲）", pageHint: ".WebViewActivity · 7d3e98a1", scene: "webview" }
      ]
    }
  ],
  models: [
    { id: "m1", name: "DeepSeek 4.1 Flash（首选云端）", provider: "云端 OpenAI 兼容", base: "https://api.deepseek.com/v1", model: "deepseek-4.1-flash", vision: true, coordMode: "normalized_1000", inPrice: 0.004, outPrice: 0.012, isLocal: false, ok: true, latencyMs: 920 },
    { id: "m2", name: "HY 4 Flash（云端备选）", provider: "云端 OpenAI 兼容", base: "https://api.hunyuan.cloud/v1", model: "hy4-flash", vision: true, coordMode: "normalized_1000", inPrice: 0.003, outPrice: 0.010, isLocal: false, ok: true, latencyMs: 860 },
    { id: "m3", name: "Qwen2.5-VL-7B（本地备选）", provider: "本地 vLLM / Ollama", base: "http://127.0.0.1:8001/v1", model: "Qwen2.5-VL-7B-Instruct", vision: true, coordMode: "mark_id_only", inPrice: 0, outPrice: 0, isLocal: true, ok: true, latencyMs: 960 }
  ],
  agentRoutes: [
    { agent: "Explorer", role: "页面级一次规划（仅新指纹触发）", primaryId: "m1", backupId: "m2", temp: 0.2, maxTokens: 1200 },
    { agent: "Code & Healing", role: "Tier 5 定位自愈（门禁 ≥ 0.80）与用例文案", primaryId: "m1", backupId: "m2", temp: 0.0, maxTokens: 800 },
    { agent: "Smart Verifier", role: "AI_ASSERT（≥ 0.70 不缓存）与 L2 异常确认", primaryId: "m1", backupId: "m2", temp: 0.0, maxTokens: 600 },
    { agent: "Diagnostician", role: "失败用例归因建议与任务级根因聚类", primaryId: "m2", backupId: "m3", temp: 0.0, maxTokens: 1000 }
  ],
  callLogs: [
    { id: "cl1", projectId: "demo", taskId: "t-128", taskName: "夜间回归 #128", agent: "Code & Healing", model: "deepseek-4.1-flash", images: 2, inTok: 890, outTok: 140, ms: 1380, cost: 0.005, status: "OK", at: "今天 02:01:17" },
    { id: "cl2", projectId: "demo", taskId: "t-128", taskName: "夜间回归 #128", agent: "Smart Verifier", model: "deepseek-4.1-flash", images: 1, inTok: 680, outTok: 130, ms: 1140, cost: 0.004, status: "OK", at: "今天 02:01:22" },
    { id: "cl3", projectId: "demo", taskId: "t-128", taskName: "夜间回归 #128", agent: "Diagnostician", model: "hy4-flash", images: 1, inTok: 1120, outTok: 210, ms: 920, cost: 0.005, status: "OK", at: "今天 02:14:30" },
    { id: "cl4", projectId: "demo", taskId: "t-exp-1", taskName: "自动探索 · Demo 商城 v1.4", agent: "Explorer", model: "deepseek-4.1-flash", images: 2, inTok: 2450, outTok: 390, ms: 1620, cost: 0.015, status: "OK", at: "昨天 19:00:45" }
  ],
  channels: [
    {
      id: "ch1", projectId: "demo", type: "邮件 (SMTP)", target: "qa-team@example.com",
      triggers: ["任务完成", "出现 P0 Bug"], enabled: true, lastStatus: "OK",
      logs: [{ at: "今天 02:14:35", status: "成功", detail: "已发送 HTML 报告附件 (320 KB)" }]
    },
    {
      id: "ch2", projectId: "demo", type: "Webhook (企业微信/飞书)", target: "https://hooks.example.com/mat/notify",
      triggers: ["通过率 < 90%", "P0 即时推送", "探索人工接管"], enabled: true, lastStatus: "RETRY_FAIL",
      logs: [
        { at: "今天 02:14:38", status: "失败 (1/3)", detail: "502 Bad Gateway，10s 后重试" },
        { at: "今天 02:14:48", status: "失败 (2/3)", detail: "502 Bad Gateway，30s 后重试" },
        { at: "今天 02:15:18", status: "失败 (3/3)", detail: "超时，已停止自动重试（可手动重发）" }
      ]
    }
  ],
  schedules: [
    { id: "sch1", projectId: "demo", name: "每日凌晨核心冒烟", cron: "0 2 * * *", tz: "Asia/Shanghai", template: "核心冒烟套件 · Pixel 6 + Xiaomi 14", nextRun: "明天 02:00", enabled: true, history: ["今天 02:00 触发 #128", "昨天 02:00 触发 #127 (通过)"] },
    { id: "sch2", projectId: "demo", name: "高频巡检（验收演示）", cron: "*/5 * * * *", tz: "Asia/Shanghai", template: "核心冒烟套件 · Pixel 6", nextRun: "已暂停", enabled: false, history: ["11-30 15:05 通过", "11-30 15:00 通过"] }
  ],
  ciTokens: [
    { id: "tk1", projectId: "demo", name: "Jenkins-Android-Release", preview: "mat_live_8f3a9c", created: "11-22", lastUsed: "昨天 14:20", revoked: false },
    { id: "tk2", projectId: "pay", name: "GitLab-Pay-CI", preview: "mat_live_2d71ea", created: "11-27", lastUsed: "未使用", revoked: false }
  ],
  trend: [
    { label: "#122", score: 94, rate: 96 },
    { label: "#123", score: 98, rate: 100 },
    { label: "#124", score: 88, rate: 92 },
    { label: "#125", score: 79, rate: 89 },
    { label: "#126", score: 96, rate: 98 },
    { label: "#127", score: 100, rate: 100 },
    { label: "#128", score: 45, rate: 67 }
  ]
};
