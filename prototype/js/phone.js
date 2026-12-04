window.MAT_PHONE = (function () {
  const SOM_BY_SCENE = {
    home: [
      { n: 1, x: 46, y: 17, kind: "input", type: "EditText", text: "搜索商品", id: "search_bar", source: "native" },
      { n: 4, x: 83, y: 17, kind: "native", type: "TextView", text: "搜索", id: "search_go", source: "native" },
      { n: 2, x: 50, y: 31, kind: "native", type: "ImageView", text: "双十二促销 Banner", id: "promo_banner", source: "native" },
      { n: 3, x: 48, y: 50, kind: "native", type: "ViewGroup", text: "头戴式降噪耳机 Pro ¥500", id: "goods_card[0]", source: "native" },
      { n: 5, x: 18, y: 92, kind: "native", type: "Tab", text: "首页", id: "nav_home", source: "native" },
      { n: 6, x: 82, y: 92, kind: "native", type: "Tab", text: "我的", id: "nav_mine", source: "native" }
    ],
    result: [
      { n: 1, x: 46, y: 16, kind: "input", type: "EditText", text: "耳机", id: "search_input", source: "native" },
      { n: 2, x: 48, y: 34, kind: "native", type: "ViewGroup", text: "头戴式降噪耳机 Pro ¥500", id: "goods_card[0]", source: "native" },
      { n: 3, x: 48, y: 52, kind: "native", type: "ViewGroup", text: "蓝牙入耳式耳机 ¥256", id: "goods_card[1]", source: "native" }
    ],
    webview: [
      { n: 1, x: 14, y: 10, kind: "native", type: "ImageButton", text: "返回", id: "nav_back", source: "native" },
      { n: 2, x: 50, y: 42, kind: "ocr", type: "OCRText", text: "全场满 300 减 50", id: "-", source: "ocr" },
      { n: 3, x: 50, y: 66, kind: "ocr", type: "OCRText", text: "立即参与", id: "-", source: "ocr" },
      { n: 4, x: 28, y: 54, kind: "grid", type: "GridCell", text: "盲区网格 G4", id: "-", source: "grid" }
    ],
    danger: [
      { n: 1, x: 14, y: 10, kind: "native", type: "ImageButton", text: "返回", id: "nav_back", source: "native" },
      { n: 2, x: 50, y: 82, kind: "native", type: "Button", text: "确认支付（护栏跳过）", id: "pay_confirm", source: "native" }
    ]
  };

  function statusBar() {
    return '<div class="android-sb"><span>10:08</span><div class="notch"></div><span>5G · 92%</span></div>';
  }
  function bottomTabs(activeIdx) {
    const labels = ["首页", "分类", "我的"];
    return '<div class="android-tabs">' + labels.map((l, i) => `<div class="${i === activeIdx ? "on" : ""}">${l}</div>`).join("") + '</div>';
  }

  function innerScene(scene) {
    if (scene === "login") {
      return statusBar() + `
        <div class="android-nav"><span>MAT Demo 登录</span><span style="color:#64748b;font-size:10px">v1.4</span></div>
        <div class="android-body" style="justify-content:center;gap:10px">
          <div style="text-align:center;margin-bottom:6px">
            <div style="width:42px;height:42px;border-radius:12px;background:#0d7a72;color:#fff;margin:0 auto 6px;display:grid;place-items:center;font-weight:800">M</div>
            <b style="font-size:14px">欢迎回到 Demo 商城</b>
          </div>
          <div class="android-search" style="border-radius:8px"><span>demo</span><span style="color:#0d7a72">账号</span></div>
          <div class="android-search" style="border-radius:8px"><span>••••••••</span><span style="color:#64748b">密文</span></div>
          <div style="background:#0d7a72;color:#fff;text-align:center;padding:9px;border-radius:9px;font-weight:700;font-size:12.5px">登录</div>
          <div style="text-align:center;font-size:10.5px;color:#94a3b8">固定测试验证码：123456</div>
        </div>`;
    }
    if (scene === "result") {
      return statusBar() + `
        <div class="android-nav"><span>← 搜索结果</span><span style="font-size:10.5px;color:#0d7a72">综合排序</span></div>
        <div class="android-body">
          <div class="android-search"><span style="color:#0f172a;font-weight:600">耳机</span><span class="go-btn">搜索</span></div>
          <div class="android-item"><div class="android-thumb">PRO</div><div><b>头戴式降噪耳机 Pro</b><div style="font-size:10px;color:#64748b">自营 · 2.4万人付款</div><div class="price">¥500</div></div></div>
          <div class="android-item"><div class="android-thumb">AIR</div><div><b>蓝牙入耳式耳机</b><div style="font-size:10px;color:#64748b">次日达 · 好评 99%</div><div class="price">¥256</div></div></div>
          <div class="android-item"><div class="android-thumb">MAX</div><div><b>运动骨传导耳机</b><div style="font-size:10px;color:#64748b">防水 IP68</div><div class="price">¥319</div></div></div>
        </div>` + bottomTabs(0);
    }
    if (scene === "detail") {
      return statusBar() + `
        <div class="android-nav"><span>← 商品详情</span><span style="font-size:10px;color:#64748b">分享</span></div>
        <div class="android-body">
          <div style="height:122px;border-radius:12px;background:linear-gradient(135deg,#e2e8f0,#cbd5e1);display:grid;place-items:center;font-weight:700;color:#334155">头戴式降噪耳机 Pro</div>
          <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:10px">
            <div style="color:#dc2626;font-weight:800;font-size:16px">¥500</div>
            <b style="font-size:12.5px">头戴式降噪耳机 Pro · 主动降噪 48dB</b>
            <div style="font-size:10.5px;color:#64748b;margin-top:4px">保障：7天无理由 · 极速退款</div>
          </div>
          <div style="margin-top:auto;display:grid;grid-template-columns:1fr 1fr;gap:6px">
            <div style="background:#fef3c7;color:#92400e;text-align:center;padding:8px;border-radius:8px;font-weight:700;font-size:11.5px">加入购物车</div>
            <div style="background:#0d7a72;color:#fff;text-align:center;padding:8px;border-radius:8px;font-weight:700;font-size:11.5px">立即购买</div>
          </div>
        </div>` + bottomTabs(0);
    }
    if (scene === "blank") {
      return statusBar() + `
        <div class="android-nav"><span>← 商品详情</span><span style="font-size:10px;color:#64748b">分享</span></div>
        <div class="android-body">
          <div class="android-blank">
            <div>内容区白屏（ROI 检测命中）<br><span style="font-size:9.5px;font-weight:500">主色占比 99.1% · 边缘密度 0.0004</span></div>
          </div>
        </div>` + bottomTabs(0);
    }
    if (scene === "loading") {
      return statusBar() + `
        <div class="android-nav"><span>← 搜索结果</span></div>
        <div class="android-body" style="justify-content:center;align-items:center;gap:8px">
          <div style="width:28px;height:28px;border:3px solid #cbd5e1;border-top-color:#0d7a72;border-radius:50%"></div>
          <div style="font-size:11.5px;color:#475569;font-weight:600">正在加载中… (已持续 16.2s)</div>
          <div style="font-size:10px;color:#b45309">L1 触发 LONG_LOADING (≥15s)</div>
        </div>` + bottomTabs(0);
    }
    if (scene === "crash") {
      return statusBar() + `
        <div class="android-nav"><span>← 商品详情</span></div>
        <div class="android-body">
          <div class="android-item"><div class="android-thumb">PRO</div><div><b>头戴式降噪耳机 Pro</b><div class="price">¥500</div></div></div>
          <div class="android-crash">
            <div class="android-dialog">
              <b>MAT Demo 屡次停止运行</b>
              <p>java.lang.IllegalStateException: crash_on_submit enabled (DetailActivity.kt:84)</p>
              <div class="dlg-btns"><span>应用信息</span><span>关闭应用</span></div>
            </div>
          </div>
        </div>`;
    }
    if (scene === "popup") {
      return statusBar() + `
        <div class="android-nav"><span>MAT Demo 商城</span></div>
        <div class="android-body">
          <div class="android-search"><span>搜索商品</span><span class="go-btn">搜索</span></div>
          <div class="android-banner"><b>双十二提前购</b><span>每满 300 减 50</span></div>
          <div class="android-crash">
            <div class="android-dialog">
              <b>限时领 100 元大额券</b>
              <p>开屏广告弹窗 · L1 弹窗规则库命中「以后再说」</p>
              <div class="dlg-btns"><span>以后再说</span><span style="color:#dc2626">立即领取</span></div>
            </div>
          </div>
        </div>` + bottomTabs(0);
    }
    if (scene === "webview") {
      return statusBar() + `
        <div class="android-nav"><span>← 双十二主会场 (H5)</span><span style="font-size:10px;color:#d97706">WebView</span></div>
        <div class="android-body">
          <div class="android-webview">
            <div>
              <div style="font-size:10px;color:#b45309;font-weight:700">混合容器盲区 · 占屏 78%</div>
              <b style="font-size:14px;color:#78350f;display:block;margin-top:6px">全场满 300 减 50</b>
              <span style="font-size:10.5px;color:#92400e">无原生子节点 → 已局部启用 OCR + 网格补标</span>
            </div>
            <div style="background:#d97706;color:#fff;text-align:center;padding:9px;border-radius:9px;font-weight:700;font-size:12px">立即参与</div>
          </div>
        </div>` + bottomTabs(0);
    }
    if (scene === "danger" || scene === "pay") {
      return statusBar() + `
        <div class="android-nav"><span>← 确认订单</span><span style="font-size:10px;color:#dc2626">高危护栏</span></div>
        <div class="android-body">
          <div class="android-item"><div class="android-thumb">ORD</div><div><b>待支付订单 ORD-1001</b><div class="price">实付 ¥89.00</div></div></div>
          <div style="background:#fef2f2;border:1px solid #fecaca;border-radius:8px;padding:8px;font-size:10.5px;color:#991b1b">
            护栏监控：探索与 Tier 5 自愈均禁止点击「确认支付 / 免密支付 / 注销」。
          </div>
          <div class="android-pay-btn">确认支付 ¥89.00</div>
        </div>`;
    }
    return statusBar() + `
      <div class="android-nav"><span>MAT Demo 商城</span><span style="font-size:10px;color:#0d7a72">v1.4.0</span></div>
      <div class="android-body">
        <div class="android-search"><span>搜索商品</span><span class="go-btn">搜索</span></div>
        <div class="android-banner"><b>年终数码焕新季</b><span>轮播每 400ms 切换 · u2 空闲 100ms 不阻塞</span></div>
        <div class="android-item"><div class="android-thumb">PRO</div><div><b>头戴式降噪耳机 Pro</b><div style="font-size:10px;color:#64748b">新品热销</div><div class="price">¥500</div></div></div>
        <div class="android-item"><div class="android-thumb">CASE</div><div><b>磁吸防摔手机壳</b><div style="font-size:10px;color:#64748b">多色可选</div><div class="price">¥39</div></div></div>
      </div>` + bottomTabs(0);
  }

  function render(scene, opts = {}) {
    const size = opts.size ? " " + opts.size : "";
    const interactive = opts.interactive ? " interactive" : "";
    const overlays = [];
    if (opts.tap) {
      overlays.push(`<i class="ov-tap" style="left:${opts.tap.x}%;top:${opts.tap.y}%"></i>`);
    }
    (opts.taps || []).forEach((t) => {
      overlays.push(`<i class="ov-tap" style="left:${t.x}%;top:${t.y}%"></i>`);
    });
    if (opts.bbox) {
      const b = opts.bbox;
      overlays.push(`<div class="ov-bbox ${b.tone || ""}" style="left:${b.x}%;top:${b.y}%;width:${b.w}%;height:${b.h}%"></div>`);
    }
    if (opts.swipe) {
      const s = opts.swipe;
      overlays.push(`<svg viewBox="0 0 100 100" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%">
        <defs><marker id="arr" markerWidth="6" markerHeight="6" refX="4" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 Z" fill="#0d7a72"/></marker></defs>
        <line x1="${s.x1}" y1="${s.y1}" x2="${s.x2}" y2="${s.y2}" stroke="#0d7a72" stroke-width="1.4" stroke-dasharray="2.5 1.5" marker-end="url(#arr)"/>
      </svg>`);
    }
    if (opts.showSom) {
      const list = opts.soms || SOM_BY_SCENE[scene] || SOM_BY_SCENE.home;
      list.forEach((m) => {
        overlays.push(`<button type="button" class="ov-som ${m.kind || "native"}" style="left:${m.x}%;top:${m.y}%" data-act="inspect-som" data-som='${JSON.stringify(m).replace(/'/g, "&#39;")}' title="#${m.n} ${m.text}">${m.n}</button>`);
      });
    }
    return `<div class="phone-frame${size}">
      <div class="phone-screen${interactive}" ${opts.screenAttr || ""}>
        ${innerScene(scene)}
        <div class="ov-layer">${overlays.join("")}</div>
      </div>
    </div>`;
  }

  return { render, SOM_BY_SCENE };
})();
