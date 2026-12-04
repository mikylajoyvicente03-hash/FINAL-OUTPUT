// [JS 2] SMALL HELPERS
// Objective: turn raw values into text people can read.
const numberFormat = new Intl.NumberFormat("en-US");
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function formatNumber(value) {
  return value === null || value === undefined ? "–" : numberFormat.format(value);   // 265372 -> "265,372"
}
function formatDate(iso) {                       // "2019-07-29" -> "29 Jul 2019"
  const [year, month, day] = iso.split("-").map(Number);   // plain text maths: no time zones to go wrong
  return `${day} ${MONTH_NAMES[month - 1]} ${year}`;
}
function formatRho(value) {                      // -0.12 -> "−0.12" (a real minus sign)
  return value.toFixed(2).replace("-", "−");
}
function cssVar(name) {                          // read a colour from the CSS, e.g. "--accent"
  return getComputedStyle(document.body).getPropertyValue(name).trim();
}
function fade(hex, alpha) {                      // "#7fd6b8" -> "rgba(127, 214, 184, 0.4)"
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

// [JS 3] SETTINGS THAT ARE THE SAME FOR EVERY CHART
const charts = {};                               // the chart objects we have drawn so far

function setChartDefaults() {
  Chart.defaults.font.family = cssVar("--sans");
  Chart.defaults.font.size = 12;
  Chart.defaults.color = cssVar("--ink-dim");
  Chart.defaults.borderColor = "rgba(236, 231, 220, 0.1)";
  Chart.defaults.maintainAspectRatio = false;    // let the CSS decide each chart's height
  Chart.defaults.plugins.tooltip.backgroundColor = "rgba(8, 10, 10, 0.95)";
  Chart.defaults.plugins.tooltip.borderColor = "rgba(236, 231, 220, 0.25)";
  Chart.defaults.plugins.tooltip.borderWidth = 1;
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.titleColor = cssVar("--ink");
  Chart.defaults.plugins.tooltip.bodyColor = cssVar("--ink");
}

function makeChart(key, canvasId, config) {      // throw away the old chart, draw a new one
  if (charts[key]) charts[key].destroy();
  charts[key] = new Chart(document.getElementById(canvasId), config);
}
function clearChart(key) {
  if (charts[key]) { charts[key].destroy(); delete charts[key]; }
}
const gridColor = "rgba(236, 231, 220, 0.08)";

// [JS 4] CHART 1: CASES AND WEATHER OVER TIME
// Objective: two lines on two scales. Cases on the left, the chosen weather on the right.
// Weekly view also gets dots on the weeks the pipeline flagged as unusual.
function yearOnlyTicks(freq) {
  // Show a label only where the year changes, otherwise 780 dates would overlap.
  // On a narrow screen there is no room for every year, so show every 2nd or 3rd one.
  return function (value, index, ticks) {
    const label = this.getLabelForValue(value);
    const step = this.chart.width < 400 ? 3 : this.chart.width < 560 ? 2 : 1;
    const year = Number(label.slice(0, 4));
    if (year % step !== 0) return "";
    if (freq === "yearly") return label;
    const previous = index > 0 ? this.getLabelForValue(ticks[index - 1].value) : "";
    return label.slice(0, 4) !== previous.slice(0, 4) ? label.slice(0, 4) : "";
  };
}

function tooltipTitle(label, freq) {
  if (freq === "weekly") return "Week of " + formatDate(label);
  if (freq === "monthly") {
    return new Date(label + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
  }
  return label;
}

function drawTimeChart(series) {
  const accent = cssVar("--accent");
  const accent2 = cssVar("--accent-2");
  const freq = series.filters.freq;
  const weekly = freq === "weekly";
  const perUnit = { weekly: "week", monthly: "month", yearly: "year" }[freq];
  const climateUnit = series.climate_unit
    ? ` (${series.climate_unit}${series.filters.climate === "rain_mm" ? " per week" : ""})` : "";

  const datasets = [
    {   // the cases
      type: freq === "yearly" ? "bar" : "line", label: "Cases", data: series.cases, yAxisID: "y",
      borderColor: accent, backgroundColor: fade(accent, freq === "yearly" ? 0.8 : 0.26),
      fill: freq !== "yearly", borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.12, order: 2,
    },
    {   // the weather
      type: "line", label: series.climate_label, data: series.climate, yAxisID: "y1",   // the weather is context, so keep it quiet
      borderColor: fade(accent2, 0.42), backgroundColor: fade(accent2, 0.07), fill: true,
      borderWidth: 1, pointRadius: 0, pointHoverRadius: 3, tension: 0.2, order: 3,
    },
  ];
  if (weekly) {
    datasets.push({   // dots on flagged weeks (null = no dot)
      type: "line", label: "Flagged week", yAxisID: "y", showLine: false, order: 1,
      data: series.cases.map((cases, i) => (series.alerts[i] === "normal" ? null : cases)),
      pointRadius: series.alerts.map((a) => (a === "critical" ? 5 : 3.5)),
      pointBackgroundColor: series.alerts.map((a) => (a === "critical" ? cssVar("--critical") : cssVar("--elevated"))),
      pointBorderColor: "#0b0f10", pointBorderWidth: 1,
    });
  }

  makeChart("time", "chart-time", {
    type: freq === "yearly" ? "bar" : "line",
    data: { labels: series.labels, datasets },
    options: {
      interaction: { mode: "index", intersect: false },   // hovering anywhere shows that week for both lines
      animation: { duration: 350 },
      plugins: {
        legend: {
          align: "end",
          labels: { usePointStyle: true, boxWidth: 7, boxHeight: 7, color: cssVar("--ink-dim"),
                    filter: (item) => item.text !== "Flagged week" },
        },
        tooltip: {
          filter: (item) => item.dataset.label !== "Flagged week",
          callbacks: {
            title: (items) => tooltipTitle(items[0].label, freq),
            label: (item) => {
              const unit = item.datasetIndex === 1 ? ` ${series.climate_unit}` : "";
              return `${item.dataset.label}: ${item.parsed.y === null ? "no data" : formatNumber(item.parsed.y) + unit}`;
            },
            footer: (items) => {
              const level = weekly ? series.alerts[items[0].dataIndex] : "normal";
              return level === "normal" ? "" : `Flagged: ${level}`;
            },
          },
        },
      },
      scales: {
        x: { grid: { display: false, drawTicks: false }, ticks: { autoSkip: false, maxRotation: 0, minRotation: 0, callback: yearOnlyTicks(freq) } },
        y: { beginAtZero: true, position: "left", grid: { color: gridColor },
             title: { display: true, text: `Cases per ${perUnit}` }, ticks: { callback: (v) => formatNumber(v) } },
        y1: { position: "right", beginAtZero: series.filters.climate === "rain_mm", grid: { drawOnChartArea: false },
              title: { display: true, text: series.climate_label + climateUnit } },
      },
    },
  });
}

// [JS 5] CHART 2: THE AVERAGE WEEK IN EACH MONTH
// Objective: bars for cases, a line for the weather. The tallest bar is drawn brightest.
function drawSeasonChart(data, climateLabel) {
  const accent = cssVar("--accent");
  const accent2 = cssVar("--accent-2");
  const peak = data.avg_cases.indexOf(Math.max(...data.avg_cases));
  makeChart("season", "chart-season", {
    type: "bar",
    data: {
      labels: MONTH_NAMES,
      datasets: [
        { type: "bar", label: "Average weekly cases", data: data.avg_cases, yAxisID: "y", borderRadius: 2, order: 2,
          backgroundColor: data.avg_cases.map((_, i) => fade(accent, i === peak ? 0.95 : 0.42)) },
        { type: "line", label: climateLabel, data: data.climate, yAxisID: "y1", order: 1,
          borderColor: accent2, backgroundColor: accent2, borderWidth: 1.8, pointRadius: 2.5, tension: 0.3 },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { autoSkip: false, maxRotation: 0, minRotation: 0, font: { size: 10.5 } } },
        y: { beginAtZero: true, grid: { color: gridColor } },
        y1: { position: "right", grid: { drawOnChartArea: false } },
      },
    },
  });
}

// [JS 6] CHART 3: HOW CLOSELY CASES MATCH EARLIER WEATHER
// Objective: one bar per delay (0 to 12 weeks). The best match is drawn brightest.
// Bars above zero mean "more of this weather, more cases"; below zero means the opposite.
function drawLagChart(data) {
  if (!data.lags.length) { clearChart("lag"); return; }
  const accent = cssVar("--accent");
  const accent2 = cssVar("--accent-2");
  const best = data.lags.indexOf(data.best_lag);
  makeChart("lag", "chart-lag", {
    type: "bar",
    data: {
      labels: data.lags,
      datasets: [{
        label: "Match", data: data.rho, borderRadius: 2,
        backgroundColor: data.rho.map((r, i) => fade(r >= 0 ? accent : accent2, i === best ? 1 : 0.4)),
      }],
    },
    options: {
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title: (items) => `Weather from ${items[0].label} week${items[0].label === "1" ? "" : "s"} earlier`,
            label: (item) => `Match: ${formatRho(item.parsed.y)}`,
          },
        },
      },
      scales: {
        x: { grid: { display: false }, title: { display: true, text: "Weeks earlier" } },
        y: { suggestedMin: -0.2, suggestedMax: 0.6, title: { display: true, text: "Match (rank correlation)" },
             grid: { color: (ctx) => (ctx.tick.value === 0 ? "rgba(236, 231, 220, 0.45)" : gridColor) } },   // brighter zero line
      },
    },
  });
}

// [JS 7] CHART 4: CITIES SIDE BY SIDE
// Objective: horizontal bars, biggest first. Clicking a bar calls onPick(cityCode) so the
// rest of the page can switch to that city.
function drawCityChart(data, selectedCity, onPick) {
  const accent = cssVar("--accent");
  makeChart("cities", "chart-cities", {
    type: "bar",
    data: {
      labels: data.cities.map((c) => c.city_name),
      datasets: [{
        label: "Cases", data: data.cities.map((c) => c.total_cases), borderRadius: 2,
        backgroundColor: data.cities.map((c) =>
          fade(accent, selectedCity === "ALL" || c.city_code === selectedCity ? 0.9 : 0.32)),   // dim the cities not selected
      }],
    },
    options: {
      indexAxis: "y",                                       // horizontal bars
      onClick: (event, elements) => { if (elements.length) onPick(data.cities[elements[0].index].city_code); },
      onHover: (event, elements) => { event.native.target.style.cursor = elements.length ? "pointer" : "default"; },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (item) => `${formatNumber(item.parsed.x)} cases` } },
      },
      scales: {
        x: { grid: { color: gridColor }, ticks: { callback: (v) => formatNumber(v) } },
        y: { grid: { display: false } },
      },
    },
  });
}
