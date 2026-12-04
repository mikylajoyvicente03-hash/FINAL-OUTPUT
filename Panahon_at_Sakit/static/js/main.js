// [JS 8] WHAT THE PAGE REMEMBERS
// Objective: one object holds every choice. Controls change it, refresh() reads it.
const state = {
  disease: "dengue",
  city: "ALL",
  yearFrom: null,        // null = "the whole period this disease was tracked"
  yearTo: null,
  customYears: false,    // true once the visitor picks a year themselves
  freq: "weekly",
  climate: "rain_mm",
};
let meta = null;         // the catalogue from /api/meta (diseases, cities, weather variables, notes)
let latestRequest = 0;   // used to ignore answers that arrive after a newer click

// which particle animation each disease uses (the animations themselves are in themes.css)
const FX_BY_DISEASE = {
  dengue: "rain", leptospirosis: "rain", typhoid: "motes", cholera: "ripple", diarrhea: "ripple",
  "hepatitis-a": "motes", rotavirus: "motes", chikungunya: "motes", rabies: "stars",
};

const el = (id) => document.getElementById(id);
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);
const currentDisease = () => meta.diseases.find((d) => d.slug === state.disease);

// [JS 9] START UP
// Objective: load the catalogue, build the menus, then draw everything once.
async function start() {
  if (typeof Chart === "undefined") {
    showError("The chart library did not load. Check that static/js/vendor/chart.umd.min.js exists.");
    return;
  }
  try {
    meta = await getJSON("/api/meta");
  } catch (error) {
    showError(`${error.message} Run data_pipeline.py first, then app.py.`);
    return;
  }
  buildParticles();
  buildTabs();
  buildMenus();
  readAddressBar();
  setDisease(state.disease);
  syncControls();
  wireControls();
  fillFooter();
  setChartDefaults();
  await document.fonts.ready;      // wait for the fonts, so the charts use them
  refresh();
}

// [JS 10] BUILD THE PARTS OF THE PAGE THAT DEPEND ON THE DATA
function buildParticles() {
  // 32 empty <i> elements. Each gets random values that themes.css turns into motion.
  for (let i = 0; i < 32; i++) {
    const p = document.createElement("i");
    p.style.setProperty("--x", `${Math.random() * 100}%`);
    p.style.setProperty("--y", `${Math.random() * 100}%`);
    p.style.setProperty("--s", (0.4 + Math.random() * 0.9).toFixed(2));
    p.style.setProperty("--dur", `${(8 + Math.random() * 14).toFixed(1)}s`);
    p.style.setProperty("--delay", `-${(Math.random() * 20).toFixed(1)}s`);
    p.style.setProperty("--dx", `${Math.round(-60 + Math.random() * 120)}px`);
    el("fx").appendChild(p);
  }
}

function buildTabs() {
  const earliest = Math.min(...meta.diseases.map((d) => d.first_year));
  meta.diseases.forEach((d) => {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.dataset.slug = d.slug;
    tab.setAttribute("role", "tab");
    tab.textContent = d.label;
    if (d.first_year > earliest) {              // diseases tracked later get a small "2016+" note
      const note = document.createElement("span");
      note.className = "tab__note";
      note.textContent = `${d.first_year}+`;
      tab.appendChild(note);
    }
    tab.addEventListener("click", () => { setDisease(d.slug); refresh(); });
    el("tabs").appendChild(tab);
  });
  el("tabs").addEventListener("keydown", (event) => {    // left/right arrows move between tabs
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const slugs = meta.diseases.map((d) => d.slug);
    const step = event.key === "ArrowRight" ? 1 : -1;
    const next = slugs[(slugs.indexOf(state.disease) + step + slugs.length) % slugs.length];
    setDisease(next);
    document.querySelector(`.tab[data-slug="${next}"]`).focus();
    refresh();
  });
}

function addOption(select, value, text) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = text;
  select.appendChild(option);
}

function buildMenus() {
  addOption(el("city"), meta.all_cities_code, "All 12 cities combined");
  meta.cities.forEach((c) => addOption(el("city"), c.city_code, c.city_name));
  meta.climate.forEach((c) => addOption(el("climate"), c.key, c.label));
}

function fillYearMenus() {
  const d = currentDisease();
  for (const id of ["year-from", "year-to"]) {
    el(id).replaceChildren();
    for (let year = d.first_year; year <= d.last_year; year++) addOption(el(id), year, year);
  }
}

function fillFooter() {
  const addItem = (listId, text) => {
    const li = document.createElement("li");
    li.textContent = text;
    el(listId).appendChild(li);
  };
  meta.quality.limitations.forEach((text) => addItem("limitations", text));
  meta.quality.cleaning_actions.forEach((text) => addItem("cleaning", text));
  const q = meta.quality;
  el("checks-line").textContent = `${q.checks_passed} of ${q.checks_total} automatic checks passed when the data was last processed (${q.generated}).`;
  el("group-line").textContent = meta.credit;
}

// [JS 11] CHANGE THE DISEASE
// Objective: switching disease changes the photo, colours, particles, headline text and the
// year menus. CSS does the visual part: we only set two attributes on <body>.
function setDisease(slug) {
  state.disease = slug;
  const d = currentDisease();
  document.body.dataset.disease = slug;
  document.body.dataset.fx = FX_BY_DISEASE[slug];
  document.querySelectorAll(".plate").forEach((p) => p.classList.toggle("is-active", p.dataset.plate === slug));
  document.querySelectorAll(".tab").forEach((tab) => {
    const active = tab.dataset.slug === slug;
    tab.setAttribute("aria-selected", active);
    tab.tabIndex = active ? 0 : -1;
    if (active) tab.scrollIntoView({ inline: "center", block: "nearest" });
  });
  el("disease-title").textContent = d.label;
  el("disease-group").textContent = d.group_name;
  el("disease-blurb").textContent = d.blurb;
  document.title = `${d.label} | Panahon at Sakit`;

  // keep the visitor's chosen years if this disease covers them; otherwise use its full period
  const outside = state.yearTo < d.first_year || state.yearFrom > d.last_year;
  if (!state.customYears || outside) {
    state.yearFrom = d.first_year;
    state.yearTo = d.last_year;
    state.customYears = state.customYears && !outside;
  } else {
    state.yearFrom = clamp(state.yearFrom, d.first_year, d.last_year);
    state.yearTo = clamp(state.yearTo, d.first_year, d.last_year);
  }
  fillYearMenus();
  syncControls();
}

function syncControls() {          // make the menus show what `state` says
  el("city").value = state.city;
  el("climate").value = state.climate;
  el("year-from").value = state.yearFrom;
  el("year-to").value = state.yearTo;
  el("freq").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.freq === state.freq));
}

// [JS 12] REACT TO THE CONTROLS
function wireControls() {
  el("city").addEventListener("change", (e) => chooseCity(e.target.value));
  el("climate").addEventListener("change", (e) => { state.climate = e.target.value; refresh(); });
  el("year-from").addEventListener("change", (e) => {
    state.yearFrom = Number(e.target.value);
    if (state.yearFrom > state.yearTo) state.yearTo = state.yearFrom;   // never let "from" pass "to"
    state.customYears = true;
    syncControls();
    refresh();
  });
  el("year-to").addEventListener("change", (e) => {
    state.yearTo = Number(e.target.value);
    if (state.yearTo < state.yearFrom) state.yearFrom = state.yearTo;
    state.customYears = true;
    syncControls();
    refresh();
  });
  el("freq").querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => { state.freq = b.dataset.freq; syncControls(); refresh(); }));
  el("reset").addEventListener("click", () => {
    Object.assign(state, { city: "ALL", customYears: false, freq: "weekly", climate: "rain_mm" });
    setDisease(state.disease);
    refresh();
  });
}

function chooseCity(code) {
  state.city = code;
  syncControls();
  refresh();
}

// [JS 13] GET ALL THE ANSWERS AND DRAW THEM
// Objective: ask the server six questions at the same time (Promise.all), then draw.
// If the visitor clicks again before the answers arrive, the old answers are dropped.
async function refresh() {
  const thisRequest = ++latestRequest;
  el("grid").classList.add("is-loading");
  const params = {
    disease: state.disease, city: state.city, year_from: state.yearFrom, year_to: state.yearTo,
    freq: state.freq, climate: state.climate,
  };
  try {
    const [summary, series, season, cities, lags, alerts] = await Promise.all([
      getJSON("/api/summary", params),
      getJSON("/api/timeseries", params),
      getJSON("/api/seasonality", params),
      getJSON("/api/cities", params),
      getJSON("/api/lags", params),
      getJSON("/api/alerts", { ...params, limit: 10 }),
    ]);
    if (thisRequest !== latestRequest) return;          // a newer click replaced this one
    const climateLabel = meta.climate.find((c) => c.key === state.climate).label;
    renderSummary(summary);
    drawTimeChart(series);
    renderTimeInsight(series);
    renderAlerts(alerts);
    drawSeasonChart(season, climateLabel);
    renderSeasonInsight(season);
    drawLagChart(lags);
    renderLagInsight(lags);
    drawCityChart(cities, state.city, chooseCity);
    renderCityInsight(cities);
    hideError();
    saveToAddressBar();
  } catch (error) {
    if (thisRequest === latestRequest) showError(error.message);
  } finally {
    if (thisRequest === latestRequest) el("grid").classList.remove("is-loading");
  }
}

// [JS 14] WRITE THE NUMBERS AND SENTENCES
// Objective: every chart gets one plain sentence saying what it shows. Words like
// "weak" and "moderate" are a rough guide to the size of the correlation.
function describeStrength(rho) {
  const size = Math.round(Math.abs(rho) * 100) / 100;   // judge the number as it is shown, e.g. 0.198 shows as 0.20
  if (size < 0.2) return "no clear link";
  if (size < 0.4) return "weak";
  if (size < 0.6) return "moderate";
  return "strong";
}
function weeksEarlier(lag) {
  if (lag === 0) return "the same week";
  return `${lag} week${lag === 1 ? "" : "s"} earlier`;
}
function edgeNote(lag) {          // a best match at the edge may hide a longer delay
  return lag === meta.settings.max_lag_weeks
    ? ` That is the edge of the ${lag}-week window, so the real delay may be longer.` : "";
}
function average(value) {         // 724.57 -> "725", 0.43 -> "0.4"
  return value >= 10 ? formatNumber(Math.round(value)) : value.toFixed(1);
}

function renderSummary(s) {
  el("kpi-total").textContent = formatNumber(s.total_cases);
  el("kpi-total-sub").textContent = `${formatNumber(s.weeks)} weeks, ${s.average_per_week} a week`;
  el("kpi-peak").textContent = formatNumber(s.peak_week.cases);
  el("kpi-peak-sub").textContent = `week of ${formatDate(s.peak_week.week_start)}`;
  el("kpi-year").textContent = s.worst_year.year;
  el("kpi-year-sub").textContent = `${formatNumber(s.worst_year.cases)} cases`;
  el("kpi-flagged").textContent = s.flagged_weeks;
  el("kpi-flagged-sub").textContent = `${s.critical_weeks} critical${state.city === "ALL" ? ", combined total" : ""}`;

  const link = s.strongest_link;
  const where = state.city === "ALL" ? "across the 12 cities" : "in this city";
  if (!link) {
    el("strongest-link").textContent = "There is too little variation in the weekly counts to look for a weather link.";
  } else if (describeStrength(link.rho) === "no clear link") {
    el("strongest-link").textContent = `No weather variable shows a clear link ${where}. The closest is ` +
      `${link.label.toLowerCase()} from ${weeksEarlier(link.lag_weeks)} (${formatRho(link.rho)}).`;
  } else {
    el("strongest-link").textContent = `Strongest weather link ${where}: ${link.label.toLowerCase()} from ` +
      `${weeksEarlier(link.lag_weeks)} (${describeStrength(link.rho)}, ${formatRho(link.rho)}).${edgeNote(link.lag_weeks)}`;
  }
}

function renderTimeInsight(series) {
  const cases = series.cases;
  const top = cases.indexOf(Math.max(...cases));
  let text;
  if (series.filters.freq === "weekly") {
    text = `Dots mark flagged weeks: red is critical (z of ${meta.settings.z_critical} or more), amber is elevated (${meta.settings.z_elevated} or more).`;
  } else {
    const unit = series.filters.freq === "monthly" ? "month" : "year";
    text = `Highest ${unit}: ${tooltipTitle(series.labels[top], series.filters.freq)}, ${formatNumber(cases[top])} cases.`;
  }
  el("insight-time").textContent = text;
  el("chart-time").setAttribute("aria-label", `Cases and ${series.climate_label.toLowerCase()} over time. ${text}`);
}

function renderAlerts(data) {
  const body = el("alerts-body");
  body.replaceChildren();
  el("sub-alerts").textContent =
    `A week is flagged when cases run at least ${meta.settings.z_elevated} standard deviations above that city's own ` +
    `average (z), with at least ${meta.settings.min_alert_cases} cases.` +
    (state.city === "ALL" ? " Click a row to open that city." : "");
  if (!data.alerts.length) {
    const row = body.insertRow();
    const cell = row.insertCell();
    cell.colSpan = 5;
    cell.className = "empty";
    cell.textContent = "No week reached the flag threshold. With so few cases a week, an outbreak cannot stand out.";
    el("insight-alerts").textContent = "Nothing flagged in these years.";
    return;
  }
  data.alerts.forEach((a) => {
    const row = body.insertRow();
    row.title = a.summary;                      // the one-line description from DiseaseClimateRecord
    row.insertCell().textContent = formatDate(a.week_start);
    row.insertCell().textContent = a.city_name;
    const cases = row.insertCell();
    cases.className = "num";
    cases.textContent = formatNumber(a.cases);
    const z = row.insertCell();
    z.className = "num";
    z.textContent = a.z_score.toFixed(1);
    const level = document.createElement("span");
    level.className = `level level--${a.alert}`;
    level.textContent = a.alert;
    row.insertCell().appendChild(level);
    if (state.city === "ALL") {                 // drill down: open the city this row belongs to
      const city = meta.cities.find((c) => c.city_name === a.city_name);
      row.classList.add("is-clickable");
      row.addEventListener("click", () => chooseCity(city.city_code));
    }
  });
  const what = state.city === "ALL" ? "city-weeks" : "weeks";
  el("insight-alerts").textContent = `Showing the ${data.alerts.length} highest of ${formatNumber(data.flagged_total)} flagged ${what}, ranked by z.`;
}

function renderSeasonInsight(data) {
  el("sub-season").textContent = `The average week in each month, across the years you picked. Bars use the left scale (cases). ` +
    `The line is ${meta.climate.find((c) => c.key === state.climate).label.toLowerCase()}, on the right.`;
  const high = data.avg_cases.indexOf(Math.max(...data.avg_cases));
  const low = data.avg_cases.indexOf(Math.min(...data.avg_cases));
  const text = `Cases run highest in ${MONTH_NAMES[high]}, about ${average(data.avg_cases[high])} a week, ` +
    `and lowest in ${MONTH_NAMES[low]}, about ${average(data.avg_cases[low])}.`;
  el("insight-season").textContent = text;
  el("chart-season").setAttribute("aria-label", `Average weekly cases by month. ${text}`);
}

function renderLagInsight(data) {
  let text;
  if (!data.lags.length) {
    text = "There is too little variation in the weekly counts to measure a delay here.";
  } else {
    const rho = data.rho[data.lags.indexOf(data.best_lag)];
    const label = data.climate_label.toLowerCase();
    if (describeStrength(rho) === "no clear link") {
      text = `No clear match with ${label}. The tallest bar is only ${formatRho(rho)}, at ${weeksEarlier(data.best_lag)}.`;
    } else {
      text = `Cases match ${label} best from ${weeksEarlier(data.best_lag)} (${describeStrength(rho)}, ${formatRho(rho)}).` +
        edgeNote(data.best_lag) + (rho < 0 ? " Negative means cases rise when this weather is lower." : "");
    }
  }
  el("insight-lag").textContent = text;
  el("chart-lag").setAttribute("aria-label", `Match between cases and earlier weather. ${text}`);
}

function renderCityInsight(data) {
  const top = data.cities[0];
  const insight = el("insight-cities");
  insight.textContent = `${top.city_name} reported the most: ${formatNumber(top.total_cases)} cases. ` +
    `These are raw counts, so bigger cities naturally lead.`;
  insight.title = `Ranked with the selection sort from Lab 5: ${data.comparisons} comparisons, ${data.swaps} swaps.`;
  el("chart-cities").setAttribute("aria-label", `Total cases by city. ${insight.textContent}`);
}

// [JS 15] ERRORS AND THE ADDRESS BAR
// Objective: show problems in plain words, and keep the choices in the address bar
// (e.g. #d=cholera&c=ALL) so a refresh or a shared link opens the same view.
function showError(message) {
  el("error").textContent = message;
  el("error").hidden = false;
}
function hideError() {
  el("error").hidden = true;
}

function saveToAddressBar() {
  const params = new URLSearchParams({ d: state.disease, c: state.city, f: state.freq, w: state.climate });
  if (state.customYears) {
    params.set("from", state.yearFrom);
    params.set("to", state.yearTo);
  }
  history.replaceState(null, "", "#" + params.toString());
}

function readAddressBar() {
  // Only accept values that really exist, so a mistyped link cannot break the page.
  const p = new URLSearchParams(location.hash.slice(1));
  if (meta.diseases.some((d) => d.slug === p.get("d"))) state.disease = p.get("d");
  if (p.get("c") === meta.all_cities_code || meta.cities.some((c) => c.city_code === p.get("c"))) state.city = p.get("c");
  if (["weekly", "monthly", "yearly"].includes(p.get("f"))) state.freq = p.get("f");
  if (meta.climate.some((c) => c.key === p.get("w"))) state.climate = p.get("w");
  const from = Number(p.get("from"));
  const to = Number(p.get("to"));
  if (Number.isInteger(from) && Number.isInteger(to) && from > 0 && from <= to) {
    state.yearFrom = from;
    state.yearTo = to;
    state.customYears = true;
  }
}

start();
