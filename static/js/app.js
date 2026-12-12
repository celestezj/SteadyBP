(function () {
  "use strict";

  var PERIODS = [
    { id: "early", label: "早" },
    { id: "noon", label: "中" },
    { id: "afternoon", label: "下" },
    { id: "evening", label: "晚" }
  ];
  var SOURCES = [
    { id: "L", label: "左臂" },
    { id: "R", label: "右臂" },
    { id: "HR", label: "心率" }
  ];
  var AGGS = [
    { id: "mean", label: "均值" },
    { id: "min", label: "最小值" },
    { id: "max", label: "最大值" },
    { id: "none", label: "平铺", title: "原始测量数据，无缺失拟合填充数据" }
  ];
  var BODY_METRICS = [
    { id: "weight", label: "体重记录表" },
    { id: "waist", label: "腰围记录表" }
  ];
  var COLOR_METRICS = [
    { key: "sys", label: "高压" },
    { key: "dia", label: "低压" },
    { key: "hr", label: "心率" }
  ];
  // Major, clearly distinguishable hues; the current default of each metric is
  // included so the picker always shows a selected swatch.
  var PALETTE = [
    { c: "#d64541", n: "红" },
    { c: "#e67e22", n: "橙" },
    { c: "#f1c40f", n: "黄" },
    { c: "#27ae60", n: "绿" },
    { c: "#16a085", n: "青" },
    { c: "#2e86de", n: "蓝" },
    { c: "#5f27cd", n: "紫" },
    { c: "#e84393", n: "粉" },
    { c: "#8e6e53", n: "棕" },
    { c: "#7f8c8d", n: "灰" },
    { c: "#2c3e50", n: "墨蓝" },
    { c: "#b33771", n: "玫红" }
  ];

  // Plausibility bounds mirrored by the server (app/core/events.py). Error
  // messages name both the field and the accepted range.
  var NUM_LIMITS = {
    sys: { label: "高压", min: 50, max: 300, unit: "mmHg", integer: true },
    dia: { label: "低压", min: 30, max: 200, unit: "mmHg", integer: true },
    hr: { label: "心率", min: 30, max: 250, unit: "bpm", integer: true },
    weight: { label: "体重", min: 20, max: 300, unit: "kg" },
    waist: { label: "腰围", min: 30, max: 250, unit: "cm" }
  };

  function readNumber(input, rule, required) {
    var raw = String(input.value || "").trim();
    if (!raw) {
      return required ? { error: rule.label + "不能为空" } : { value: null };
    }
    var n = Number(raw);
    if (!isFinite(n) || (rule.integer && n !== Math.floor(n)) ||
        n < rule.min || n > rule.max) {
      return {
        error: rule.label + "数值不合法，合法范围 " + rule.min + "-" + rule.max +
          " " + rule.unit
      };
    }
    return { value: n };
  }

  var CURRENT_USER_KEY = "steadybp.currentUser";

  function loadStoredUser() {
    try { return window.localStorage.getItem(CURRENT_USER_KEY); }
    catch (e) { return null; }
  }
  function saveStoredUser(id) {
    try { window.localStorage.setItem(CURRENT_USER_KEY, id); }
    catch (e) { /* storage unavailable: current user falls back to "me" */ }
  }

  // The active user is a frontend choice (per tab, not server state); every API
  // call carries it so the server can scope reads and stamp writes.
  var currentUser = loadStoredUser() || "me";
  var users = [];

  function withUser(url) {
    var sep = url.indexOf("?") === -1 ? "?" : "&";
    return url + sep + "user=" + encodeURIComponent(currentUser);
  }

  function apiGet(url) {
    return fetch(withUser(url)).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, data: j }; }); });
  }
  function apiPost(url, body) {
    return fetch(withUser(url), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, data: j }; }); });
  }
  function apiDelete(url) {
    return fetch(withUser(url), { method: "DELETE" })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, data: j }; }); });
  }
  function toast(msg, isErr) {
    var t = document.getElementById("toast");
    t.textContent = msg;
    t.className = "toast" + (isErr ? " err" : "");
    t.hidden = false;
    clearTimeout(t._timer);
    t._timer = setTimeout(function () { t.hidden = true; }, 2600);
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // Native confirm() can be suppressed by the browser, so destructive actions
  // ask through an in-app dialog that always shows. Cancel is the safe default.
  function showConfirm(message, onConfirm, options) {
    options = options || {};
    var mask = document.createElement("div");
    mask.className = "modal-mask";
    var dialog = document.createElement("div");
    dialog.className = "confirm-dialog";
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.innerHTML =
      "<h3></h3><p></p><div class='confirm-actions'>" +
      "<button type='button' class='ghost' data-confirm='cancel'>取消</button>" +
      "<button type='button' class='danger' data-confirm='ok'></button>" +
      "</div>";
    dialog.querySelector("h3").textContent = options.title || "确认删除";
    dialog.querySelector("p").textContent = message;
    dialog.querySelector("[data-confirm='ok']").textContent =
      options.confirmText || "删除";
    mask.appendChild(dialog);
    document.body.appendChild(mask);
    var prevHtmlOverflow = document.documentElement.style.overflow;
    var prevBodyOverflow = document.body.style.overflow;
    document.documentElement.style.overflow = "hidden";
    document.body.style.overflow = "hidden";

    function close() {
      document.removeEventListener("keydown", onKey);
      if (mask.parentNode) { mask.parentNode.removeChild(mask); }
      document.documentElement.style.overflow = prevHtmlOverflow;
      document.body.style.overflow = prevBodyOverflow;
    }
    function onKey(ev) { if (ev.key === "Escape") { close(); } }
    mask.addEventListener("click", function (ev) {
      if (ev.target === mask) { close(); return; }
      var btn = ev.target.closest ? ev.target.closest("[data-confirm]") : null;
      if (!btn) { return; }
      if (btn.dataset.confirm === "ok") {
        close();
        onConfirm();
      } else {
        close();
      }
    });
    document.addEventListener("keydown", onKey);
    dialog.querySelector("[data-confirm='cancel']").focus();
  }

  // Clipboard API needs a secure context and permission; fall back to the
  // legacy textarea trick so copying still works when it is unavailable.
  function copyPlainText(text) {
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      if (ta.parentNode) { ta.parentNode.removeChild(ta); }
      return ok;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () {
        if (!fallback()) { throw new Error("copy failed"); }
      });
    }
    return new Promise(function (resolve, reject) {
      if (fallback()) { resolve(); } else { reject(new Error("copy failed")); }
    });
  }

  var viewsRoot = document.getElementById("views");
  var navRoot = document.getElementById("nav");
  var viewEls = {};
  var activeId = null;
  var ACTIVE_VIEW_KEY = "steadybp.activeView";

  function loadActiveView() {
    try { return window.localStorage.getItem(ACTIVE_VIEW_KEY); }
    catch (e) { return null; }
  }

  function saveActiveView(id) {
    try { window.localStorage.setItem(ACTIVE_VIEW_KEY, id); }
    catch (e) { /* storage unavailable: fall back to default tab */ }
  }

  // ---- renderers registered per module id ----
  var renderers = {
    data_log: renderRecord,
    checkin: renderCheckin,
    analysis: renderAnalysis,
    sync: renderSync
  };

  function showModule(id) {
    activeId = id;
    saveActiveView(id);
    viewsRoot.classList.toggle("wide", id === "analysis");
    Array.prototype.forEach.call(navRoot.children, function (btn) {
      btn.classList.toggle("active", btn.dataset.id === id);
    });
    Object.keys(viewEls).forEach(function (vid) {
      viewEls[vid].classList.toggle("active", vid === id);
    });
  }

  function buildNav(modules) {
    navRoot.innerHTML = "";
    modules.slice().sort(function (a, b) {
      var oa = a.nav ? a.nav.order : 99;
      var ob = b.nav ? b.nav.order : 99;
      return oa - ob;
    }).forEach(function (m) {
      var el = document.createElement("div");
      el.className = "view";
      viewsRoot.appendChild(el);
      viewEls[m.id] = el;
      var btn = document.createElement("button");
      btn.textContent = m.nav ? m.nav.label : m.name;
      btn.dataset.id = m.id;
      btn.addEventListener("click", function () {
        showModule(m.id);
        renderModule(m.id, viewEls[m.id]);
      });
      navRoot.appendChild(btn);
    });
  }

  function renderModule(id, el) {
    var fn = renderers[id];
    if (!fn) {
      el.innerHTML = '<div class="card"><h2>' + escapeHtml(id) + '</h2>' +
        '<p class="muted">该模块未提供前端渲染器（已通过 manifest 注册导航）。</p></div>';
      return;
    }
    fn(el);
  }

  // ---------------- 记录 ----------------
  function renderRecord(el) {
    el.innerHTML =
      '<div class="card"><h2>记录血压读数</h2>' +
      '<div class="row">' +
      '<label class="field">手臂<select id="rd-arm"><option value="L">左臂</option><option value="R">右臂</option></select></label>' +
      '<label class="field">高压<input id="rd-sys" type="number" placeholder="131"></label>' +
      '<label class="field">低压<input id="rd-dia" type="number" placeholder="94"></label>' +
      '<label class="field">心率(可选)<input id="rd-hr" type="number" placeholder="76"></label>' +
      '<label class="field">时间<input id="rd-ts" type="datetime-local"></label>' +
      '<button class="primary" id="rd-save">保存</button>' +
      '</div></div>' +
      '<div class="card"><h2>记录体重 / 腰围</h2>' +
      '<div class="row">' +
      '<label class="field">体重(kg)<input id="bd-weight" type="number" step="0.1"></label>' +
      '<label class="field">腰围(cm)<input id="bd-waist" type="number" step="0.1"></label>' +
      '<label class="field">时间<input id="bd-ts" type="datetime-local"></label>' +
      '<button class="primary" id="bd-save">保存</button>' +
      '</div></div>' +
      '<div class="card"><h2>最近记录</h2><div id="recent" class="muted">加载中…</div></div>';

    el.querySelector("#rd-save").addEventListener("click", function () {
      var sys = readNumber(el.querySelector("#rd-sys"), NUM_LIMITS.sys, true);
      if (sys.error) { toast(sys.error, true); return; }
      var dia = readNumber(el.querySelector("#rd-dia"), NUM_LIMITS.dia, true);
      if (dia.error) { toast(dia.error, true); return; }
      var hr = readNumber(el.querySelector("#rd-hr"), NUM_LIMITS.hr, false);
      if (hr.error) { toast(hr.error, true); return; }
      var body = {
        arm: el.querySelector("#rd-arm").value,
        sys: sys.value,
        dia: dia.value
      };
      if (hr.value !== null) { body.hr = hr.value; }
      var ts = el.querySelector("#rd-ts").value;
      if (ts) { body.ts = ts; }
      apiPost("/api/readings", body).then(function (res) {
        if (!res.ok) { toast(res.data.error || "保存失败", true); return; }
        toast("读数已保存");
        loadRecent(el);
      });
    });

    el.querySelector("#bd-save").addEventListener("click", function () {
      var weight = readNumber(el.querySelector("#bd-weight"), NUM_LIMITS.weight, false);
      if (weight.error) { toast(weight.error, true); return; }
      var waist = readNumber(el.querySelector("#bd-waist"), NUM_LIMITS.waist, false);
      if (waist.error) { toast(waist.error, true); return; }
      if (weight.value === null && waist.value === null) {
        toast("体重、腰围至少填写一项", true);
        return;
      }
      var body = {};
      if (weight.value !== null) { body.weight = weight.value; }
      if (waist.value !== null) { body.waist = waist.value; }
      var ts = el.querySelector("#bd-ts").value;
      if (ts) { body.ts = ts; }
      apiPost("/api/body", body).then(function (res) {
        if (!res.ok) { toast(res.data.error || "保存失败", true); return; }
        toast("已保存");
        loadRecent(el);
      });
    });

    // Deletions are append-only tombstones on the server; the row disappears on
    // the next read, and analysis/check-in stop counting the record too.
    el.querySelector("#recent").addEventListener("click", function (ev) {
      var btn = ev.target.closest ? ev.target.closest(".del-btn") : null;
      if (!btn) { return; }
      var label = btn.parentNode && btn.parentNode.querySelector("span");
      var detail = label ? label.textContent : "";
      showConfirm("确定删除这条记录？" + (detail ? "\n" + detail : ""),
        function () {
          apiDelete("/api/log/" + encodeURIComponent(btn.dataset.id))
            .then(function (res) {
              if (!res.ok) {
                toast(res.data.error || "删除失败", true);
                return;
              }
              toast("已删除");
              loadRecent(el);
            });
        });
    });

    loadRecent(el);
  }

  function loadRecent(el) {
    apiGet("/api/log").then(function (res) {
      var events = (res.data.events || []).filter(function (e) {
        return e.type === "reading" || e.type === "body";
      }).slice(-15).reverse();
      if (!events.length) { el.querySelector("#recent").textContent = "暂无记录"; return; }
      var rows = events.map(function (e) {
        var text;
        if (e.type === "reading") {
          text = escapeHtml(e.ts) + " · " +
            (e.arm === "L" ? "左臂" : "右臂") + " · " + e.sys + "/" + e.dia +
            (e.hr ? " · 心率 " + e.hr : "");
        } else {
          text = escapeHtml(e.ts) + " · 体重 " +
            (e.weight || "-") + " · 腰围 " + (e.waist || "-");
        }
        return "<div class='checkitem recent-item'><span>" + text +
          "</span><button type='button' class='del-btn' data-id='" +
          escapeHtml(e.id) + "'>删除</button></div>";
      }).join("");
      el.querySelector("#recent").innerHTML = rows;
    });
  }

  // ---------------- 打卡 ----------------
  var ckMonth = null;
  var ckMonthPinned = false;
  var ckHistoryDays = [];
  var ckHistoryChart = null;
  var ckHistoryResize = null;
  var ckScoreCfg = {
    weights: { must: 3, bonus: 2, weekly: 1 },
    streak_bonus: { a1: 3, a2: 6, a3: 12, a4: 24, a5: 48, a6: 8, a7: 60 }
  };

  function ckPad(n) { return (n < 10 ? "0" : "") + n; }

  function ckTodayStr() {
    var d = new Date();
    return d.getFullYear() + "-" + ckPad(d.getMonth() + 1) + "-" + ckPad(d.getDate());
  }

  function ckMonthOf(dateStr) { return String(dateStr || "").slice(0, 7); }

  function ckShiftMonth(month, delta) {
    var parts = (month || ckMonthOf(ckTodayStr())).split("-");
    var y = parseInt(parts[0], 10);
    var m = parseInt(parts[1], 10) + delta;
    while (m < 1) { m += 12; y -= 1; }
    while (m > 12) { m -= 12; y += 1; }
    return y + "-" + ckPad(m);
  }

  function renderCheckin(el) {
    disposeCkHistory();
    el.innerHTML =
      '<div class="ck-layout">' +
        '<div class="card">' +
          '<div id="ck-stats" class="stats"></div>' +
          '<div id="ck-body" class="muted">加载中…</div>' +
        '</div>' +
        '<div class="card ck-cal-card">' +
          '<div class="ck-cal-head">' +
            '<button type="button" class="ghost" id="ck-prev" aria-label="上个月">‹</button>' +
            '<span id="ck-month-label"></span>' +
            '<button type="button" class="ghost" id="ck-next" aria-label="下个月">›</button>' +
          '</div>' +
          '<div id="ck-cal" class="ck-cal muted">加载中…</div>' +
          '<div class="ck-history">' +
            '<div class="ck-history-head">' +
              '<span>历史打卡分值</span>' +
              '<span class="muted">双击查看大图</span>' +
            '</div>' +
            '<div id="ck-history-chart" class="ck-history-chart" ' +
              'title="双击大图预览"></div>' +
          '</div>' +
        '</div>' +
      '</div>';
    el.querySelector("#ck-prev").addEventListener("click", function () {
      ckMonth = ckShiftMonth(ckMonth, -1);
      ckMonthPinned = true;
      loadCheckin(el);
    });
    el.querySelector("#ck-next").addEventListener("click", function () {
      ckMonth = ckShiftMonth(ckMonth, 1);
      ckMonthPinned = true;
      loadCheckin(el);
    });
    el.querySelector("#ck-history-chart").addEventListener("dblclick", function (ev) {
      ev.preventDefault();
      openCkHistoryZoom();
    });
    loadCheckin(el);
  }

  function loadCheckin(el) {
    apiGet("/api/checkin").then(function (res) {
      if (!res.ok) {
        toast(res.data.error || "打卡数据加载失败", true);
        return;
      }
      var data = res.data;
      var status = data.status;
      if (!ckMonth || !ckMonthPinned) { ckMonth = ckMonthOf(status.date); }
      var month = ckMonth;
      renderCkStats(el, status);
      renderCkList(el, status, data.weekly, data.note);
      apiGet("/api/checkin/calendar?month=" + encodeURIComponent(month))
        .then(function (calRes) {
          if (month !== ckMonth) { return; }
          if (!calRes.ok) {
            toast(calRes.data.error || "日历加载失败", true);
            return;
          }
          renderCkCalendar(el, status, calRes.data.days, month);
        }, function () { toast("日历加载失败", true); });
      apiGet("/api/checkin/history").then(function (histRes) {
        if (!histRes.ok) {
          toast(histRes.data.error || "历史分值加载失败", true);
          return;
        }
        renderCkHistory(el, histRes.data.days, {
          weights: histRes.data.weights,
          streak_bonus: histRes.data.streak_bonus
        });
      }, function () { toast("历史分值加载失败", true); });
    }, function () { toast("打卡数据加载失败", true); });
  }

  function renderCkStats(el, status) {
    var bonus = Number(status.bonus) || 0;
    var total = (Number(status.score) || 0) + bonus;
    el.querySelector("#ck-stats").innerHTML =
      "<div class='stat'>达标 <b>" + (status.achieved ? "是" : "否") + "</b></div>" +
      "<div class='stat'>连续 <b>" + status.streak + "</b> 天</div>" +
      "<div class='stat'>今日完成 <b>" + status.done.length + "</b> 项</div>" +
      "<div class='stat'>今日分值 <b>" + ckFmtScore(total) + "</b></div>" +
      "<div class='stat'>奖励 <b>" + ckFmtScore(bonus) + "</b></div>" +
      "<div class='stat'>日期 <b>" + escapeHtml(status.date) + "</b></div>";
  }

  function renderCkCalendar(el, status, days, month) {
    var y = parseInt(month.slice(0, 4), 10);
    var m = parseInt(month.slice(5, 7), 10);
    el.querySelector("#ck-month-label").textContent = y + "年" + m + "月";
    var checked = {};
    (days || []).forEach(function (d) { checked[d.date] = d; });
    var lead = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    var total = new Date(y, m, 0).getDate();
    var week = ["一", "二", "三", "四", "五", "六", "日"];
    var html = "<div class='ck-weekhead'>";
    week.forEach(function (w) { html += "<span>" + w + "</span>"; });
    html += "</div><div class='ck-grid'>";
    for (var i = 0; i < lead; i++) {
      html += "<span class='ck-day empty'></span>";
    }
    for (var dnum = 1; dnum <= total; dnum++) {
      var ds = y + "-" + ckPad(m) + "-" + ckPad(dnum);
      var info = checked[ds];
      var cls = "ck-day";
      if (info) { cls += " checked" + (info.achieved ? " achieved" : ""); }
      if (ds === status.date) { cls += " today"; }
      html += "<span class='" + cls + "'" +
        (info ? " data-date='" + ds + "' role='button' tabindex='0'" : "") +
        ">" + dnum + "</span>";
    }
    html += "</div>";
    var cal = el.querySelector("#ck-cal");
    cal.className = "ck-cal";
    cal.innerHTML = html;
    cal.onclick = function (ev) {
      var cell = ev.target.closest ? ev.target.closest(".ck-day[data-date]") : null;
      if (cell) { openCheckinDetail(cell.getAttribute("data-date")); }
    };
    cal.onkeydown = function (ev) {
      if (ev.key !== "Enter" && ev.key !== " ") { return; }
      var cell = ev.target.closest ? ev.target.closest(".ck-day[data-date]") : null;
      if (cell) {
        ev.preventDefault();
        openCheckinDetail(cell.getAttribute("data-date"));
      }
    };
  }

  function ckFmtScore(value) {
    var n = Number(value) || 0;
    return Math.round(n * 10) / 10;
  }

  function disposeCkHistory() {
    if (ckHistoryChart) {
      ckHistoryChart.dispose();
      ckHistoryChart = null;
    }
    if (ckHistoryResize) {
      window.removeEventListener("resize", ckHistoryResize);
      ckHistoryResize = null;
    }
  }

  function ckHistoryStatus(day) {
    if (!day.done_count && !day.doneCount) { return "未打卡"; }
    return day.achieved ? "达标" : "未达标";
  }

  function ckDayTotal(day) {
    return (Number(day.score) || 0) + (Number(day.bonus) || 0);
  }

  function ckHistoryOption(days, big) {
    var dates = days.map(function (d) { return d.date; });
    var baseData = days.map(function (d) {
      var color = "transparent";
      if (d.score > 0) {
        color = d.achieved ? "#2f7dd0" : "#9ccdf5";
      }
      return { value: d.score, itemStyle: { color: color } };
    });
    var bonusData = days.map(function (d) {
      var value = d.bonus || 0;
      return { value: value,
               itemStyle: { color: value > 0 ? "#1a9850" : "transparent" } };
    });
    var option = {
      animation: false,
      legend: big
        ? { top: 0, data: ["基础分", "奖励分"] }
        : { show: false },
      grid: big
        ? { left: 48, right: 18, top: 26, bottom: 56 }
        : { left: 32, right: 4, top: 6, bottom: 20 },
      xAxis: {
        type: "category",
        data: dates,
        axisTick: { show: false },
        axisLabel: {
          fontSize: 10,
          formatter: function (v) { return v.slice(5); }
        }
      },
      yAxis: {
        type: "value",
        min: 0,
        minInterval: 1,
        axisLabel: { fontSize: 10 }
      },
      series: [{
        type: "bar",
        name: "基础分",
        stack: "total",
        itemStyle: { color: "#2f7dd0" },
        data: baseData,
        barMaxWidth: big ? 22 : 6,
        silent: !big
      }, {
        type: "bar",
        name: "奖励分",
        stack: "total",
        itemStyle: { color: "#1a9850" },
        data: bonusData,
        barMaxWidth: big ? 22 : 6,
        silent: !big
      }]
    };
    if (!big) {
      option.tooltip = { show: false };
      return option;
    }
    option.tooltip = {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: function (params) {
        var p = params && params[0];
        if (!p) { return ""; }
        var d = days[p.dataIndex] || {};
        return "<b>" + p.name + "</b><br/>基础分：" +
          ckFmtScore(d.score) + "<br/>奖励分：" +
          ckFmtScore(d.bonus) + "<br/>合计：" +
          ckFmtScore(ckDayTotal(d)) + "<br/>" + ckHistoryStatus(d);
      }
    };
    var n = days.length;
    var shown = Math.min(n, 90);
    var startPct = n > shown ? (1 - shown / n) * 100 : 0;
    option.dataZoom = [
      { type: "inside", start: startPct, end: 100 },
      { type: "slider", start: startPct, end: 100, height: 16, bottom: 6 }
    ];
    return option;
  }

  function renderCkHistory(el, days, cfg) {
    ckHistoryDays = days || [];
    if (cfg && cfg.weights && cfg.streak_bonus) {
      ckScoreCfg = cfg;
    }
    var host = el.querySelector("#ck-history-chart");
    if (!host) { return; }
    if (!ckHistoryDays.length) {
      disposeCkHistory();
      host.innerHTML = "<p class='ck-history-empty muted'>暂无打卡记录</p>";
      return;
    }
    if (ckHistoryChart && ckHistoryChart.getDom() !== host) {
      disposeCkHistory();
    }
    if (!ckHistoryChart) {
      host.innerHTML = "";
      ckHistoryChart = echarts.init(host);
      ckHistoryResize = function () {
        if (ckHistoryChart) { ckHistoryChart.resize(); }
      };
      window.addEventListener("resize", ckHistoryResize);
    }
    ckHistoryChart.setOption(ckHistoryOption(ckHistoryDays, false), true);
    // The card can settle after the first paint; resize to its final width.
    ckHistoryChart.resize();
  }

  function ckHelpHtml() {
    var w = ckScoreCfg.weights || {};
    var a = ckScoreCfg.streak_bonus || {};
    var must = ckFmtScore(w.must);
    var bonus = ckFmtScore(w.bonus);
    var weekly = ckFmtScore(w.weekly);
    var a1 = ckFmtScore(a.a1);
    var a2 = ckFmtScore(a.a2);
    var a3 = ckFmtScore(a.a3);
    var a4 = ckFmtScore(a.a4);
    var a5 = ckFmtScore(a.a5);
    var a6 = ckFmtScore(a.a6);
    var a7 = ckFmtScore(a.a7);
    var day9 = ckFmtScore(Number(a.a1) + 2);
    return "<div class='ck-help-head'><h4>计分规则</h4>" +
        "<button type='button' class='ck-help-close' aria-label='关闭'>×</button>" +
      "</div>" +
      "<h5>基础分</h5>" +
      "<ul>" +
        "<li>每完成一个打卡项，按分组权重计分：必做 <b>" + must +
          "</b> 分、加分 <b>" + bonus + "</b> 分、每周 <b>" + weekly +
          "</b> 分。</li>" +
        "<li>当天完成项的分值相加即为基础分；必做项全部完成才算「达标」，" +
          "部分完成为「未达标」。</li>" +
      "</ul>" +
      "<h5>奖励分（连续达标）</h5>" +
      "<ul>" +
        "<li>连续达标指连续多天每天都达标；任何一天未达标（含部分打卡或" +
          "空白日），当天奖励为 <b>0</b>，次日从第 1 天重新计算。</li>" +
        "<li>连续第 1–6 天：<b>0</b> 分；第 7 天：<b>+" + a1 +
          "</b> 分。</li>" +
        "<li>第 8 天起，每天在上一天基础上累加当日斜率：第 1 年每天 " +
          "<b>+1</b>，满 1 年后每天 <b>+2</b>，第 3 年起每天 <b>+3</b>，" +
          "之后每满 1 年再 +1（例如第 9 天累计奖励 = " + a1 +
          " + 1 + 1 = " + day9 + " 分）。</li>" +
        "<li>里程碑按自然日历从连续起点起算，达成当天额外叠加：满 1 个月 " +
          "<b>+" + a2 + "</b> 分、满 3 个月 <b>+" + a3 +
          "</b> 分、满 6 个月 <b>+" + a4 + "</b> 分、满 12 个月（1 年）" +
          "<b>+" + a5 + "</b> 分。</li>" +
        "<li>满 1 年后，每满 1 个自然月再 <b>+" + a6 +
          "</b> 分，每满 1 个自然年再 <b>+" + a7 +
          "</b> 分；同一天同时满足则两项叠加。</li>" +
        "<li>奖励分按天累计记录，因此柱状图中绿色部分会随连续天数升高，" +
          "断签后归零。</li>" +
      "</ul>" +
      "<h5>图表</h5>" +
      "<ul>" +
        "<li>底部蓝色为当天基础分：<span class='ck-swatch ok'></span>" +
          "深蓝 = 达标，<span class='ck-swatch part'></span>浅蓝 = 部分完成。</li>" +
        "<li>顶部绿色为当天累计奖励分：<span class='ck-swatch bonus'></span>" +
          "绿色 = 有奖励。</li>" +
      "</ul>" +
      "<p class='ck-help-note muted'>数值取自当前配置，可在项目根 " +
        "config.json 的 checkin_weights 与 checkin_streak_bonus 中调整。</p>";
  }

  function openCkHistoryZoom() {
    if (!ckHistoryDays.length) { return; }
    if (document.querySelector(".chart-zoom-mask")) { return; }
    var mask = document.createElement("div");
    mask.className = "chart-zoom-mask";
    var panel = document.createElement("div");
    panel.className = "chart-zoom";
    var title = document.createElement("h3");
    title.className = "ck-zoom-title";
    title.innerHTML = "<span>历史打卡分值</span>" +
      "<button type='button' class='ck-help-toggle' title='查看计分规则'" +
      " aria-label='查看计分规则' aria-expanded='false'>?</button>";
    var helpBtn = title.querySelector(".ck-help-toggle");
    var help = document.createElement("div");
    help.className = "ck-help";
    help.hidden = true;
    help.innerHTML = ckHelpHtml();
    var readout = document.createElement("div");
    readout.className = "ck-zoom-readout muted";
    readout.textContent = "悬停查看日期与分值，单击固定显示";
    var box = document.createElement("div");
    box.className = "chart-box";
    panel.appendChild(title);
    panel.appendChild(help);
    panel.appendChild(readout);
    panel.appendChild(box);
    mask.appendChild(panel);
    document.body.appendChild(mask);

    var prevHtmlOverflow = document.documentElement.style.overflow;
    var prevBodyOverflow = document.body.style.overflow;
    document.documentElement.style.overflow = "hidden";
    document.body.style.overflow = "hidden";

    var chart = echarts.init(box);
    chart.setOption(ckHistoryOption(ckHistoryDays, true), true);
    chart.resize();
    chart.on("click", function (params) {
      if (!params || params.dataIndex == null) { return; }
      var d = ckHistoryDays[params.dataIndex];
      if (!d) { return; }
      readout.textContent = d.date +
        " · 基础 " + ckFmtScore(d.score) +
        " · 奖励 " + ckFmtScore(d.bonus) +
        " · 合计 " + ckFmtScore(ckDayTotal(d)) +
        " · " + ckHistoryStatus(d);
      readout.className = "ck-zoom-readout";
    });

    var onResize = function () { chart.resize(); };
    window.addEventListener("resize", onResize);
    function setHelp(open) {
      help.hidden = !open;
      helpBtn.setAttribute("aria-expanded", open ? "true" : "false");
    }
    helpBtn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      setHelp(help.hidden);
    });
    help.querySelector(".ck-help-close").addEventListener("click", function () {
      setHelp(false);
    });
    function close() {
      window.removeEventListener("resize", onResize);
      document.removeEventListener("keydown", onKey);
      chart.dispose();
      if (mask.parentNode) { mask.parentNode.removeChild(mask); }
      document.documentElement.style.overflow = prevHtmlOverflow;
      document.body.style.overflow = prevBodyOverflow;
    }
    function onKey(ev) {
      if (ev.key !== "Escape") { return; }
      if (!help.hidden) { setHelp(false); return; }
      close();
    }
    mask.addEventListener("click", function (ev) {
      if (ev.target === mask) { close(); }
    });
    document.addEventListener("keydown", onKey);
  }

  function ckSetBusy(body, busy) {
    body.querySelectorAll("input,button").forEach(function (node) {
      node.disabled = busy;
    });
  }

  function renderCkList(el, status, weekly, note) {
    var groupNames = { must: "必做", bonus: "加分", weekly: "每周" };
    var weekDone = {};
    ((weekly && weekly.items) || []).forEach(function (it) {
      if (it.done) { weekDone[it.id] = true; }
    });
    var html = "";
    ["must", "bonus", "weekly"].forEach(function (g) {
      html += "<div class='group-title'>" + groupNames[g] + "</div>";
      (status.groups[g] || []).forEach(function (it) {
        html += "<div class='checkitem ck-row" + (it.done ? " done" : "") + "'>" +
          "<label class='ck-label'><input type='checkbox' data-item='" +
            escapeHtml(it.id) + "'" + (it.done ? " checked" : "") + "> " +
            escapeHtml(it.label) + "</label>" +
          (g === "weekly" && weekDone[it.id] ?
            "<span class='ck-badge'>本周已完成</span>" : "") +
          "<button type='button' class='ck-remove' data-item='" +
            escapeHtml(it.id) + "'>移除</button>" +
          "</div>";
      });
      html += "<div class='ck-add'><input type='text' maxlength='40' data-group='" +
        g + "' placeholder='添加" + groupNames[g] + "项'>" +
        "<button type='button' class='ghost' data-add='" + g + "'>添加</button></div>";
    });
    html += "<div class='group-title'>今日备注</div>" +
      "<div class='ck-note'>" +
        "<textarea class='ck-note-input' rows='3' maxlength='200' " +
          "placeholder='记录今天的感受、饮食或其他情况'></textarea>" +
        "<button type='button' class='ghost ck-note-save'>保存备注</button>" +
      "</div>";
    var body = el.querySelector("#ck-body");
    body.className = "";
    body.innerHTML = html;

    var noteInput = body.querySelector(".ck-note-input");
    var noteSave = body.querySelector(".ck-note-save");
    noteInput.value = note || "";
    noteSave.addEventListener("click", function () {
      var text = noteInput.value.trim();
      ckSetBusy(body, true);
      apiPost("/api/checkin/note", { text: text }).then(function (r) {
        ckSetBusy(body, false);
        if (!r.ok) {
          toast(r.data.error || "备注保存失败", true);
          return;
        }
        noteInput.value = r.data.note || "";
        toast("备注已保存");
      }, function () {
        ckSetBusy(body, false);
        toast("网络错误，备注保存失败", true);
      });
    });

    body.querySelectorAll("input[type=checkbox]").forEach(function (cb) {
      cb.addEventListener("change", function () {
        ckSetBusy(body, true);
        apiPost("/api/checkin/toggle", {
          item: cb.dataset.item, done: cb.checked
        }).then(function (r) {
          if (!r.ok) {
            cb.checked = !cb.checked;
            ckSetBusy(body, false);
            toast(r.data.error || "保存失败", true);
            return;
          }
          loadCheckin(el);
        }, function () {
          cb.checked = !cb.checked;
          ckSetBusy(body, false);
          toast("网络错误，保存失败", true);
        });
      });
    });

    body.querySelectorAll(".ck-remove").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var labelEl = btn.parentNode && btn.parentNode.querySelector(".ck-label");
        var label = labelEl ? labelEl.textContent.trim() : "";
        showConfirm("确定移除这个打卡项？" + (label ? "\n" + label : ""),
          function () {
            ckSetBusy(body, true);
            apiDelete("/api/checkin/items/" + encodeURIComponent(btn.dataset.item))
              .then(function (r) {
                if (!r.ok) {
                  ckSetBusy(body, false);
                  toast(r.data.error || "移除失败", true);
                  return;
                }
                loadCheckin(el);
              }, function () {
                ckSetBusy(body, false);
                toast("网络错误，移除失败", true);
              });
          },
          { title: "确认移除", confirmText: "移除" });
      });
    });

    body.querySelectorAll(".ck-add").forEach(function (row) {
      var input = row.querySelector("input");
      function submit() {
        var label = input.value.trim();
        if (!label) { input.focus(); return; }
        ckSetBusy(body, true);
        apiPost("/api/checkin/items", {
          group: input.dataset.group, label: label
        }).then(function (r) {
          if (!r.ok) {
            ckSetBusy(body, false);
            toast(r.data.error || "添加失败", true);
            return;
          }
          loadCheckin(el);
        }, function () {
          ckSetBusy(body, false);
          toast("网络错误，添加失败", true);
        });
      }
      row.querySelector("button").addEventListener("click", submit);
      input.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); submit(); }
      });
    });
  }

  function openCheckinDetail(dateStr) {
    apiGet("/api/checkin?date=" + encodeURIComponent(dateStr)).then(function (res) {
      if (!res.ok) {
        toast(res.data.error || "无法读取当日打卡", true);
        return;
      }
      var status = res.data.status;
      var groupNames = { must: "必做", bonus: "加分", weekly: "每周" };
      var html = "<div class='ck-detail' role='dialog' aria-modal='true'>" +
        "<div class='ck-detail-head'><h3>打卡详情 · " +
          escapeHtml(status.date) + "</h3>" +
          "<button type='button' class='sync-close' id='ck-detail-close' " +
            "aria-label='关闭'>×</button></div>" +
        "<div class='ck-detail-body'>" +
        "<div class='ck-detail-sum'>" +
          (status.achieved ? "必做全部完成" : "必做项未全部完成") +
          " · 共完成 " + status.done.length + " 项 · 分值 " +
          ckFmtScore((Number(status.score) || 0) +
                     (Number(status.bonus) || 0)) +
          "（基础 " + ckFmtScore(status.score) +
          " + 奖励 " + ckFmtScore(status.bonus) + "）</div>";
      ["must", "bonus", "weekly"].forEach(function (g) {
        html += "<div class='group-title'>" + groupNames[g] + "</div>";
        (status.groups[g] || []).forEach(function (it) {
          var missed = g === "must" && !it.done;
          html += "<label class='checkitem" + (it.done ? " done" : "") +
            (missed ? " missed" : "") + "'>" +
            "<input type='checkbox' disabled" + (it.done ? " checked" : "") + "> " +
            escapeHtml(it.label) + "</label>";
        });
      });
      html += "<div class='group-title'>备注</div>" +
        "<div class='ck-detail-note'>" +
        escapeHtml(res.data.note || "") + "</div>";
      html += "</div></div>";
      var mask = document.createElement("div");
      mask.className = "modal-mask";
      mask.innerHTML = html;
      document.body.appendChild(mask);
      // Lock background scrolling while the dialog is open. Both html and
      // body are locked because either can be the scrolling box depending on
      // the browser.
      var prevHtmlOverflow = document.documentElement.style.overflow;
      var prevBodyOverflow = document.body.style.overflow;
      document.documentElement.style.overflow = "hidden";
      document.body.style.overflow = "hidden";
      function onWheel(ev) {
        var dlg = mask.firstElementChild;
        var body = dlg && dlg.querySelector(".ck-detail-body");
        if (body && body.contains(ev.target)) {
          var max = body.scrollHeight - body.clientHeight;
          if (max > 0 && ((ev.deltaY < 0 && body.scrollTop > 0) ||
                          (ev.deltaY > 0 && body.scrollTop < max))) {
            return;
          }
        }
        ev.preventDefault();
      }
      mask.addEventListener("wheel", onWheel, { passive: false });
      function close() {
        document.documentElement.style.overflow = prevHtmlOverflow;
        document.body.style.overflow = prevBodyOverflow;
        if (mask.parentNode) { mask.parentNode.removeChild(mask); }
        document.removeEventListener("keydown", onKey);
      }
      function onKey(ev) { if (ev.key === "Escape") { close(); } }
      mask.addEventListener("click", function (ev) {
        if (ev.target === mask) { close(); }
      });
      mask.querySelector("#ck-detail-close").addEventListener("click", close);
      document.addEventListener("keydown", onKey);
    }, function () { toast("无法读取当日打卡", true); });
  }

  // ---------------- 分析 ----------------
  var analysisState = {
    periods: ["early", "noon", "afternoon", "evening"],
    sources: ["L", "R"],
    aggregations: ["mean"],
    cross: false,
    fit: false,
    degree: 2,
    refLines: true,
    body: [],
    colors: {
      sys: BPCharts.COLORS.sys,
      dia: BPCharts.COLORS.dia,
      hr: BPCharts.COLORS.hr
    },
    result: null
  };
  var analysisSeq = 0;

  // Degree 0 is valid (straight-line gap fill); `parseInt(x) || 2` would lose it.
  function parseDegree(value) {
    var n = parseInt(value, 10);
    if (isNaN(n)) { return 2; }
    return Math.max(0, Math.min(6, n));
  }

  // Analysis parameters survive a reload via localStorage. Restored values are
  // validated against the current option lists, so a stale or hand-edited entry
  // can never put the sidebar into a state the UI cannot represent.
  var ANALYSIS_STORE_KEY = "steadybp.analysisParams";

  function loadAnalysisParams() {
    var raw;
    try { raw = window.localStorage.getItem(ANALYSIS_STORE_KEY); }
    catch (e) { return; }
    if (!raw) { return; }
    var saved;
    try { saved = JSON.parse(raw); }
    catch (e) { return; }
    if (!saved || typeof saved !== "object") { return; }

    function pickArray(value, defs) {
      if (!Array.isArray(value)) { return null; }
      var ids = defs.map(function (d) { return d.id; });
      var out = value.filter(function (v) { return ids.indexOf(v) >= 0; });
      return out.length === value.length ? out : null;
    }

    var periods = pickArray(saved.periods, PERIODS);
    if (periods) { analysisState.periods = periods; }
    var sources = pickArray(saved.sources, SOURCES);
    if (sources) { analysisState.sources = sources; }
    // "none" (平铺) is stored as an empty aggregation list, never as an id.
    var aggs = pickArray(saved.aggregations, AGGS.filter(function (d) { return d.id !== "none"; }));
    if (aggs) { analysisState.aggregations = aggs; }
    // Body charts replace the BP view and lock the BP-only controls; restore
    // only metric ids the UI can actually render.
    var body = pickArray(saved.body, BODY_METRICS);
    if (body) { analysisState.body = body; }
    if (typeof saved.cross === "boolean") { analysisState.cross = saved.cross; }
    if (typeof saved.fit === "boolean") { analysisState.fit = saved.fit; }
    if (typeof saved.refLines === "boolean") { analysisState.refLines = saved.refLines; }
    if (typeof saved.degree === "number" && saved.degree >= 0 && saved.degree <= 6) {
      analysisState.degree = Math.floor(saved.degree);
    }
    if (saved.colors && typeof saved.colors === "object") {
      ["sys", "dia", "hr"].forEach(function (key) {
        var c = saved.colors[key];
        if (typeof c === "string" && /^#[0-9a-fA-F]{6}$/.test(c)) {
          analysisState.colors[key] = c;
        }
      });
    }
  }

  function saveAnalysisParams() {
    try {
      window.localStorage.setItem(ANALYSIS_STORE_KEY, JSON.stringify({
        periods: analysisState.periods,
        sources: analysisState.sources,
        aggregations: analysisState.aggregations,
        cross: analysisState.cross,
        fit: analysisState.fit,
        degree: analysisState.degree,
        refLines: analysisState.refLines,
        body: analysisState.body,
        colors: analysisState.colors
      }));
    } catch (e) { /* storage unavailable: parameters still work this session */ }
  }

  loadAnalysisParams();

  function chips(defs, selected, cls) {
    return defs.map(function (d) {
      var on = selected.indexOf(d.id) >= 0;
      return "<label class='chip'><input type='checkbox' class='" + cls +
        "' value='" + d.id + "' " + (on ? "checked" : "") + "> " + d.label + "</label>";
    }).join("");
  }

  function radioChips(defs, selectedOne, cls) {
    return defs.map(function (d) {
      var on = d.id === selectedOne;
      var title = d.title ? " title='" + d.title + "'" : "";
      return "<label class='chip'" + title + "><input type='radio' name='" + cls + "' class='" + cls +
        "' value='" + d.id + "' " + (on ? "checked" : "") + "> " + d.label + "</label>";
    }).join("");
  }

  // Body charts only support the fit controls; every BP-only knob is disabled
  // and dimmed so it is obvious the current selection ignores it.
  function updateFilterDisabled(el) {
    var on = analysisState.body.length > 0;
    ["g-periods", "g-sources", "g-aggs", "g-ref", "g-colors"].forEach(function (id) {
      var group = el.querySelector("#" + id);
      if (!group) { return; }
      group.classList.toggle("disabled", on);
      Array.prototype.forEach.call(group.querySelectorAll("input, button"), function (c) {
        c.disabled = on;
      });
    });
    var cross = el.querySelector("#f-cross");
    if (cross) { cross.disabled = on; }
    var crossLabel = el.querySelector("#f-cross-label");
    if (crossLabel) { crossLabel.classList.toggle("disabled", on); }
  }

  function renderAnalysis(el) {
    el.innerHTML =
      '<div class="analysis-layout">' +
      '<aside class="card analysis-filters"><h2>参数</h2>' +
      '<div class="analysis-filters-body">' +
      '<div class="group-title">体征图</div><div class="chips" id="f-body">' +
      BODY_METRICS.map(function (m) {
        var on = analysisState.body.indexOf(m.id) >= 0;
        return "<label class='chip'><input type='checkbox' class='c-body' value='" +
          m.id + "' " + (on ? "checked" : "") + "> " + m.label + "</label>";
      }).join("") +
      '</div>' +
      '<div class="filter-group" id="g-periods">' +
      '<div class="group-title">时段</div><div class="chips" id="f-periods">' +
      chips(PERIODS, analysisState.periods, "c-period") + '</div></div>' +
      '<div class="filter-group" id="g-sources">' +
      '<div class="group-title">数据源</div><div class="chips" id="f-sources">' +
      chips(SOURCES, analysisState.sources, "c-source") + '</div></div>' +
      '<div class="filter-group" id="g-aggs">' +
      '<div class="group-title">聚合方式</div><div class="chips" id="f-aggs">' +
      radioChips(AGGS, analysisState.aggregations[0] || "none", "c-agg") + '</div></div>' +
      '<div class="group-title">视图</div><div class="chips">' +
      '<label class="chip" id="f-cross-label"><input type="checkbox" class="round" id="f-cross" ' +
      (analysisState.cross ? "checked" : "") + '> 交叉组合</label>' +
      '<label class="chip" title="多项式拟合曲线，阶数>=1有效">' +
      '<input type="checkbox" class="round" id="f-fit" ' +
      (analysisState.fit ? "checked" : "") + '> 拟合曲线</label>' +
      '</div>' +
      '<label class="field" style="margin-top:12px">拟合阶数' +
      '<input id="f-degree" type="number" min="0" max="6" value="' +
      analysisState.degree + '" style="width:70px"></label>' +
      '<div class="filter-group" id="g-ref">' +
      '<div class="group-title">参考线</div><div class="chips">' +
      '<label class="chip" title="绿线：健康边界 130/80；红线：危险阈值 140/90；黄色带：130~140 / 80~90 缓冲区">' +
      '<input type="checkbox" class="round" id="f-ref" ' +
      (analysisState.refLines ? "checked" : "") + '> 显示参考线</label>' +
      '</div></div>' +
      '<div class="filter-group" id="g-colors">' +
      '<div class="group-title">颜色</div><div class="color-rows">' +
      COLOR_METRICS.map(function (m) {
        return "<div class='color-row'>" +
          "<span class='color-dot' data-dot='" + m.key + "' style='background:" +
          analysisState.colors[m.key] + "'></span>" +
          "<span class='color-name'>" + m.label + "</span>" +
          "<button type='button' class='color-btn' data-metric='" + m.key +
          "'>设置颜色</button></div>";
      }).join("") +
      '</div></div>' +
      '</div>' +
      '</aside>' +
      '<div class="analysis-main">' +
      '<div class="analysis-toolbar" id="analysis-toolbar" hidden>' +
        '<button type="button" class="ghost" id="analysis-copy">' +
          '拷贝图中数据</button></div>' +
      '<div id="analysis-chart"></div>' +
      '<div id="analysis-drill"></div>' +
      '</div></div>';

    el.querySelectorAll("input[type=checkbox], input[type=radio]").forEach(function (cb) {
      cb.addEventListener("change", function () {
        // Reference lines are a display overlay; no need to refetch the data.
        if (cb.id === "f-ref") {
          analysisState.refLines = cb.checked;
          saveAnalysisParams();
          rerender();
          return;
        }
        collectAnalysis(el);
      });
    });
    el.querySelector("#f-degree").addEventListener("change", function () {
      analysisState.degree = parseDegree(this.value);
      saveAnalysisParams();
      rerender();
    });
    el.querySelectorAll(".color-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        openColorPicker(el, btn.dataset.metric);
      });
    });
    el.querySelector("#analysis-copy").addEventListener("click", function () {
      var text = analysisCopyText();
      if (!text) {
        // Otherwise the previous copy would silently stay on the clipboard.
        copyPlainText("").then(function () {}, function () {});
        toast("图中暂无数据可拷贝，已清空剪贴板", true);
        return;
      }
      copyPlainText(text).then(function () {
        toast("已拷贝图中数据");
      }, function () {
        toast("拷贝失败，请检查浏览器权限", true);
      });
    });

    updateFilterDisabled(el);
    runAnalysis(el);
  }

  function metricLabel(key) {
    for (var i = 0; i < COLOR_METRICS.length; i++) {
      if (COLOR_METRICS[i].key === key) { return COLOR_METRICS[i].label; }
    }
    return key;
  }

  function openColorPicker(el, metric) {
    var current = analysisState.colors[metric];
    var mask = document.createElement("div");
    mask.className = "modal-mask";
    mask.innerHTML =
      "<div class='color-picker' role='dialog' aria-label='选择颜色'>" +
      "<h3>设置颜色：" + metricLabel(metric) + "</h3>" +
      "<div class='swatches'>" +
      PALETTE.map(function (p) {
        return "<button type='button' class='swatch" +
          (p.c === current ? " active" : "") + "' data-color='" + p.c +
          "' title='" + p.n + "' style='background:" + p.c + "'></button>";
      }).join("") +
      "</div><button type='button' class='ghost close'>取消</button></div>";
    document.body.appendChild(mask);

    function close() {
      if (mask.parentNode) { document.body.removeChild(mask); }
    }

    mask.addEventListener("click", function (ev) {
      if (ev.target === mask) { close(); return; }
      var t = ev.target;
      if (!t || !t.classList) { return; }
      if (t.classList.contains("swatch")) {
        analysisState.colors[metric] = t.dataset.color;
        var dot = el.querySelector(".color-dot[data-dot='" + metric + "']");
        if (dot) { dot.style.background = t.dataset.color; }
        saveAnalysisParams();
        close();
        rerender();
      } else if (t.classList.contains("close")) {
        close();
      }
    });
  }

  function collect(sel, cls) {
    var out = [];
    document.querySelectorAll(sel + " input." + cls).forEach(function (cb) {
      if (cb.checked) { out.push(cb.value); }
    });
    return out;
  }

  function collectAnalysis(el) {
    analysisState.body = collect("#f-body", "c-body");
    analysisState.periods = collect("#f-periods", "c-period");
    analysisState.sources = collect("#f-sources", "c-source");
    var agg = document.querySelector("#f-aggs input.c-agg:checked");
    analysisState.aggregations = (agg && agg.value !== "none") ? [agg.value] : [];
    analysisState.cross = el.querySelector("#f-cross").checked;
    analysisState.fit = el.querySelector("#f-fit").checked;
    analysisState.degree = parseDegree(el.querySelector("#f-degree").value);
    analysisState.refLines = el.querySelector("#f-ref").checked;
    updateFilterDisabled(el);
    saveAnalysisParams();
    runAnalysis(el);
  }

  // Spell out every dimension and its choices: "至少选择一项" alone leaves the
  // user guessing which knob is empty and what it can be set to.
  function crossHint() {
    var dims = [
      { name: "时段", all: PERIODS, chosen: analysisState.periods },
      { name: "数据源", all: SOURCES, chosen: analysisState.sources },
      { name: "聚合方式", all: AGGS.filter(function (d) { return d.id !== "none"; }),
        chosen: analysisState.aggregations }
    ];
    var rows = dims.map(function (d) {
      var labels = d.all.map(function (o) { return o.label; }).join(" / ");
      var note = d.name === "聚合方式" ? "（平铺不适用于交叉组合模式）" : "";
      return "<li>" + d.name + "：" + labels + note + "</li>";
    });
    var empty = dims.filter(function (d) { return !d.chosen.length; })
      .map(function (d) { return d.name; });
    return "<div class='card muted'><p>交叉模式下每个维度至少选择一项：</p><ul>" +
      rows.join("") + "</ul>" +
      (empty.length ? "<p>当前未选：" + empty.join("、") + "</p>" : "") + "</div>";
  }

  function runAnalysis(el) {
    var seq = ++analysisSeq;
    if (analysisState.body.length) {
      apiPost("/api/analysis", { body: analysisState.body }).then(function (res) {
        if (seq !== analysisSeq) { return; }
        if (!res.ok) { toast(res.data.error || "分析失败", true); return; }
        analysisState.result = res.data;
        rerender();
      });
      return;
    }
    if (analysisState.cross &&
        (!analysisState.periods.length || !analysisState.sources.length || !analysisState.aggregations.length)) {
      analysisState.result = null;
      var toolbar = el.querySelector("#analysis-toolbar");
      if (toolbar) { toolbar.hidden = true; }
      el.querySelector("#analysis-chart").innerHTML = crossHint();
      return;
    }
    var params = {
      periods: analysisState.periods,
      sources: analysisState.sources,
      aggregations: analysisState.aggregations,
      cross: analysisState.cross
    };
    apiPost("/api/analysis", params).then(function (res) {
      if (seq !== analysisSeq) { return; }
      if (!res.ok) { toast(res.data.error || "分析失败", true); return; }
      analysisState.result = res.data;
      rerender();
    });
  }

  function rerender() {
    var el = viewEls["analysis"];
    if (!el || !analysisState.result) { return; }
    if (!analysisState.body.length && analysisState.cross &&
        (!analysisState.periods.length || !analysisState.sources.length || !analysisState.aggregations.length)) {
      return;
    }
    // Only flat and body views list the raw plotted entries; aggregate and
    // cross views show derived daily values, so copying is not offered.
    var mode = analysisState.result.mode;
    var toolbar = el.querySelector("#analysis-toolbar");
    var copyBtn = el.querySelector("#analysis-copy");
    if (toolbar && copyBtn) {
      toolbar.hidden = !(mode === "flat" || mode === "body");
    }
    BPCharts.render(el.querySelector("#analysis-chart"), analysisState.result, {
      fit: analysisState.fit,
      degree: analysisState.degree,
      refLines: analysisState.refLines,
      colors: analysisState.colors,
      onPointClick: function (date) { showDrill(date); }
    });
  }

  // "{时间}:{高压}/{低压}:{心率}" style header with one line per record.
  function flatCopyText(result) {
    var records = result.records || [];
    var anyArms = records.some(function (r) {
      return r.sys != null && r.dia != null;
    });
    var anyHr = records.some(function (r) { return r.hr != null; });
    if (!anyArms && !anyHr) { return ""; }
    var fmt;
    if (anyArms && anyHr) {
      fmt = "{时间}:{高压}/{低压}:{心率}";
    } else if (anyArms) {
      fmt = "{时间}:{高压}/{低压}";
    } else {
      fmt = "{时间}:{心率}";
    }
    var lines = ["格式：" + fmt];
    records.forEach(function (r) {
      var parts = [];
      if (anyArms && r.sys != null && r.dia != null) {
        parts.push(r.sys + "/" + r.dia);
      }
      if (anyHr && r.hr != null) { parts.push(String(r.hr)); }
      if (!parts.length) { return; }
      lines.push(r.time + ":" + parts.join(":"));
    });
    return lines.length > 1 ? lines.join("\n") : "";
  }

  // Body charts get one block per selected metric, each with its own header.
  function bodyCopyText(result) {
    var blocks = [];
    (result.subplots || []).forEach(function (sub) {
      var s = sub.series && sub.series[0];
      if (!s || !s.points || !s.points.length) { return; }
      var lines = ["格式：{日期}:{" + s.name + "}" +
                   (s.unit ? "(" + s.unit + ")" : "")];
      s.points.forEach(function (p) {
        lines.push(p.date + ":" + p.y);
      });
      blocks.push(lines.join("\n"));
    });
    return blocks.join("\n\n");
  }

  function analysisCopyText() {
    var result = analysisState.result;
    if (!result) { return ""; }
    if (result.mode === "flat") { return flatCopyText(result); }
    if (result.mode === "body") { return bodyCopyText(result); }
    return "";
  }

  function showDrill(date) {
    apiGet("/api/analysis/drilldown?date=" + encodeURIComponent(date)).then(function (res) {
      var el = viewEls["analysis"].querySelector("#analysis-drill");
      var d = res.data;
      var html = "<div class='drill'><h3>" + escapeHtml(date) + " 明细" +
        (d.merged ? "（已合并超过4个大次）" : "") + "</h3>";
      if (!d.sessions || !d.sessions.length) {
        html += "<p class='muted'>当天无读数</p></div>";
        el.innerHTML = html;
        return;
      }
      d.sessions.forEach(function (s) {
        html += "<h4>" + s.period_label + " · 代表时刻 " + s.time +
          " · 均值 " + (s.mean.sys || "-") + "/" + (s.mean.dia || "-") +
          (s.mean.hr ? " · 心率 " + s.mean.hr : "") + "</h4>";
        html += "<table><thead><tr><th>时间</th><th>手臂</th><th>高压</th><th>低压</th><th>心率</th></tr></thead><tbody>";
        s.readings.forEach(function (r) {
          html += "<tr><td>" + r.time + "</td><td>" + (r.arm === "L" ? "左臂" : "右臂") +
            "</td><td>" + r.sys + "</td><td>" + r.dia + "</td><td>" + (r.hr || "-") + "</td></tr>";
        });
        html += "</tbody></table>";
      });
      html += "</div>";
      el.innerHTML = html;
    });
  }

  // ---------------- 同步 ----------------
  function eventSummary(ev) {
    if (!ev) return "（无）";
    if (ev.type === "reading") {
      return "读数 " + ev.ts + " " + (ev.arm === "L" ? "左臂" : "右臂") +
        " " + ev.sys + "/" + ev.dia + (ev.hr != null ? " 心率 " + ev.hr : "");
    }
    if (ev.type === "habit") {
      return "打卡 " + ev.ts + " 完成 " + (ev.done || []).join("、");
    }
    if (ev.type === "body") {
      return "体征 " + ev.ts +
        (ev.weight != null ? " 体重 " + ev.weight : "") +
        (ev.waist != null ? " 腰围 " + ev.waist : "");
    }
    if (ev.type === "note") {
      return "备注 " + ev.ts + " " + (ev.text || "（空）");
    }
    return ev.type + " " + ev.ts;
  }

  var syncView = null;
  var syncJob = null;
  var syncPoll = null;
  var syncRunning = false;
  var syncConfigured = false;

  function setSyncStage(stage, pct) {
    var mask = document.getElementById("sync-mask");
    if (!mask) { return; }
    var label = mask.querySelector("#sync-stage");
    if (label) { label.textContent = stage || "同步中…"; }
    var fill = mask.querySelector("#sync-progress-fill");
    if (fill && typeof pct === "number" && isFinite(pct)) {
      fill.style.width = Math.max(0, Math.min(100, pct)) + "%";
    }
  }

  function closeSyncModal() {
    if (syncPoll) { clearInterval(syncPoll); syncPoll = null; }
    syncJob = null;
    var mask = document.getElementById("sync-mask");
    if (mask && mask.parentNode) { mask.parentNode.removeChild(mask); }
  }

  function openSyncModal() {
    closeSyncModal();
    var mask = document.createElement("div");
    mask.id = "sync-mask";
    mask.className = "sync-mask";
    mask.innerHTML =
      '<div class="sync-dialog" role="dialog" aria-modal="true" aria-labelledby="sync-title">' +
        '<div class="sync-head">' +
          '<h3 id="sync-title">正在同步数据</h3>' +
          '<button class="sync-close" id="sync-close" type="button" aria-label="关闭同步窗口">×</button>' +
        '</div>' +
        '<div class="sync-stage" id="sync-stage">准备中…</div>' +
        '<div class="sync-progress"><div class="sync-progress-fill" id="sync-progress-fill"></div></div>' +
        '<div class="sync-outcome" id="sync-outcome"></div>' +
        '<p class="sync-note">只同步 data/ 独立仓库（origin 指向私有数据仓库）中的事件日志，' +
          '不会提交或推送项目代码。取消会在当前步骤结束后生效，不会损坏仓库。</p>' +
        '<div class="sync-actions"><button class="ghost" id="sync-cancel">取消</button></div>' +
      '</div>';
    document.body.appendChild(mask);
    mask.querySelector("#sync-cancel").addEventListener("click", cancelSync);
    mask.querySelector("#sync-close").addEventListener("click", onSyncClose);
  }

  function cancelSync() {
    if (!syncJob) { return; }
    var mask = document.getElementById("sync-mask");
    if (!mask) { return; }
    var cancelBtn = mask.querySelector("#sync-cancel");
    var closeBtn = mask.querySelector("#sync-close");
    if (cancelBtn) { cancelBtn.disabled = true; cancelBtn.textContent = "正在取消…"; }
    if (closeBtn) { closeBtn.disabled = true; }
    apiPost("/api/sync/jobs/" + encodeURIComponent(syncJob) + "/cancel", {})
      .then(function (res) {
        if (!res.ok) {
          if (cancelBtn) { cancelBtn.disabled = false; cancelBtn.textContent = "取消"; }
          if (closeBtn) { closeBtn.disabled = false; }
          toast((res.data && res.data.message) || "取消失败", true);
          return;
        }
        setSyncStage("正在取消…");
      }).catch(function () {
        if (cancelBtn) { cancelBtn.disabled = false; cancelBtn.textContent = "取消"; }
        if (closeBtn) { closeBtn.disabled = false; }
        toast("无法连接本地服务", true);
      });
  }

  function onSyncClose() {
    if (syncRunning) {
      // While a run is in flight the close control means "cancel"; it only
      // dismisses the window once the job has settled.
      if (syncJob) { cancelSync(); }
      return;
    }
    closeSyncModal();
  }

  function finishSync(result) {
    if (syncPoll) { clearInterval(syncPoll); syncPoll = null; }
    syncJob = null;
    syncRunning = false;

    var mask = document.getElementById("sync-mask");
    var stage = mask ? mask.querySelector("#sync-stage") : null;
    var fill = mask ? mask.querySelector("#sync-progress-fill") : null;
    var outcome = mask ? mask.querySelector("#sync-outcome") : null;
    var actions = mask ? mask.querySelector(".sync-actions") : null;
    var closeBtn = mask ? mask.querySelector("#sync-close") : null;
    if (actions) { actions.style.display = "none"; }
    if (closeBtn) { closeBtn.disabled = false; }

    var line;
    if (result.status === "ok") {
      if (fill) { fill.style.width = "100%"; }
      if (stage) { stage.textContent = "同步完成"; }
      line = "同步完成：推送 " + result.local_added + " 条，拉取 " +
        result.remote_added + " 条";
      if (outcome) {
        outcome.innerHTML = "<div class='checkitem done'>" + escapeHtml(line) + "</div>";
      }
    } else if (result.status === "conflict") {
      if (stage) { stage.textContent = "存在冲突，已暂停"; }
      line = "存在冲突，请在弹窗中逐条裁决";
      if (outcome) { renderConflicts(outcome, result.conflicts || []); }
    } else if (result.status === "cancelled") {
      if (stage) { stage.textContent = "已取消同步"; }
      line = result.message || "已取消同步";
      if (outcome) {
        outcome.innerHTML = "<div class='checkitem'>" + escapeHtml(line) + "</div>";
      }
    } else {
      if (stage) { stage.textContent = "同步中止"; }
      line = result.message || "同步中止";
      if (outcome) {
        outcome.innerHTML = "<div class='checkitem'>" + escapeHtml(line) + "</div>";
      }
    }

    var pageEl = syncView ? syncView.querySelector("#sync-result") : null;
    if (pageEl) {
      pageEl.innerHTML = "<div class='checkitem " +
        (result.status === "ok" ? "done" : "") + "'>" +
        escapeHtml(line) + "</div>";
    }
  }

  function pollSyncJob() {
    var misses = 0;
    syncPoll = setInterval(function () {
      var jobId = syncJob;
      if (!jobId) { return; }
      apiGet("/api/sync/jobs/" + encodeURIComponent(jobId))
        .then(function (res) {
          if (!syncJob || jobId !== syncJob) { return; }
          if (!res.ok || !res.data || !res.data.id) {
            misses += 1;
            return;
          }
          misses = 0;
          var job = res.data;
          setSyncStage(job.stage, job.progress);
          if (job.state !== "running") {
            finishSync(job.result || {});
          }
        }).catch(function () { misses += 1; });
      if (misses >= 6) {
        finishSync({ status: "error",
                     message: "无法获取同步进度，请检查本地服务" });
      }
    }, 400);
  }

  function startSync(resolutions) {
    if (!syncConfigured || syncJob || syncRunning) { return; }
    syncView = viewEls["sync"] || syncView;
    openSyncModal();
    syncRunning = true;
    setSyncStage("准备中…", 0);
    var payload = resolutions ? { resolutions: resolutions } : {};
    apiPost("/api/sync/jobs", payload).then(function (res) {
      if (!res.ok || !res.data || !res.data.job) {
        finishSync({ status: "error",
                     message: (res.data && res.data.message) || "同步启动失败" });
        return;
      }
      syncJob = res.data.job.id;
      setSyncStage(res.data.job.stage || "准备中…", res.data.job.progress || 0);
      pollSyncJob();
    }).catch(function () {
      finishSync({ status: "error", message: "无法连接本地服务，同步未启动" });
    });
  }

  function renderConflicts(el2, conflicts) {
    var html = "<div class='checkitem'>检测到 " + conflicts.length +
      " 处同 id 冲突，已暂停自动合并，请逐条裁决。</div><div class='conflicts'>";
    conflicts.forEach(function (c, i) {
      html += "<div class='conflict-row' data-id='" + escapeHtml(c.id) + "'>" +
        "<h4>事件 " + escapeHtml(c.id) + "</h4>" +
        "<label><input type='radio' name='res" + i + "' value='local' checked> 保留本地：" +
        "<span class='muted'>" + escapeHtml(eventSummary(c.local)) + "</span></label>" +
        "<label><input type='radio' name='res" + i + "' value='remote'> 采用远端：" +
        "<span class='muted'>" + escapeHtml(eventSummary(c.remote)) + "</span></label>" +
        "</div>";
    });
    html += "</div><div class='row'><button class='primary' id='sync-resolve'>裁决并继续同步</button></div>";
    el2.innerHTML = html;
    el2.querySelector("#sync-resolve").addEventListener("click", function () {
      var resolutions = {};
      Array.prototype.forEach.call(el2.querySelectorAll(".conflict-row"), function (row) {
        var checked = row.querySelector("input[type=radio]:checked");
        resolutions[row.dataset.id] = checked ? checked.value : "local";
      });
      startSync(resolutions);
    });
  }

  // Mirror the server's inference so the page can preview the repository URL
  // while the SSH address is being edited.
  function githubWebFromSsh(value) {
    var s = (value || "").trim();
    if (!s || /^[A-Za-z]:[\\/]/.test(s) || /^[\/.~]/.test(s)) { return null; }
    if (s.indexOf("://") >= 0 && s.indexOf("ssh://") !== 0) { return null; }
    var m = /^ssh:\/\/(?:[^@\/]+@)?[^\/]+?\/(.+)$/.exec(s) ||
            /^(?:[^@\/]+@)?[^:\/]+:(.+)$/.exec(s);
    if (!m) { return null; }
    var path = m[1].replace(/^\/+|\/+$/g, "");
    if (/\.git$/.test(path)) { path = path.slice(0, -4); }
    var parts = path.split("/").filter(Boolean);
    if (parts.length < 2) { return null; }
    return "https://github.com/" + parts.join("/");
  }

  function renderSync(el) {
    syncView = el;
    el.innerHTML =
      '<div class="card"><h2>同步<span id="sync-repo-link"></span></h2>' +
      '<div class="sync-setting">' +
        '<label for="sync-ssh-url">远端仓库 SSH 地址</label>' +
        '<input id="sync-ssh-url" type="text" spellcheck="false" autocomplete="off" ' +
          'placeholder="git@github.com:you/SteadyBP-data.git">' +
        '<button class="ghost" id="sync-save" type="button">保存</button>' +
      '</div>' +
      '<div class="sync-preview" id="sync-preview"></div>' +
      '<div id="sync-status" class="muted">检查前置条件…</div>' +
      '<div class="row" style="margin-top:12px"><button class="primary" id="sync-run" ' +
        'title="从远端github拉取最新数据，将本地最新数据同步到远端">同步</button></div>' +
      '<div id="sync-result" style="margin-top:12px"></div></div>';

    var input = el.querySelector("#sync-ssh-url");
    var preview = el.querySelector("#sync-preview");
    var saveBtn = el.querySelector("#sync-save");
    var runBtn = el.querySelector("#sync-run");

    function showPreview() {
      var value = input.value.trim();
      var web = githubWebFromSsh(value);
      if (!value) {
        preview.className = "sync-preview";
        preview.textContent = "未配置远端仓库地址时无法同步";
      } else if (!web) {
        preview.className = "sync-preview err";
        preview.textContent = "请输入 SSH 地址，例如 git@github.com:you/SteadyBP-data.git";
      } else {
        preview.className = "sync-preview";
        preview.textContent = "仓库网页地址：" + web;
      }
      return web;
    }

    function refreshStatus() {
      apiGet("/api/sync/status").then(function (res) {
        var data = (res && res.data) || {};
        var checks = data.checks || [];
        el.querySelector("#sync-status").innerHTML = checks.map(function (c) {
          return "<div class='checkitem " + (c.ok ? "done" : "") + "'>" +
            (c.ok ? "✓ " : "✗ ") + escapeHtml(c.message) + "</div>";
        }).join("");
        var remote = data.remote || {};
        syncConfigured = !!remote.configured;
        input.value = remote.ssh_url || "";
        showPreview();
        runBtn.disabled = !syncConfigured;
        runBtn.title = syncConfigured
          ? "从远端github拉取最新数据，将本地最新数据同步到远端"
          : "请先在同步页配置远端仓库 SSH 地址";
        // The repository link sits beside the heading; the SSH address itself
        // is shown in the editable field above.
        var link = el.querySelector("#sync-repo-link");
        if (link && remote.web_url && /^https?:\/\//i.test(remote.web_url)) {
          link.innerHTML = "<a class='sync-remote-link' href='" +
            escapeHtml(remote.web_url) +
            "' target='_blank' rel='noopener noreferrer'>打开数据同步仓库</a>";
        } else if (link) {
          link.innerHTML = "";
        }
      });
    }

    input.addEventListener("input", showPreview);
    saveBtn.addEventListener("click", function () {
      var ssh = input.value.trim();
      if (ssh && !githubWebFromSsh(ssh)) {
        showPreview();
        toast("请填写 SSH 形式的远端地址", true);
        return;
      }
      saveBtn.disabled = true;
      apiPost("/api/sync/settings", { ssh_url: ssh }).then(function (res) {
        saveBtn.disabled = false;
        if (!res.ok) {
          toast((res.data && res.data.message) || "配置保存失败", true);
          return;
        }
        toast(ssh ? "远端仓库地址已保存" : "已清除远端仓库地址");
        refreshStatus();
      }).catch(function () {
        saveBtn.disabled = false;
        toast("无法连接本地服务", true);
      });
    });
    runBtn.addEventListener("click", function () {
      if (runBtn.disabled) { return; }
      startSync(null);
    });
    refreshStatus();
  }

  // Only a real plot (.chart-box holds the canvas) keeps the drilldown; empty
  // grid cells in the cross layout are not charts, so clicking them dismisses.
  document.addEventListener("click", function (ev) {
    if (activeId !== "analysis") { return; }
    var el = viewEls["analysis"];
    if (!el) { return; }
    var chart = el.querySelector("#analysis-chart");
    var drill = el.querySelector("#analysis-drill");
    var box = ev.target.closest ? ev.target.closest(".chart-box") : null;
    if ((box && chart && chart.contains(box)) ||
        (drill && drill.contains(ev.target))) {
      return;
    }
    if (drill) { drill.innerHTML = ""; }
  });

  // ---------------- user switch ----------------
  function currentUserName() {
    for (var i = 0; i < users.length; i++) {
      if (users[i].id === currentUser) { return users[i].name; }
    }
    return "我";
  }

  function renderUserButton() {
    var nameEl = document.getElementById("user-name");
    if (nameEl) { nameEl.textContent = currentUserName(); }
  }

  function loadUsers() {
    return apiGet("/api/users").then(function (res) {
      if (!res.ok || !res.data) { return null; }
      users = res.data.users || [];
      currentUser = res.data.current || "me";
      saveStoredUser(currentUser);
      renderUserButton();
      return users;
    }).catch(function () { return null; });
  }

  function closeUserPopover() {
    var pop = document.getElementById("user-popover");
    var btn = document.getElementById("user-btn");
    if (!pop || pop.hidden) { return; }
    pop.hidden = true;
    if (btn) { btn.setAttribute("aria-expanded", "false"); }
  }

  function startRename(row, user) {
    row.innerHTML = "";
    var input = document.createElement("input");
    input.type = "text";
    input.maxLength = 20;
    input.value = user.name;
    row.appendChild(input);
    input.focus();
    input.select();
    var settled = false;

    function restore() {
      if (settled) { return; }
      settled = true;
      buildUserPopover();
    }
    function submit() {
      if (settled) { return; }
      var name = input.value.trim();
      if (!name) { toast("用户名不能为空", true); input.focus(); return; }
      settled = true;
      apiPost("/api/users/" + encodeURIComponent(user.id) + "/rename", { name: name })
        .then(function (res) {
          if (!res.ok) {
            settled = false;
            toast((res.data && res.data.error) || "改名失败", true);
            input.focus();
            return;
          }
          loadUsers().then(function () { buildUserPopover(); });
          toast("已改名为「" + name + "」");
        }).catch(function () {
          settled = false;
          toast("无法连接本地服务", true);
        });
    }
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); submit(); }
      else if (ev.key === "Escape") { ev.preventDefault(); restore(); }
    });
    input.addEventListener("blur", function () { setTimeout(restore, 120); });
  }

  function askDeleteUser(user) {
    showConfirm("删除用户「" + user.name +
      "」？该用户的历史数据会保留并随数据仓库同步，但会从花名册隐藏。", function () {
      apiDelete("/api/users/" + encodeURIComponent(user.id)).then(function (res) {
        if (!res.ok) {
          toast((res.data && res.data.error) || "删除失败", true);
          return;
        }
        var wasCurrent = user.id === currentUser;
        if (wasCurrent) {
          currentUser = "me";
          saveStoredUser("me");
          renderUserButton();
          refreshCurrentView();
        }
        loadUsers().then(function () { buildUserPopover(); });
        toast("已删除用户「" + user.name + "」");
      }).catch(function () { toast("无法连接本地服务", true); });
    }, { title: "删除用户", confirmText: "删除" });
  }

  function switchUser(id) {
    closeUserPopover();
    if (id === currentUser) { return; }
    currentUser = id;
    saveStoredUser(id);
    renderUserButton();
    refreshCurrentView();
  }

  function createUserFromInput(input) {
    var name = input.value.trim();
    if (!name) { toast("用户名不能为空", true); return; }
    input.disabled = true;
    apiPost("/api/users", { name: name }).then(function (res) {
      input.disabled = false;
      if (!res.ok) {
        toast((res.data && res.data.error) || "新建用户失败", true);
        input.focus();
        return;
      }
      var user = res.data.user;
      if (res.data.users) { users = res.data.users; }
      currentUser = user.id;
      saveStoredUser(user.id);
      renderUserButton();
      closeUserPopover();
      refreshCurrentView();
      toast("已新建并切换到「" + user.name + "」");
    }).catch(function () {
      input.disabled = false;
      toast("无法连接本地服务", true);
    });
  }

  function buildUserPopover() {
    var pop = document.getElementById("user-popover");
    if (!pop) { return; }
    pop.innerHTML = "";
    users.forEach(function (user) {
      var row = document.createElement("div");
      row.className = "user-row" + (user.id === currentUser ? " current" : "");
      var pick = document.createElement("button");
      pick.type = "button";
      pick.className = "user-pick";
      pick.textContent = user.name;
      pick.addEventListener("click", function () { switchUser(user.id); });
      row.appendChild(pick);

      if (user.builtin) {
        var tag = document.createElement("span");
        tag.className = "tag";
        tag.textContent = "默认";
        row.appendChild(tag);
      } else {
        var rename = document.createElement("button");
        rename.type = "button";
        rename.className = "user-rename";
        rename.textContent = "改名";
        rename.addEventListener("click", function (ev) {
          ev.stopPropagation();
          startRename(row, user);
        });
        row.appendChild(rename);

        var del = document.createElement("button");
        del.type = "button";
        del.className = "user-del";
        del.textContent = "删除";
        del.addEventListener("click", function (ev) {
          ev.stopPropagation();
          askDeleteUser(user);
        });
        row.appendChild(del);
      }
      pop.appendChild(row);
    });

    var newRow = document.createElement("div");
    newRow.className = "user-new";
    var input = document.createElement("input");
    input.type = "text";
    input.maxLength = 20;
    input.placeholder = "输入名字，回车新建并切换";
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        createUserFromInput(input);
      }
    });
    newRow.appendChild(input);
    pop.appendChild(newRow);
    return input;
  }

  function openUserPopover() {
    var pop = document.getElementById("user-popover");
    var btn = document.getElementById("user-btn");
    if (!pop) { return; }
    var input = buildUserPopover();
    pop.hidden = false;
    if (btn) { btn.setAttribute("aria-expanded", "true"); }
    if (input) { input.focus(); }
  }

  function refreshCurrentView() {
    if (!activeId || !viewEls[activeId]) { return; }
    // renderCheckin disposes its chart itself; re-rendering fetches the new
    // user's data so no stale rows or series survive the switch.
    renderModule(activeId, viewEls[activeId]);
  }

  var userBtn = document.getElementById("user-btn");
  if (userBtn) {
    userBtn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var pop = document.getElementById("user-popover");
      if (pop && pop.hidden) { openUserPopover(); } else { closeUserPopover(); }
    });
  }
  document.addEventListener("click", function (ev) {
    var wrap = document.getElementById("user-switch");
    var pop = document.getElementById("user-popover");
    if (!wrap || !pop || pop.hidden) { return; }
    if (!wrap.contains(ev.target)) { closeUserPopover(); }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { closeUserPopover(); }
  });

  // ---------------- init ----------------
  loadUsers().then(function () {
    apiGet("/api/modules").then(function (res) {
      var modules = res.data.modules || [];
      if (!modules.length) {
        viewsRoot.innerHTML = "<div class='card muted'>未发现任何模块。</div>";
        return;
      }
      buildNav(modules);
      var saved = loadActiveView();
      var initial = modules.some(function (m) { return m.id === saved; }) ? saved : modules[0].id;
      showModule(initial);
      renderModule(initial, viewEls[initial]);
    });
  });
})();
