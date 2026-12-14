(function (global) {
  "use strict";

  var COLORS = { sys: "#d64541", dia: "#e67e22", hr: "#2e86de",
                 weight: "#16a085", waist: "#8e44ad" };
  var AXIS_NAME = { sys: "高压", dia: "低压", hr: "心率" };
  var MISSING_FIT = "（缺失拟合）";

  function daysMap(days) {
    var map = {};
    (days || []).forEach(function (d) { map[d.x] = d.date; });
    return map;
  }

  // Split a polyline at legacy gaps (flat / cross views).
  function splitRuns(points) {
    var runs = [];
    var cur = [];
    for (var i = 0; i < points.length; i++) {
      cur.push(points[i]);
      if (points[i].dash_next || i === points.length - 1) {
        runs.push(cur);
        cur = [];
      }
    }
    if (cur.length) { runs.push(cur); }
    return runs;
  }

  function fitRequest(xs, ys, degree, evalXs) {
    var body = { xs: xs, ys: ys, degree: degree };
    if (evalXs) { body.eval_xs = evalXs; }
    return fetch("/api/fit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json(); });
  }

  // Fitting for flat / cross views. With `days` the polynomial is evaluated on
  // every calendar day of the axis, so the curve reaches the plot edges instead
  // of stopping at the last measured point.
  function applyFits(seriesList, degree, days) {
    var evalXs = (days && days.length) ? days.map(function (d) { return d.x; }) : null;
    var tasks = seriesList.map(function (s) {
      var xs = s.points.map(function (p) { return p.x; });
      var ys = s.points.map(function (p) { return p.y; });
      s.__fit = [];
      s.__fitAll = null;
      s.__fitAllDays = null;
      if (xs.length < 2) { return Promise.resolve(); }
      return fitRequest(xs, ys, degree, evalXs).then(function (j) {
        var fitted = j.fitted || [];
        if (evalXs) {
          s.__fitAll = fitted;
          s.__fitAllDays = days;
        } else {
          s.__fit = fitted;
        }
      }).catch(function () { s.__fit = []; });
    });
    return Promise.all(tasks);
  }

  // degree 0: no polynomial. Missing days between two measured readings follow
  // the straight line joining them; the ends extend flat from the nearest one.
  function fillLinear(def, days) {
    var pts = def.points || [];
    var measured = {};
    pts.forEach(function (p) { measured[p.x] = p; });
    var idx = 0;
    var prev = null;
    def.__fitAll = null;
    def.__all = days.map(function (d) {
      while (idx < pts.length && pts[idx].x <= d.x) {
        prev = pts[idx];
        idx += 1;
      }
      var m = measured[d.x];
      if (m) { return { x: d.x, y: m.y, date: d.date, measured: true }; }
      var next = pts[idx] || null;
      var y;
      if (prev && next) {
        y = prev.y + (next.y - prev.y) * (d.x - prev.x) / (next.x - prev.x);
      } else if (prev) {
        y = prev.y;
      } else {
        y = next.y;
      }
      return { x: d.x, y: y, date: d.date, measured: false };
    });
  }

  // Aggregate view: every calendar day gets a value. Measured days keep the
  // aggregate; missing days take the polynomial fit (degree >= 1) or the
  // straight line between neighbours (degree 0) so they remain hoverable.
  function prepareAggregate(result, degree) {
    var days = result.days || [];
    var tasks = (result.series || []).map(function (def) {
      var pts = def.points || [];
      def.__all = null;
      def.__fitAll = null;
      if (pts.length < 2 || !days.length) { return Promise.resolve(); }
      if (degree < 1) {
        fillLinear(def, days);
        return Promise.resolve();
      }
      var measured = {};
      pts.forEach(function (p) { measured[p.x] = p; });
      var xs = pts.map(function (p) { return p.x; });
      var ys = pts.map(function (p) { return p.y; });
      var allX = days.map(function (d) { return d.x; });
      return fitRequest(xs, ys, degree, allX).then(function (j) {
        var fitted = j.fitted || [];
        if (fitted.length !== days.length) { return; }
        def.__fitAll = fitted;
        def.__all = days.map(function (d, i) {
          var m = measured[d.x];
          if (m) { return { x: d.x, y: m.y, date: d.date, measured: true }; }
          return { x: d.x, y: fitted[i], date: d.date, measured: false };
        });
      }).catch(function () {});
    });
    return Promise.all(tasks);
  }

  // Group consecutive days into solid (measured->measured) and dashed runs.
  function dailyRuns(all) {
    var runs = [];
    var cur = null;
    for (var i = 1; i < all.length; i++) {
      var prev = all[i - 1];
      var pt = all[i];
      var solid = prev.measured && pt.measured;
      if (cur && cur.solid === solid) {
        cur.points.push(pt);
      } else {
        cur = { solid: solid, points: [prev, pt] };
        runs.push(cur);
      }
    }
    return runs;
  }

  function dataItem(p, missing, fit) {
    return { value: [p.x, p.y], date: p.date, missing: !!missing, fit: !!fit };
  }

  // Extremes are marked on the real readings only, not on fit fillers, so the
  // labels always name an actual measurement.
  var EXTREME_KEYS = { sys: true, dia: true, hr: true,
                       weight: true, waist: true };

  // Markers reuse the curve's own hue but a deeper shade, so they stand out
  // against the line instead of blending into it.
  function darken(hex, factor) {
    if (typeof hex !== "string" || !/^#[0-9a-fA-F]{6}$/.test(hex)) {
      return hex;
    }
    var n = parseInt(hex.slice(1), 16);
    var r = Math.round(((n >> 16) & 255) * factor);
    var g = Math.round(((n >> 8) & 255) * factor);
    var b = Math.round((n & 255) * factor);
    return "#" + ((1 << 24) + (r << 16) + (g << 8) + b)
      .toString(16).slice(1);
  }

  function extremeSeries(def, yAxisIndex, color) {
    if (!EXTREME_KEYS[def.key]) { return null; }
    var pts = (def.points || []).filter(function (p) {
      return typeof p.y === "number" && isFinite(p.y);
    });
    if (!pts.length) { return null; }
    var max = pts[0];
    var min = pts[0];
    pts.forEach(function (p) {
      if (p.y > max.y) { max = p; }
      if (p.y < min.y) { min = p; }
    });
    var data = [{
      value: [max.x, max.y], date: max.date,
      label: { position: "top", formatter: String(fmtValue(max.y)) }
    }];
    if (min !== max) {
      data.push({
        value: [min.x, min.y], date: min.date,
        label: { position: "bottom", formatter: String(fmtValue(min.y)) }
      });
    }
    var markColor = darken(color, 0.62);
    return {
      name: def.name,
      type: "scatter",
      yAxisIndex: yAxisIndex,
      symbol: "diamond",
      symbolSize: 15,
      itemStyle: {
        color: markColor, borderColor: "#fff", borderWidth: 2.5,
        shadowBlur: 5, shadowColor: "rgba(0,0,0,0.3)"
      },
      label: {
        show: true, color: markColor, fontWeight: "bold", fontSize: 12,
        backgroundColor: "rgba(255,255,255,0.9)", padding: [1, 3],
        distance: 6
      },
      z: 10,
      data: data
    };
  }

  function lineSeries(def, yAxisIndex, showFit, colors) {
    var color = (colors && colors[def.key]) || COLORS[def.key] || "#666";
    var out = [];

    if (def.__all) {
      dailyRuns(def.__all).forEach(function (run) {
        var dashed = !run.solid;
        out.push({
          // Same name as the solid runs so the legend toggle hides every series
          // of this metric at once; the fit overlay keeps its own name and stays.
          name: def.name,
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: dashed ? "emptyCircle" : "circle",
          symbolSize: 6,
          itemStyle: { color: color },
          lineStyle: {
            color: color,
            width: dashed ? 1.3 : 1.7,
            type: dashed ? "dashed" : "solid"
          },
          data: run.points.map(function (p) {
            var item = dataItem(p, !p.measured);
            // Isolated measured days also sit inside a dashed run; keep their
            // marker solid so the real reading stays visible.
            if (dashed) {
              item.symbol = p.measured ? "circle" : "emptyCircle";
              item.symbolSize = p.measured ? 6 : 4;
            }
            return item;
          })
        });
      });
    } else {
      var runs = splitRuns(def.points || []);
      runs.forEach(function (run) {
        out.push({
          name: def.name,
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: "circle",
          symbolSize: 5,
          itemStyle: { color: color },
          lineStyle: { color: color, width: 1.6 },
          data: run.map(function (p) { return dataItem(p); })
        });
      });
      for (var i = 0; i < runs.length - 1; i++) {
        var a = runs[i][runs[i].length - 1];
        var b = runs[i + 1][0];
        out.push({
          name: def.name,
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: "none",
          itemStyle: { color: color },
          lineStyle: { color: color, type: "dashed", width: 1.2 },
          data: [dataItem(a, true), dataItem(b, true)]
        });
      }
    }

    var marks = extremeSeries(def, yAxisIndex, color);
    if (marks) { out.push(marks); }

    if (showFit) {
      if (def.__fitAll && def.__all) {
        out.push({
          name: def.name + "（拟合）",
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: "none",
          smooth: true,
          lineStyle: { color: color, width: 2.2, opacity: 0.5 },
          data: def.__all.map(function (p, i) {
            return dataItem({ x: p.x, y: def.__fitAll[i], date: p.date }, false, true);
          })
        });
      } else if (def.__fitAll && def.__fitAllDays &&
                 def.__fitAll.length === def.__fitAllDays.length) {
        out.push({
          name: def.name + "（拟合）",
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: "none",
          smooth: true,
          lineStyle: { color: color, width: 2.2, opacity: 0.5 },
          data: def.__fitAllDays.map(function (d, i) {
            return dataItem({ x: d.x, y: def.__fitAll[i], date: d.date }, false, true);
          })
        });
      } else if (def.__fit && def.points.length && def.__fit.length === def.points.length) {
        out.push({
          name: def.name + "（拟合）",
          type: "line",
          yAxisIndex: yAxisIndex,
          symbol: "none",
          smooth: true,
          lineStyle: { color: color, width: 2.4, opacity: 0.55 },
          data: def.points.map(function (p, idx) {
            return dataItem({ x: p.x, y: def.__fit[idx], date: p.date }, false, true);
          })
        });
      }
    }

    return out;
  }

  // Reference lines live on their own series so legend toggles never hide them.
  // Lower value = healthy boundary (green), higher = danger threshold (red);
  // the band between them is the buffer zone.
  function refSeries(seriesDefs) {
    var pairs = [];
    var seen = {};
    (seriesDefs || []).forEach(function (def) {
      if (!def.__markLines || !def.__markLines.length) { return; }
      var vals = def.__markLines.slice().sort(function (a, b) { return a - b; });
      var key = vals.join(",");
      if (seen[key]) { return; }
      seen[key] = true;
      pairs.push(vals);
    });
    if (!pairs.length) { return null; }

    var lines = [];
    var bands = [];
    pairs.forEach(function (vals) {
      vals.forEach(function (y, i) {
        var danger = i === vals.length - 1;
        var color = danger ? "#c0392b" : "#27ae60";
        lines.push({
          yAxis: y,
          lineStyle: { color: color, type: "dashed", width: danger ? 1.6 : 1.2 },
          label: {
            show: true,
            position: "insideEndTop",
            formatter: (danger ? "危险 " : "健康 ") + y,
            color: color,
            fontSize: 10,
            backgroundColor: "rgba(255,255,255,0.85)",
            padding: [1, 2]
          }
        });
      });
      if (vals.length >= 2) {
        bands.push([{ yAxis: vals[0] }, { yAxis: vals[vals.length - 1] }]);
      }
    });
    return {
      name: "参考线",
      type: "line",
      yAxisIndex: 0,
      silent: true,
      symbol: "none",
      data: [],
      markLine: { silent: true, symbol: "none", data: lines },
      markArea: {
        silent: true,
        itemStyle: { color: "rgba(243,156,18,0.10)", borderWidth: 0 },
        data: bands
      }
    };
  }

  function fmtValue(v) {
    if (typeof v !== "number") { return v; }
    return Math.round(v * 10) / 10;
  }

  // A label per day smears 200+ dates into an unreadable band.
  function labelStep(span) {
    var steps = [1, 2, 3, 7, 14, 28];
    for (var i = 0; i < steps.length; i++) {
      if (span / steps[i] <= 16) { return steps[i]; }
    }
    return 28;
  }

  // One tooltip entry per day and metric: measured wins over fitted filler,
  // the explicit fit overlay never duplicates it, and the date is the header.
  function tooltipFormatter(dmap) {
    return function (params) {
      if (!params || !params.length) { return ""; }
      var p0 = params[0];
      var x = p0.value ? p0.value[0] : null;
      var date = (p0.data && p0.data.date) ||
        (x !== null ? dmap[Math.round(x)] : "");
      var best = {};
      params.forEach(function (p) {
        var nm = p.seriesName || "";
        if (nm.indexOf("（拟合）") >= 0) { return; }
        var missing = (p.data && typeof p.data.missing === "boolean")
          ? p.data.missing : nm.indexOf("（缺失") >= 0;
        var base = nm.replace(/（缺失拟合）|（缺失）/g, "");
        var cur = best[base];
        if (!cur || (cur.missing && !missing)) {
          best[base] = {
            missing: missing,
            value: p.value ? p.value[1] : (p.data && p.data.value ? p.data.value[1] : "")
          };
        }
      });
      var order = ["高压", "低压", "心率"];
      var keys = order.filter(function (k) { return best[k]; });
      Object.keys(best).forEach(function (k) {
        if (order.indexOf(k) < 0) { keys.push(k); }
      });
      if (!keys.length) { return ""; }
      var lines = keys.map(function (k) {
        var e = best[k];
        return (e.missing ? k + MISSING_FIT : k) + "：" + fmtValue(e.value);
      });
      return (date ? "<b>" + date + "</b><br/>" : "") + lines.join("<br/>");
    };
  }

  function buildOption(seriesDefs, yAxes, days, showFit, colors, zoomable) {
    var dmap = daysMap(days);
    var hasRight = !!(yAxes && yAxes.right);
    var yAxis = [{
      type: "value", position: "left", scale: true,
      name: yAxes && yAxes.left ? yAxes.left.unit : "",
      axisLine: { lineStyle: { color: "#99a" } }
    }];
    if (hasRight) {
      yAxis.push({
        type: "value", position: "right", scale: true,
        name: yAxes.right.unit,
        axisLine: { lineStyle: { color: "#99a" } }
      });
    }
    var legendNames = [];
    (seriesDefs || []).forEach(function (def) {
      if (def.name && legendNames.indexOf(def.name) < 0) { legendNames.push(def.name); }
    });
    var series = [];
    (seriesDefs || []).forEach(function (def) {
      var idx = (def.axis === "right" && hasRight) ? 1 : 0;
      series = series.concat(lineSeries(def, idx, showFit, colors));
    });
    var ref = refSeries(seriesDefs);
    if (ref && series.length) { series.push(ref); }

    // Hiding a series must not shrink the left axis: the reference lines would
    // fall outside the plot and look as if they vanished with the legend item.
    // Fix the extent from every left-axis series (visible or not) plus refs.
    var lo = Infinity;
    var hi = -Infinity;
    (seriesDefs || []).forEach(function (def) {
      if (def.axis === "right" && hasRight) { return; }
      [def.points, def.__all, def.__fit, def.__fitAll].forEach(function (arr) {
        (arr || []).forEach(function (p) {
          var y = (typeof p === "number") ? p : (p && p.y);
          if (typeof y === "number" && isFinite(y)) {
            if (y < lo) { lo = y; }
            if (y > hi) { hi = y; }
          }
        });
      });
      (def.__markLines || []).forEach(function (y) {
        if (y < lo) { lo = y; }
        if (y > hi) { hi = y; }
      });
    });
    if (isFinite(lo) && isFinite(hi)) {
      var pad = Math.max(2, (hi - lo) * 0.05);
      yAxis[0].min = Math.floor(lo - pad);
      yAxis[0].max = Math.ceil(hi + pad);
    }
    var maxX = (days && days.length) ? days[days.length - 1].x : 1;
    // A single recorded day has x==0; without a positive span nothing renders.
    if (!(maxX > 0)) { maxX = 1; }
    var xAxis = {
      type: "value", min: 0, max: maxX,
      axisLabel: {
        fontSize: 10,
        formatter: function (v) {
          var d = dmap[Math.round(v)];
          return d ? d.slice(5) : "";
        }
      }
    };
    if (zoomable) {
      // Let ECharts pick tick spacing for the visible window; a fixed interval
      // sized for the full span would leave a narrow window with no labels.
      xAxis.minInterval = 1;
    } else {
      xAxis.interval = labelStep(maxX);
    }
    var option = {
      tooltip: { trigger: "axis", formatter: tooltipFormatter(dmap) },
      legend: { top: 0, data: legendNames, textStyle: { fontSize: 11 } },
      grid: { left: 46, right: hasRight ? 52 : 18, top: 30,
              bottom: zoomable ? 64 : 26 },
      xAxis: xAxis,
      yAxis: yAxis,
      series: series
    };
    if (zoomable) {
      // A dual-handle slider along the bottom selects any contiguous window.
      option.dataZoom = [{
        type: "slider",
        xAxisIndex: 0,
        start: 0,
        end: 100,
        height: 18,
        bottom: 6,
        brushSelect: false,
        borderColor: "#ccd2dc",
        fillerColor: "rgba(46,134,222,0.14)",
        handleStyle: { color: "#7aa7d6", borderColor: "#5a8fc0" },
        textStyle: { color: "#667", fontSize: 10 },
        labelFormatter: function (v) {
          var d = dmap[Math.round(v)];
          return d ? d.slice(5) : "";
        }
      }];
    }
    return option;
  }

  function makeChart(el) {
    var chart = echarts.init(el);
    var resize = function () { chart.resize(); };
    window.addEventListener("resize", resize);
    return chart;
  }

  function bindClick(chart, result, onPointClick) {
    if (!onPointClick) { return; }
    chart.on("click", function (params) {
      var data = params && params.data;
      var v = data && data.value;
      if (v && v.length === 2) {
        // Flat mode jitters same-day points across a fractional x, so the
        // datum's own date is authoritative; rounding x would land on the
        // next calendar day for the later readings of a day.
        var d = data.date || daysMap(result.days)[Math.floor(v[0])];
        if (d) { onPointClick(d); }
      }
    });
  }

  function renderSingle(container, result, showFit, onPointClick, colors,
                        zoomable) {
    container.innerHTML = "";
    var box = document.createElement("div");
    box.className = "chart-box";
    container.appendChild(box);
    var chart = makeChart(box);
    var option = buildOption(result.series, result.yAxes, result.days, showFit,
                             colors, zoomable);
    chart.setOption(option, true);
    bindClick(chart, result, onPointClick);
    return chart;
  }

  // Double-clicking a subplot opens it in an 80% viewport overlay; clicking
  // the backdrop (the remaining area) closes it. The enlarged chart is a
  // separate ECharts instance, so the subplot grid underneath is untouched.
  function openZoom(sub, result, showFit, colors, zoomStart, zoomEnd) {
    if (document.querySelector(".chart-zoom-mask")) { return; }
    var mask = document.createElement("div");
    mask.className = "chart-zoom-mask";
    var panel = document.createElement("div");
    panel.className = "chart-zoom";
    var title = document.createElement("h3");
    title.textContent = sub.title;
    var box = document.createElement("div");
    box.className = "chart-box";
    panel.appendChild(title);
    panel.appendChild(box);
    mask.appendChild(panel);
    document.body.appendChild(mask);

    var chart = echarts.init(box);
    chart.setOption(buildOption(sub.series, sub.yAxes, sub.days || result.days,
                                showFit, colors, true), true);
    // Open on the same window the small subplot was showing.
    if (typeof zoomStart === "number" && typeof zoomEnd === "number") {
      chart.dispatchAction({ type: "dataZoom", start: zoomStart, end: zoomEnd });
    }

    var onResize = function () { chart.resize(); };
    window.addEventListener("resize", onResize);
    function close() {
      window.removeEventListener("resize", onResize);
      chart.dispose();
      if (mask.parentNode) { mask.parentNode.removeChild(mask); }
    }
    mask.addEventListener("click", function (ev) {
      if (ev.target === mask) { close(); }
    });
  }

  // Weight and waist each get their own stacked chart with its own day window.
  // Nothing here binds drilldown: body records have no BP sessions behind them.
  function renderBody(container, result, showFit, colors) {
    container.innerHTML = "";
    var stack = document.createElement("div");
    stack.className = "body-charts";
    container.appendChild(stack);
    (result.subplots || []).forEach(function (sub) {
      var wrap = document.createElement("div");
      wrap.className = "subplot";
      // Attach before echarts.init: a detached container measures 0x0 and the
      // canvas would never be painted.
      stack.appendChild(wrap);
      var title = document.createElement("h3");
      title.textContent = sub.title;
      title.title = "当天测量多次取平均值";
      wrap.appendChild(title);
      var hasData = (sub.series || []).some(function (s) {
        return s.points && s.points.length;
      });
      if (!hasData) {
        var empty = document.createElement("p");
        empty.className = "muted body-empty";
        empty.textContent = "暂无记录";
        wrap.appendChild(empty);
      } else {
        var box = document.createElement("div");
        box.className = "chart-box";
        wrap.appendChild(box);
        var chart = makeChart(box);
        chart.setOption(buildOption(sub.series, sub.yAxes, sub.days || result.days,
                                    showFit, colors, true), true);
      }
    });
  }

  function renderCross(container, result, showFit, onPointClick, colors) {
    container.innerHTML = "";
    var grid = document.createElement("div");
    grid.className = "charts";
    container.appendChild(grid);
    result.subplots.forEach(function (sub) {
      var wrap = document.createElement("div");
      wrap.className = "subplot";
      // Hover hint for the double-click zoom; the native tooltip keeps it
      // unobtrusive and needs no extra overlay element.
      wrap.title = "双击大图预览";
      var title = document.createElement("h3");
      title.textContent = sub.title;
      wrap.appendChild(title);
      var box = document.createElement("div");
      box.className = "chart-box";
      wrap.appendChild(box);
      grid.appendChild(wrap);
      var chart = makeChart(box);
      chart.setOption(buildOption(sub.series, sub.yAxes, sub.days || result.days,
                                  showFit, colors, true), true);
      bindClick(chart, result, onPointClick);
      wrap.addEventListener("dblclick", function (ev) {
        ev.preventDefault();
        var dz = (chart.getOption().dataZoom || [])[0] || {};
        openZoom(sub, result, showFit, colors, dz.start, dz.end);
      });
    });
  }

  function attachMarks(seriesDefs, ref, enabled) {
    seriesDefs.forEach(function (def) {
      def.__markLines = null;
      if (!ref || !enabled) { return; }
      if (def.key === "sys") { def.__markLines = ref.sys; }
      if (def.key === "dia") { def.__markLines = ref.dia; }
    });
  }

  function render(container, result, opts) {
    opts = opts || {};
    var degree = (typeof opts.degree === "number") ? opts.degree : 2;
    var showFit = !!opts.fit && degree >= 1;
    var showRef = opts.refLines !== false;
    if (result.mode === "body") {
      // Body charts behave like the flat BP view: only the days that actually
      // have a measurement are plotted. Missing days get no synthesised node.
      var bodyReady = showFit
        ? Promise.all((result.subplots || []).map(function (sub) {
            return applyFits(sub.series, degree, sub.days || result.days);
          }))
        : Promise.resolve();
      return bodyReady.then(function () {
        renderBody(container, result, showFit, opts.colors);
      });
    }
    if (result.mode === "cross") {
      var all = [];
      result.subplots.forEach(function (s) {
        attachMarks(s.series, s.reference_lines, showRef);
        all = all.concat(s.series);
      });
      // Fit each subplot on its own axis window so the polynomial is never
      // evaluated outside the days that subplot actually covers.
      var crossReady = showFit
        ? Promise.all(result.subplots.map(function (sub) {
            return applyFits(sub.series, degree, sub.days || result.days);
          }))
        : Promise.resolve();
      return crossReady.then(function () {
        renderCross(container, result, showFit, opts.onPointClick, opts.colors);
      });
    }
    if (result.mode === "aggregate") {
      return prepareAggregate(result, degree).then(function () {
        attachMarks(result.series, result.reference_lines, showRef);
        renderSingle(container, result, showFit, opts.onPointClick, opts.colors,
                     true);
      });
    }
    attachMarks(result.series, result.reference_lines, showRef);
    var flatReady = showFit ? applyFits(result.series || [], degree, result.days) : Promise.resolve();
    return flatReady.then(function () {
      renderSingle(container, result, showFit, opts.onPointClick, opts.colors,
                   true);
    });
  }

  global.BPCharts = { render: render, COLORS: COLORS, AXIS_NAME: AXIS_NAME };
})(window);
