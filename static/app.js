const state = {
  selected: {
    symbol: "AAPL",
    name: "Apple Inc.",
    sector: "Technology",
    industry: "Consumer Electronics",
  },
  loading: false,
  requestId: 0,
  lastSignals: [],
  lastTradePlans: [],
  trackedTrades: [],
  lastWalkForward: null,
  lastPineCode: "",
  lastWalkForwardPineCode: "",
  lastMarketAgent: null,
  lastYearMatch: null,
};

const els = {
  stockList: document.querySelector("#stockList"),
  searchInput: document.querySelector("#searchInput"),
  sectorFilter: document.querySelector("#sectorFilter"),
  industryFilter: document.querySelector("#industryFilter"),
  refreshListings: document.querySelector("#refreshListings"),
  runAnalysis: document.querySelector("#runAnalysis"),
  runWalkForward: document.querySelector("#runWalkForward"),
  walkForwardDateInput: document.querySelector("#walkForwardDateInput"),
  walkForwardResults: document.querySelector("#walkForwardResults"),
  walkForwardScript: document.querySelector("#walkForwardScript"),
  copyWalkForward: document.querySelector("#copyWalkForward"),
  showConclusion: document.querySelector("#showConclusion"),
  walkForwardConclusion: document.querySelector("#walkForwardConclusion"),
  statusLine: document.querySelector("#statusLine"),
  selectedSymbol: document.querySelector("#selectedSymbol"),
  selectedName: document.querySelector("#selectedName"),
  selectedMeta: document.querySelector("#selectedMeta"),
  asOfInput: document.querySelector("#asOfInput"),
  endDateInput: document.querySelector("#endDateInput"),
  yearsInput: document.querySelector("#yearsInput"),
  minWindowInput: document.querySelector("#minWindowInput"),
  maxWindowInput: document.querySelector("#maxWindowInput"),
  signalsGrid: document.querySelector("#signalsGrid"),
  tradePlans: document.querySelector("#tradePlans"),
  trackedTrades: document.querySelector("#trackedTrades"),
  sendTradeReport: document.querySelector("#sendTradeReport"),
  runMarketAgent: document.querySelector("#runMarketAgent"),
  agentResult: document.querySelector("#agentResult"),
  runYearMatch: document.querySelector("#runYearMatch"),
  yearMatchSummary: document.querySelector("#yearMatchSummary"),
  yearMatchChart: document.querySelector("#yearMatchChart"),
  tradingViewExport: document.querySelector("#tradingViewExport"),
  pineCode: document.querySelector("#pineCode"),
  copyPine: document.querySelector("#copyPine"),
  eventPresets: document.querySelector("#eventPresets"),
  predictionModels: document.querySelector("#predictionModels"),
  excludedYearsInput: document.querySelector("#excludedYearsInput"),
  excludedYearsPreview: document.querySelector("#excludedYearsPreview"),
  clearExcludedYears: document.querySelector("#clearExcludedYears"),
  stockCount: document.querySelector("#stock-count"),
  enrichedCount: document.querySelector("#enriched-count"),
};

function setStatus(message, type = "info") {
  els.statusLine.textContent = message;
  els.statusLine.classList.toggle("error", type === "error");
}

function setLoading(isLoading) {
  state.loading = isLoading;
  els.runAnalysis.disabled = isLoading;
  els.runWalkForward.disabled = isLoading;
  els.runMarketAgent.disabled = isLoading || state.lastSignals.length === 0;
  els.runYearMatch.disabled = isLoading;
  els.sendTradeReport.disabled = isLoading;
  els.refreshListings.disabled = isLoading;
  els.copyWalkForward.disabled = isLoading || !state.lastWalkForward;
  els.showConclusion.disabled = isLoading || !state.lastWalkForward;
}

function updateSelected(stock, cancelPending = true) {
  if (cancelPending) {
    state.requestId += 1;
    setLoading(false);
  }
  state.selected = stock;
  els.selectedSymbol.textContent = stock.symbol;
  els.selectedName.textContent = stock.name || stock.symbol;
  const meta = [stock.sector, stock.industry || stock.exchange].filter(Boolean).join(" · ");
  els.selectedMeta.textContent = meta || "Secteur et industrie a enrichir";
  document.querySelectorAll(".stock-row").forEach((row) => {
    row.classList.toggle("active", row.dataset.symbol === stock.symbol);
  });
  if (cancelPending) {
    clearTradingViewExport();
    clearWalkForward();
    clearMarketAgent();
    clearYearMatch();
  }
  setStatus(`${stock.symbol} selectionne. Lance l'analyse quand tu veux comparer sa saisonnalite.`);
}

function renderStocks(stocks) {
  els.stockList.innerHTML = "";
  stocks.forEach((stock) => {
    const button = document.createElement("button");
    button.className = "stock-row";
    button.dataset.symbol = stock.symbol;
    button.innerHTML = `
      <strong>${escapeHtml(stock.symbol)}</strong>
      <span>${escapeHtml(stock.name || stock.symbol)}</span>
      <small>${escapeHtml(stock.sector || stock.exchange || "US stock")}</small>
    `;
    button.addEventListener("click", () => updateSelected(stock));
    els.stockList.appendChild(button);
  });
}

function updateFacets(facets) {
  els.stockCount.textContent = facets.total;
  els.enrichedCount.textContent = facets.enriched;
  fillSelect(els.sectorFilter, facets.sectors, "Tous");
  fillSelect(els.industryFilter, facets.industries, "Toutes");
}

function fillSelect(select, values, firstLabel) {
  const current = select.value;
  select.innerHTML = `<option value="">${firstLabel}</option>`;
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
  select.value = values.includes(current) ? current : "";
}

async function loadStocks() {
  const params = new URLSearchParams({
    q: els.searchInput.value.trim(),
    sector: els.sectorFilter.value,
    industry: els.industryFilter.value,
    limit: "120",
  });
  const response = await fetch(`/api/stocks?${params}`);
  const data = await response.json();
  renderStocks(data.stocks);
  updateFacets(data.facets);
}

async function refreshListings() {
  setLoading(true);
  setStatus("Rafraichissement des tickers US depuis Nasdaq Trader...");
  try {
    const response = await fetch("/api/refresh-listings", { method: "POST" });
    const data = await response.json();
    updateFacets(data.facets);
    await loadStocks();
    setStatus(`${data.count} tickers US charges dans la base locale.`);
  } catch (error) {
    setStatus(`Impossible de rafraichir la base: ${error.message}`, "error");
  } finally {
    setLoading(false);
  }
}

async function runAnalysis() {
  const requestId = ++state.requestId;
  const requestedSymbol = state.selected.symbol;
  setLoading(true);
  setStatus(`Analyse de ${requestedSymbol}: telechargement des prix et calcul saisonnier...`);
  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ticker: requestedSymbol,
        as_of: els.asOfInput.value,
        end_date: els.endDateInput.value,
        years: Number(els.yearsInput.value),
        min_window: Number(els.minWindowInput.value),
        max_window: Number(els.maxWindowInput.value),
        excluded_years: getExcludedYears(),
        prediction_models: getPredictionModels(),
      }),
    });
    const data = await response.json();
    if (requestId !== state.requestId) {
      return;
    }
    if (!response.ok) {
      throw new Error(data.error || "Analyse impossible.");
    }
    updateSelected(data.stock, false);
    updateFacets(data.facets);
    state.lastSignals = data.signals;
    state.lastTradePlans = data.trade_plans || [];
    renderSignals(data.signals);
    renderTradePlans(state.lastTradePlans);
    renderTradingViewExport(data.stock, data.signals);
    clearMarketAgent(false);
    els.runMarketAgent.disabled = false;
    Plotly.react("chart", data.figure.data, data.figure.layout, { responsive: true });
    const excludedText = data.paths.excluded_years?.length
      ? ` Annees exclues: ${data.paths.excluded_years.join(", ")}.`
      : "";
    const coverageText = buildCoverageText(data.paths);
    const modelText = data.paths.prediction_models?.length
      ? ` Modeles: ${data.paths.prediction_models.join(", ")}.`
      : "";
    setStatus(`${data.stock.symbol}: ${data.paths.years.length} annees comparees, ${data.paths.days} jours de bourse max.${coverageText}${excludedText}${modelText}`);
  } catch (error) {
    if (requestId === state.requestId) {
      setStatus(error.message, "error");
    }
  } finally {
    if (requestId === state.requestId) {
      setLoading(false);
    }
  }
}

async function runMarketAgent() {
  if (!state.lastSignals.length) {
    setStatus("Lance d'abord une analyse saisonniere avant l'agent marche.", "error");
    return;
  }

  const requestedSymbol = state.selected.symbol;
  setLoading(true);
  setStatus(`ChatGPT Agent analyse ${requestedSymbol}, SPY, QQQ, IWM, VIX et le secteur...`);
  els.agentResult.className = "agent-result loading";
  els.agentResult.innerHTML = "Analyse du contexte de marche en cours...";

  try {
    const response = await fetch("/api/market-agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ticker: requestedSymbol,
        signals: state.lastSignals,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Agent marche indisponible.");
    }
    state.lastMarketAgent = data;
    renderMarketAgent(data);
    setStatus(`${data.ticker}: agent marche termine. Verdict: ${data.conclusion.title}.`);
  } catch (error) {
    els.agentResult.className = "agent-result error";
    els.agentResult.innerHTML = escapeHtml(error.message);
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

async function runYearMatch() {
  const requestedSymbol = state.selected.symbol;
  setLoading(true);
  setStatus(`Comparaison YTD de ${requestedSymbol} avec les annees precedentes...`);
  els.yearMatchSummary.className = "year-match-summary loading";
  els.yearMatchSummary.innerHTML = "Recherche de l'annee historique la plus proche...";

  try {
    const response = await fetch("/api/year-match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ticker: requestedSymbol,
        as_of: els.asOfInput.value,
        years: Number(els.yearsInput.value),
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Comparaison impossible.");
    }
    state.lastYearMatch = data;
    renderYearMatch(data);
    setStatus(`${data.ticker}: annee la plus proche ${data.best_match.year}, correlation ${formatNullablePct(data.best_match.correlation_pct)}.`);
  } catch (error) {
    els.yearMatchSummary.className = "year-match-summary error";
    els.yearMatchSummary.innerHTML = escapeHtml(error.message);
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

async function runWalkForward() {
  const requestedSymbol = state.selected.symbol;
  setLoading(true);
  setStatus(`Verification hors echantillon de ${requestedSymbol}...`);
  try {
    const response = await fetch("/api/walk-forward", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ticker: requestedSymbol,
        as_of: els.walkForwardDateInput.value,
        end_date: getWalkForwardEndDate(),
        years: Number(els.yearsInput.value),
        min_window: Number(els.minWindowInput.value),
        max_window: Number(els.maxWindowInput.value),
        excluded_years: getExcludedYears(),
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Verification impossible.");
    }
    renderWalkForward(data);
    setStatus(`${data.ticker}: verification terminee de ${data.verified_from} a ${data.verified_to}.`);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

function renderWalkForward(data) {
  state.lastWalkForward = data;
  state.lastWalkForwardPineCode = buildWalkForwardPineScript(data);
  els.walkForwardResults.hidden = false;
  els.walkForwardScript.hidden = false;
  els.copyWalkForward.disabled = false;
  els.showConclusion.disabled = false;
  els.walkForwardConclusion.hidden = false;
  els.walkForwardScript.value = state.lastWalkForwardPineCode;
  renderConclusion(data.conclusion || evaluateConclusion(data));

  const rows = data.results
    .map((row) => {
      const actual = row.actual_return_pct;
      const actualClass = Number(actual) >= 0 ? "positive" : "negative";
      return `
        <tr>
          <td><strong>${escapeHtml(row.side)}</strong></td>
          <td>${escapeHtml(row.entry_month_day)} -> ${escapeHtml(row.exit_month_day)}</td>
          <td>${escapeHtml(row.actual_entry_date || "-")} -> ${escapeHtml(row.actual_exit_date || "-")}</td>
          <td>${formatNullablePrice(row.actual_entry_close)} -> ${formatNullablePrice(row.actual_exit_close)}</td>
          <td class="${actualClass}">${formatNullablePct(actual)}</td>
          <td>${escapeHtml(row.status)}</td>
        </tr>
      `;
    })
    .join("");

  els.walkForwardResults.innerHTML = `
    <div class="walk-forward-summary">
      Test comme si on etait le ${escapeHtml(data.simulated_date)}.
      Fenetre: ${escapeHtml(data.simulated_date)} -> ${escapeHtml(data.window_end_date || "-")}.
      Entrainement: ${data.training_start_year}-${data.training_end_year}.
      Annees exclues: ${data.excluded_years?.length ? escapeHtml(data.excluded_years.join(", ")) : "aucune"}.
      Verification: ${escapeHtml(data.verified_from)} -> ${escapeHtml(data.verified_to)}.
    </div>
    <table class="result-table">
      <thead>
        <tr>
          <th>Side</th>
          <th>Signal</th>
          <th>Dates reelles</th>
          <th>Prix</th>
          <th>Resultat</th>
          <th>Statut</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function clearWalkForward() {
  state.lastWalkForward = null;
  state.lastWalkForwardPineCode = "";
  els.walkForwardResults.hidden = true;
  els.walkForwardResults.innerHTML = "";
  els.walkForwardScript.hidden = true;
  els.walkForwardScript.value = "";
  els.walkForwardConclusion.hidden = true;
  els.walkForwardConclusion.className = "conclusion-box";
  els.walkForwardConclusion.innerHTML = "";
  els.copyWalkForward.disabled = true;
  els.showConclusion.disabled = true;
}

function showWalkForwardConclusion() {
  if (!state.lastWalkForward) {
    return;
  }
  const conclusion = state.lastWalkForward.conclusion || evaluateConclusion(state.lastWalkForward);
  renderConclusion(conclusion);
}

function renderConclusion(conclusion) {
  const verdict = conclusion.verdict || (
    conclusion.isPartial || conclusion.is_partial
      ? "partial"
      : (conclusion.isConclusive || conclusion.is_conclusive ? "conclusive" : "not_conclusive")
  );
  const className = verdict === "partial"
    ? "partial"
    : (verdict === "conclusive" ? "conclusive" : "not-conclusive");
  els.walkForwardConclusion.hidden = false;
  els.walkForwardConclusion.className = `conclusion-box ${className}`;
  els.walkForwardConclusion.innerHTML = `
    <strong>${conclusion.title}</strong><br>
    ${conclusion.message}
  `;
}

function evaluateConclusion(data) {
  const completed = data.results.filter((row) => row.actual_return_pct !== null && row.actual_return_pct !== undefined);
  const totalReturn = completed.reduce((sum, row) => sum + Number(row.actual_return_pct), 0);
  const positives = completed.filter((row) => Number(row.actual_return_pct) > 0).length;
  const tested = completed.length;
  if (tested > 0 && positives === tested && totalReturn > 0) {
    return {
      verdict: "conclusive",
      isConclusive: true,
      title: "Test concluant",
      message: `Tous les signaux testes sont gagnants (${positives}/${tested}) et le total est positif (${formatNullablePct(totalReturn)}).`,
      total_return_pct: totalReturn,
    };
  }
  if (tested > 0 && positives > 0 && totalReturn > 0) {
    return {
      verdict: "partial",
      isPartial: true,
      title: "Test partiellement concluant",
      message: `Le resultat total est positif (${formatNullablePct(totalReturn)}), mais seulement ${positives}/${tested} signal(s) sont gagnants. ${tested - positives} signal(s) n'ont pas fonctionne.`,
      total_return_pct: totalReturn,
    };
  }
  return {
    verdict: "not_conclusive",
    isConclusive: false,
    title: "Test non concluant",
    message: `Le total des resultats testes n'est pas positif (${formatNullablePct(totalReturn)}), avec ${positives}/${tested} signal(s) gagnant(s).`,
    total_return_pct: totalReturn,
  };
}

function buildWalkForwardExport(data) {
  if (data.export_text) {
    return data.export_text;
  }
  const conclusion = data.conclusion || evaluateConclusion(data);
  const resultLines = data.results
    .map((row) => {
      return `${row.side}: signal ${row.entry_month_day}->${row.exit_month_day}, reel ${row.actual_entry_date || "-"}->${row.actual_exit_date || "-"}, resultat ${formatNullablePct(row.actual_return_pct)}, statut ${row.status}`;
    })
    .join("\n");
  return `${data.command}

# Resume
# ${data.ticker} | date simulee ${data.simulated_date}
# Entrainement ${data.training_start_year}-${data.training_end_year}
# Verification ${data.verified_from} -> ${data.verified_to}

# Conclusion
# ${conclusion.title}
# ${conclusion.message}

# Resultats
${resultLines}`;
}

async function copyWalkForward() {
  const text = state.lastWalkForwardPineCode || els.walkForwardScript.value;
  if (!text) {
    return;
  }
  copyFromTextarea(els.walkForwardScript, text, els.copyWalkForward, "Script TradingView du test copie. Colle-le dans Pine Editor.");
}

function buildWalkForwardPineScript(data) {
  const longResult = data.results.find((row) => row.side === "LONG");
  const shortResult = data.results.find((row) => row.side === "SHORT");
  const title = `${data.ticker} Walk Forward Test`;
  const conclusion = data.conclusion || evaluateConclusion(data);
  const longEntry = dateParts(longResult?.actual_entry_date);
  const longExit = dateParts(longResult?.actual_exit_date);
  const shortEntry = dateParts(shortResult?.actual_entry_date);
  const shortExit = dateParts(shortResult?.actual_exit_date);

  return `//@version=6
indicator("${title}", overlay=true, max_labels_count=100, max_lines_count=100)

// Test hors echantillon genere par Seasonal Overlay.
// Date simulee: ${data.simulated_date}
// Fenetre testee: ${data.simulated_date} -> ${data.window_end_date || "-"}
// Entrainement: ${data.training_start_year}-${data.training_end_year}
// Verification: ${data.verified_from} -> ${data.verified_to}
// Annees exclues: ${data.excluded_years?.length ? data.excluded_years.join(", ") : "aucune"}
// Conclusion: ${conclusion.title} - ${conclusion.message}

showLines = input.bool(true, "Afficher les lignes", group="Affichage")
showLabels = input.bool(true, "Afficher les labels", group="Affichage")
showTable = input.bool(true, "Afficher le tableau", group="Affichage")

sameDay(y, m, d) =>
    year(time) == y and month(time) == m and dayofmonth(time) == d

firstBarOfDay(condition) =>
    condition and not condition[1]

longEntry = firstBarOfDay(sameDay(${longEntry.year}, ${longEntry.month}, ${longEntry.day}))
longExit = firstBarOfDay(sameDay(${longExit.year}, ${longExit.month}, ${longExit.day}))
shortEntry = firstBarOfDay(sameDay(${shortEntry.year}, ${shortEntry.month}, ${shortEntry.day}))
shortExit = firstBarOfDay(sameDay(${shortExit.year}, ${shortExit.month}, ${shortExit.day}))

drawSignal(labelText, lineColor, isUp) =>
    if showLines
        line.new(bar_index, low, bar_index, high, extend=extend.both, color=lineColor, width=4)
    if showLabels
        label.new(bar_index, isUp ? low : high, labelText, style=isUp ? label.style_label_up : label.style_label_down, textcolor=color.white, color=lineColor, size=size.large)

if longEntry
    drawSignal("BUY\\n${safeText(longResult?.actual_entry_date)}\\n${formatNullablePct(longResult?.actual_return_pct)}", color.rgb(0, 180, 80), true)
if longExit
    drawSignal("SELL\\n${safeText(longResult?.actual_exit_date)}", color.rgb(0, 120, 60), false)
if shortEntry
    drawSignal("SHORT\\n${safeText(shortResult?.actual_entry_date)}\\n${formatNullablePct(shortResult?.actual_return_pct)}", color.rgb(220, 0, 0), false)
if shortExit
    drawSignal("COVER\\n${safeText(shortResult?.actual_exit_date)}", color.rgb(120, 0, 0), true)

plotshape(longEntry, title="BUY test", style=shape.labelup, location=location.belowbar, color=color.rgb(0, 180, 80), text="BUY", textcolor=color.white, size=size.large)
plotshape(longExit, title="SELL test", style=shape.labeldown, location=location.abovebar, color=color.rgb(0, 120, 60), text="SELL", textcolor=color.white, size=size.large)
plotshape(shortEntry, title="SHORT test", style=shape.labeldown, location=location.abovebar, color=color.rgb(220, 0, 0), text="SHORT", textcolor=color.white, size=size.large)
plotshape(shortExit, title="COVER test", style=shape.labelup, location=location.belowbar, color=color.rgb(120, 0, 0), text="COVER", textcolor=color.white, size=size.large)

var table t = table.new(position.top_right, 2, 6, border_width=1)
if showTable and barstate.islast
    table.cell(t, 0, 0, "Test", bgcolor=color.gray, text_color=color.white)
    table.cell(t, 1, 0, "${conclusion.title}", bgcolor=${conclusion.verdict === "partial" ? "color.orange" : (conclusion.is_conclusive || conclusion.isConclusive ? "color.green" : "color.red")}, text_color=color.white)
    table.cell(t, 0, 1, "LONG", bgcolor=color.rgb(0, 120, 60), text_color=color.white)
    table.cell(t, 1, 1, "${safeText(longResult?.actual_entry_date)} -> ${safeText(longResult?.actual_exit_date)} | ${formatNullablePct(longResult?.actual_return_pct)}", text_color=color.white)
    table.cell(t, 0, 2, "SHORT", bgcolor=color.rgb(220, 0, 0), text_color=color.white)
    table.cell(t, 1, 2, "${safeText(shortResult?.actual_entry_date)} -> ${safeText(shortResult?.actual_exit_date)} | ${formatNullablePct(shortResult?.actual_return_pct)}", text_color=color.white)
    table.cell(t, 0, 3, "Simule", bgcolor=color.gray, text_color=color.white)
    table.cell(t, 1, 3, "${data.simulated_date}", text_color=color.white)
    table.cell(t, 0, 4, "Train", bgcolor=color.gray, text_color=color.white)
    table.cell(t, 1, 4, "${data.training_start_year}-${data.training_end_year}", text_color=color.white)
    table.cell(t, 0, 5, "Total", bgcolor=color.gray, text_color=color.white)
    table.cell(t, 1, 5, "${formatNullablePct(conclusion.total_return_pct)}", text_color=color.white)
`;
}

function dateParts(value) {
  if (!value) {
    return { year: 1970, month: 1, day: 1 };
  }
  const [year, month, day] = String(value).split("-").map((part) => Number(part));
  return { year, month, day };
}

function safeText(value) {
  return value === null || value === undefined || value === "" ? "-" : String(value).replaceAll('"', "'");
}

function initializeEndDate() {
  if (!els.endDateInput.value) {
    els.endDateInput.value = addMonths(els.asOfInput.value, 2);
  }
}

function addMonths(value, months) {
  const date = parseInputDate(value);
  date.setMonth(date.getMonth() + months);
  return formatInputDate(date);
}

function parseInputDate(value) {
  const [year, month, day] = String(value).split("-").map((part) => Number(part));
  return new Date(year, month - 1, day);
}

function formatInputDate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getWindowDurationDays() {
  const start = parseInputDate(els.asOfInput.value);
  const end = parseInputDate(els.endDateInput.value);
  return Math.max(1, Math.round((end - start) / 86400000));
}

function getWalkForwardEndDate() {
  const start = parseInputDate(els.walkForwardDateInput.value);
  start.setDate(start.getDate() + getWindowDurationDays());
  return formatInputDate(start);
}

function buildCoverageText(paths) {
  const lengths = paths.year_lengths || {};
  const values = Object.values(lengths).map((value) => Number(value)).filter((value) => Number.isFinite(value));
  if (!values.length) {
    return "";
  }
  const max = Math.max(...values);
  const shorter = Object.entries(lengths)
    .filter(([, length]) => Number(length) < max)
    .map(([year, length]) => `${year}: ${length}j`);
  if (!shorter.length) {
    return "";
  }
  return ` Courbes plus courtes: ${shorter.slice(0, 4).join(", ")}${shorter.length > 4 ? "..." : ""}.`;
}

function getExcludedYears() {
  return parseExcludedYears(els.excludedYearsInput.value);
}

function getPredictionModels() {
  const models = [...els.predictionModels.querySelectorAll("input[type='checkbox']:checked")]
    .map((input) => input.value);
  return models.length ? models : ["seasonal"];
}

function parseExcludedYears(value) {
  const years = String(value || "")
    .split(/[^0-9]+/)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => Number(part))
    .filter((year) => Number.isInteger(year) && year >= 1900 && year <= 2100);
  return [...new Set(years)].sort((a, b) => a - b);
}

function setExcludedYears(years) {
  const cleanYears = [...new Set(years)]
    .map((year) => Number(year))
    .filter((year) => Number.isInteger(year) && year >= 1900 && year <= 2100)
    .sort((a, b) => a - b);
  els.excludedYearsInput.value = cleanYears.join(", ");
  updateExcludedYearsUI();
}

function toggleExcludedYear(year) {
  const years = getExcludedYears();
  if (years.includes(year)) {
    setExcludedYears(years.filter((item) => item !== year));
  } else {
    setExcludedYears([...years, year]);
  }
}

function updateExcludedYearsUI() {
  const years = getExcludedYears();
  els.excludedYearsPreview.textContent = years.length
    ? `Annees retirees du calcul: ${years.join(", ")}.`
    : "Aucune annee exclue.";
  els.eventPresets.querySelectorAll(".event-chip").forEach((button) => {
    const year = Number(button.dataset.year);
    button.classList.toggle("active", years.includes(year));
  });
}

function clearTradingViewExport() {
  state.lastSignals = [];
  state.lastTradePlans = [];
  state.lastPineCode = "";
  els.tradingViewExport.hidden = true;
  els.pineCode.value = "";
  renderTradePlans([]);
}

function renderSignals(signals) {
  els.signalsGrid.innerHTML = "";
  signals.forEach((signal) => {
    const isLong = signal.side === "LONG";
    const card = document.createElement("article");
    card.className = `signal-card ${isLong ? "long" : "short"}`;
    const action = isLong ? "Acheter puis vendre" : "Shorter puis couvrir";
    const modelDetails = Array.isArray(signal.model_details)
      ? signal.model_details.map((item) => `${item.label}: ${item.vote}`).join(" | ")
      : "";
    card.innerHTML = `
      <span>${escapeHtml(signal.side)}</span>
      <strong>${escapeHtml(signal.entry_month_day)} -> ${escapeHtml(signal.exit_month_day)}</strong>
      <small>
        ${action}. Rendement historique moyen: ${formatPct(signal.expected_return_pct)}.
        Taux de reussite: ${formatPct(signal.historical_win_rate_pct)} sur ${signal.sample_years} annees.
        Drawdown saisonnier: ${formatPct(signal.seasonal_max_drawdown_pct)}.
        Modeles: ${escapeHtml(signal.model_decision || "non evalue")} (${escapeHtml(signal.model_votes || "-")}).
        ${modelDetails ? `<br>${escapeHtml(modelDetails)}` : ""}
      </small>
    `;
    els.signalsGrid.appendChild(card);
  });
}

function renderTradePlans(plans) {
  if (!plans.length) {
    els.tradePlans.innerHTML = `
      <article class="trade-plan-card muted">
        <span>LONG</span>
        <strong>En attente</strong>
        <small>Lance une analyse pour calculer le plan.</small>
      </article>
      <article class="trade-plan-card muted">
        <span>SHORT</span>
        <strong>En attente</strong>
        <small>Lance une analyse pour calculer le plan.</small>
      </article>
    `;
    return;
  }

  els.tradePlans.innerHTML = plans
    .map((plan) => {
      const isLong = plan.side === "LONG";
      const action = isLong ? "Achat puis vente" : "Short puis couverture";
      const closeLabel = isLong ? "Sortie optimale" : "Couverture optimale";
      const supportText = `${formatNullablePrice(plan.support_1)} / ${formatNullablePrice(plan.support_2)}`;
      const resistanceText = `${formatNullablePrice(plan.resistance_1)} / ${formatNullablePrice(plan.resistance_2)}`;
      return `
        <article class="trade-plan-card ${isLong ? "long" : "short"}">
          <div class="trade-plan-title">
            <span>${escapeHtml(plan.side)}</span>
            <strong>${escapeHtml(action)}</strong>
          </div>
          <div class="trade-plan-main">
            <div>
              <small>Date entree</small>
              <strong>${escapeHtml(plan.entry_date)}</strong>
            </div>
            <div>
              <small>Date sortie</small>
              <strong>${escapeHtml(plan.exit_date)}</strong>
            </div>
            <div>
              <small>Entree ideale</small>
              <strong>${formatNullablePrice(plan.ideal_entry)}</strong>
            </div>
            <div>
              <small>${closeLabel}</small>
              <strong>${formatNullablePrice(plan.optimal_exit)}</strong>
            </div>
          </div>
          <div class="trade-plan-levels">
            <div><small>Zone entree</small><b>${formatNullablePrice(plan.entry_zone_low)} -> ${formatNullablePrice(plan.entry_zone_high)}</b></div>
            <div><small>Stop / invalidation</small><b>${formatNullablePrice(plan.stop_price)}</b></div>
            <div><small>Supports</small><b>${supportText}</b></div>
            <div><small>Resistances</small><b>${resistanceText}</b></div>
          </div>
          <div class="trade-plan-result">
            <strong>Gain potentiel ${formatNullablePct(plan.potential_gain_pct)}</strong>
            <span>Risque estime ${formatNullablePct(plan.risk_pct)} · ATR 14 ${formatNullablePrice(plan.atr_14)}</span>
          </div>
          <p>${escapeHtml(plan.thesis)}</p>
          <small>Stat saisonniere: ${formatNullablePct(plan.expected_return_pct)} attendu, reussite ${formatNullablePct(plan.win_rate_pct)}.</small>
          <button class="secondary-button track-trade-button" data-side="${escapeHtml(plan.side)}">
            Suivre ce trade
          </button>
        </article>
      `;
    })
    .join("");
  els.tradePlans.querySelectorAll(".track-trade-button").forEach((button) => {
    button.addEventListener("click", () => {
      const plan = plans.find((item) => item.side === button.dataset.side);
      if (plan) {
        trackTrade(plan);
      }
    });
  });
}

async function trackTrade(plan) {
  setLoading(true);
  setStatus(`Ajout du trade ${state.selected.symbol} ${plan.side} au suivi...`);
  try {
    const response = await fetch("/api/trades", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: state.selected.symbol, plan }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Impossible de suivre ce trade.");
    }
    await loadTrackedTrades();
    setStatus(`${state.selected.symbol} ${plan.side}: trade ajoute au suivi.`);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

async function loadTrackedTrades() {
  try {
    const response = await fetch("/api/trades");
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Impossible de charger les trades.");
    }
    state.trackedTrades = data.trades || [];
    renderTrackedTrades(state.trackedTrades);
  } catch (error) {
    els.trackedTrades.className = "tracked-trades error";
    els.trackedTrades.textContent = error.message;
  }
}

function renderTrackedTrades(trades) {
  if (!trades.length) {
    els.trackedTrades.className = "tracked-trades muted";
    els.trackedTrades.innerHTML = "Aucun trade actif suivi.";
    return;
  }
  els.trackedTrades.className = "tracked-trades";
  els.trackedTrades.innerHTML = `
    <table class="result-table">
      <thead>
        <tr>
          <th>Ticker</th>
          <th>Side</th>
          <th>Entree</th>
          <th>Objectif</th>
          <th>Stop</th>
          <th>Sortie prevue</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        ${trades.map((trade) => `
          <tr>
            <td><strong>${escapeHtml(trade.ticker)}</strong></td>
            <td>${escapeHtml(trade.side)}</td>
            <td>${formatNullablePrice(trade.entry_price)}<br><small>${escapeHtml(trade.entry_date)}</small></td>
            <td>${formatNullablePrice(trade.target_price)}</td>
            <td>${formatNullablePrice(trade.stop_price)}</td>
            <td>${escapeHtml(trade.exit_date)}</td>
            <td><button class="secondary-button close-trade-button" data-id="${trade.id}">Fermer</button></td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
  els.trackedTrades.querySelectorAll(".close-trade-button").forEach((button) => {
    button.addEventListener("click", () => closeTrackedTrade(button.dataset.id));
  });
}

async function closeTrackedTrade(id) {
  setLoading(true);
  try {
    const response = await fetch(`/api/trades/${id}/close`, { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Impossible de fermer le trade.");
    }
    await loadTrackedTrades();
    setStatus(`Trade #${id} ferme.`);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

async function sendTradeReport() {
  setLoading(true);
  setStatus("Envoi du rapport de suivi a kanwise2020@gmail.com...");
  try {
    const response = await fetch("/api/trades/report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ to_email: "kanwise2020@gmail.com" }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Impossible d'envoyer le rapport.");
    }
    setStatus(`Rapport envoye a ${data.sent_to} avec ${data.count} trade(s).`);
  } catch (error) {
    setStatus(error.message, "error");
  } finally {
    setLoading(false);
  }
}

function clearMarketAgent(resetButton = true) {
  state.lastMarketAgent = null;
  els.agentResult.className = "agent-result muted";
  els.agentResult.innerHTML = "Lance d'abord une analyse saisonniere, puis demande a l'agent de valider les entrees.";
  if (resetButton) {
    els.runMarketAgent.disabled = true;
  }
}

function renderMarketAgent(data) {
  const conclusion = data.conclusion;
  const className = conclusion.verdict === "valid"
    ? "valid"
    : (conclusion.verdict === "caution" ? "caution" : "invalid");
  const reasons = conclusion.reasons.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const warnings = conclusion.warnings.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const signalRows = conclusion.signal_reviews
    .map((review) => `
      <tr>
        <td><strong>${escapeHtml(review.side)}</strong></td>
        <td>${escapeHtml(review.window)}</td>
        <td><span class="agent-status ${statusClass(review.status)}">${escapeHtml(review.status)}</span></td>
        <td>${escapeHtml(review.note)}<br><small>${escapeHtml(review.stats)}</small></td>
      </tr>
    `)
    .join("");
  const snapshotRows = data.snapshots
    .map((item) => `
      <tr>
        <td><strong>${escapeHtml(item.symbol)}</strong><br><small>${escapeHtml(item.name)}</small></td>
        <td>${escapeHtml(item.trend)}</td>
        <td>${formatNullablePct(item.return_20d)}</td>
        <td>${formatNullablePct(item.return_60d)}</td>
        <td>${item.above_20d ? "Oui" : "Non"} / ${item.above_50d ? "Oui" : "Non"} / ${item.above_200d ? "Oui" : "Non"}</td>
      </tr>
    `)
    .join("");

  els.agentResult.className = `agent-result ${className}`;
  els.agentResult.innerHTML = `
    <div class="agent-verdict">
      <strong>${escapeHtml(conclusion.title)}</strong>
      <span>Score marche: ${escapeHtml(conclusion.market_score)}</span>
    </div>
    <p>${escapeHtml(conclusion.summary)}</p>
    <div class="agent-columns">
      <div>
        <h3>Arguments favorables</h3>
        <ul>${reasons || "<li>Aucun argument fort detecte.</li>"}</ul>
      </div>
      <div>
        <h3>Points de prudence</h3>
        <ul>${warnings || "<li>Aucun avertissement majeur detecte.</li>"}</ul>
      </div>
    </div>
    <table class="result-table">
      <thead>
        <tr>
          <th>Signal</th>
          <th>Fenetre</th>
          <th>Agent</th>
          <th>Lecture</th>
        </tr>
      </thead>
      <tbody>${signalRows}</tbody>
    </table>
    <table class="result-table">
      <thead>
        <tr>
          <th>Marche</th>
          <th>Tendance</th>
          <th>20j</th>
          <th>60j</th>
          <th>Au-dessus 20/50/200</th>
        </tr>
      </thead>
      <tbody>${snapshotRows}</tbody>
    </table>
    <small>${escapeHtml(data.disclaimer)}</small>
  `;
}

function statusClass(status) {
  if (status === "valide") {
    return "valid";
  }
  if (status === "prudent") {
    return "caution";
  }
  return "invalid";
}

function clearYearMatch() {
  state.lastYearMatch = null;
  els.yearMatchSummary.className = "year-match-summary muted";
  els.yearMatchSummary.innerHTML = "Lance la comparaison pour trouver l'annee historique la plus proche.";
  Plotly.purge("yearMatchChart");
}

function renderYearMatch(data) {
  const best = data.best_match;
  const rows = data.matches.slice(0, 5)
    .map((match) => `
      <tr>
        <td><strong>${match.year}</strong></td>
        <td>${formatNullablePct(match.correlation_pct)}</td>
        <td>${formatNullablePct(match.rmse_pct)}</td>
        <td>${formatNullablePct(match.final_gap_pct)}</td>
        <td>${match.days_compared}</td>
      </tr>
    `)
    .join("");

  els.yearMatchSummary.className = "year-match-summary";
  els.yearMatchSummary.innerHTML = `
    <div class="match-verdict">
      <strong>Annee la plus proche: ${best.year}</strong>
      <span>Correlation ${formatNullablePct(best.correlation_pct)} | Ecart moyen ${formatNullablePct(best.rmse_pct)}</span>
    </div>
    <table class="result-table">
      <thead>
        <tr>
          <th>Annee</th>
          <th>Correlation</th>
          <th>Ecart moyen</th>
          <th>Ecart final</th>
          <th>Jours</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
  Plotly.react("yearMatchChart", data.figure.data, data.figure.layout, { responsive: true });
}

function renderTradingViewExport(stock, signals) {
  const code = buildPineScript(stock, signals);
  state.lastPineCode = code;
  els.pineCode.value = code;
  els.tradingViewExport.hidden = false;
  if (window.lucide) {
    window.lucide.createIcons();
  }
}

function buildPineScript(stock, signals) {
  const longSignal = signals.find((signal) => signal.side === "LONG");
  const shortSignal = signals.find((signal) => signal.side === "SHORT");
  const longEntry = parseMonthDay(longSignal.entry_month_day);
  const longExit = parseMonthDay(longSignal.exit_month_day);
  const shortEntry = parseMonthDay(shortSignal.entry_month_day);
  const shortExit = parseMonthDay(shortSignal.exit_month_day);
  const title = `${stock.symbol} Seasonal Overlay`;

  return `//@version=6
indicator("${title}", overlay=true, max_labels_count=500, max_lines_count=500)

// Genere par l'application Seasonal Overlay.
// Le script marque les memes fenetres saisonnieres chaque annee sur TradingView.
// Conseil: utilise-le surtout sur un graphique Daily ou 4H.

longEntryMonth = input.int(${longEntry.month}, "LONG mois entree", minval=1, maxval=12, group="LONG")
longEntryDay = input.int(${longEntry.day}, "LONG jour entree", minval=1, maxval=31, group="LONG")
longExitMonth = input.int(${longExit.month}, "LONG mois sortie", minval=1, maxval=12, group="LONG")
longExitDay = input.int(${longExit.day}, "LONG jour sortie", minval=1, maxval=31, group="LONG")

shortEntryMonth = input.int(${shortEntry.month}, "SHORT mois entree", minval=1, maxval=12, group="SHORT")
shortEntryDay = input.int(${shortEntry.day}, "SHORT jour entree", minval=1, maxval=31, group="SHORT")
shortExitMonth = input.int(${shortExit.month}, "SHORT mois couverture", minval=1, maxval=12, group="SHORT")
shortExitDay = input.int(${shortExit.day}, "SHORT jour couverture", minval=1, maxval=31, group="SHORT")

showZones = input.bool(true, "Afficher les zones", group="Affichage")
showLabels = input.bool(true, "Afficher les labels", group="Affichage")
showVerticalLines = input.bool(true, "Afficher les lignes verticales", group="Affichage")
showTable = input.bool(true, "Afficher le tableau", group="Affichage")

md = month(time) * 100 + dayofmonth(time)
longEntry = longEntryMonth * 100 + longEntryDay
longExit = longExitMonth * 100 + longExitDay
shortEntry = shortEntryMonth * 100 + shortEntryDay
shortExit = shortExitMonth * 100 + shortExitDay
barYear = year(time)

inRange(value, startValue, endValue) =>
    startValue <= endValue ? value >= startValue and value <= endValue : value >= startValue or value <= endValue

isLongWindow = inRange(md, longEntry, longExit)
isShortWindow = inRange(md, shortEntry, shortExit)

// On detecte l'entree au premier chandelier disponible dans la fenetre.
// Comme ca, le signal apparait meme si la date exacte tombe un week-end ou un jour ferme.
isLongEntry = isLongWindow and not isLongWindow[1]
isLongExit = not isLongWindow and isLongWindow[1]
isShortEntry = isShortWindow and not isShortWindow[1]
isShortExit = not isShortWindow and isShortWindow[1]
newYear = ta.change(barYear) != 0
var int lastLongEntryYear = na
var int lastLongExitYear = na
var int lastShortEntryYear = na
var int lastShortExitYear = na

bgcolor(showZones and isLongWindow ? color.new(color.green, 84) : na, title="Zone LONG")
bgcolor(showZones and isShortWindow ? color.new(color.red, 84) : na, title="Zone SHORT")

plotshape(isLongEntry, title="BUY ligne entree", style=shape.labelup, location=location.belowbar, color=color.rgb(0, 180, 80), text="BUY\\n${longSignal.entry_month_day}", textcolor=color.white, size=size.large)
plotshape(isLongExit, title="SELL ligne sortie", style=shape.labeldown, location=location.abovebar, color=color.rgb(0, 120, 60), text="SELL\\n${longSignal.exit_month_day}", textcolor=color.white, size=size.large)
plotshape(isShortEntry, title="SHORT ligne entree", style=shape.labeldown, location=location.abovebar, color=color.rgb(220, 0, 0), text="SHORT\\n${shortSignal.entry_month_day}", textcolor=color.white, size=size.large)
plotshape(isShortExit, title="COVER ligne sortie", style=shape.labelup, location=location.belowbar, color=color.rgb(120, 0, 0), text="COVER\\n${shortSignal.exit_month_day}", textcolor=color.white, size=size.large)

if showVerticalLines and isLongEntry and lastLongEntryYear != barYear
    line.new(bar_index, low, bar_index, high, extend=extend.both, color=color.rgb(0, 255, 120), width=4, style=line.style_solid)
    lastLongEntryYear := barYear
if showVerticalLines and isLongExit and lastLongExitYear != barYear
    line.new(bar_index, low, bar_index, high, extend=extend.both, color=color.rgb(0, 170, 80), width=4, style=line.style_dashed)
    lastLongExitYear := barYear
if showVerticalLines and isShortEntry and lastShortEntryYear != barYear
    line.new(bar_index, low, bar_index, high, extend=extend.both, color=color.rgb(255, 0, 0), width=4, style=line.style_solid)
    lastShortEntryYear := barYear
if showVerticalLines and isShortExit and lastShortExitYear != barYear
    line.new(bar_index, low, bar_index, high, extend=extend.both, color=color.rgb(150, 0, 0), width=4, style=line.style_dashed)
    lastShortExitYear := barYear

if showLabels and isLongEntry
    label.new(bar_index, low, "BUY entree\\n${longSignal.entry_month_day}", style=label.style_label_up, textcolor=color.white, color=color.rgb(0, 180, 80), size=size.large)
if showLabels and isLongExit
    label.new(bar_index, high, "SELL sortie\\n${longSignal.exit_month_day}", style=label.style_label_down, textcolor=color.white, color=color.rgb(0, 120, 60), size=size.large)
if showLabels and isShortEntry
    label.new(bar_index, high, "SHORT entree\\n${shortSignal.entry_month_day}", style=label.style_label_down, textcolor=color.white, color=color.rgb(220, 0, 0), size=size.large)
if showLabels and isShortExit
    label.new(bar_index, low, "COVER sortie\\n${shortSignal.exit_month_day}", style=label.style_label_up, textcolor=color.white, color=color.rgb(120, 0, 0), size=size.large)

makeSignalTime(signalMonth, signalDay) =>
    timestamp(syminfo.timezone, year(timenow), signalMonth, signalDay, 9, 30)

var line plannedBuyLine = na
var line plannedSellLine = na
var line plannedShortLine = na
var line plannedCoverLine = na
var label plannedBuyLabel = na
var label plannedSellLabel = na
var label plannedShortLabel = na
var label plannedCoverLabel = na
var label nextSignalLabel = na

if barstate.islast
    line.delete(plannedBuyLine)
    line.delete(plannedSellLine)
    line.delete(plannedShortLine)
    line.delete(plannedCoverLine)
    label.delete(plannedBuyLabel)
    label.delete(plannedSellLabel)
    label.delete(plannedShortLabel)
    label.delete(plannedCoverLabel)
    label.delete(nextSignalLabel)

    yTop = ta.highest(high, 300)
    yBottom = ta.lowest(low, 300)
    yMid = close
    buyTime = makeSignalTime(longEntryMonth, longEntryDay)
    sellTime = makeSignalTime(longExitMonth, longExitDay)
    shortTime = makeSignalTime(shortEntryMonth, shortEntryDay)
    coverTime = makeSignalTime(shortExitMonth, shortExitDay)

    plannedBuyLine := line.new(buyTime, yBottom, buyTime, yTop, xloc=xloc.bar_time, extend=extend.both, color=color.rgb(0, 255, 120), width=5, style=line.style_solid)
    plannedSellLine := line.new(sellTime, yBottom, sellTime, yTop, xloc=xloc.bar_time, extend=extend.both, color=color.rgb(0, 170, 80), width=5, style=line.style_dashed)
    plannedShortLine := line.new(shortTime, yBottom, shortTime, yTop, xloc=xloc.bar_time, extend=extend.both, color=color.rgb(255, 0, 0), width=5, style=line.style_solid)
    plannedCoverLine := line.new(coverTime, yBottom, coverTime, yTop, xloc=xloc.bar_time, extend=extend.both, color=color.rgb(150, 0, 0), width=5, style=line.style_dashed)

    plannedBuyLabel := label.new(buyTime, yTop, "BUY\\n${longSignal.entry_month_day}", xloc=xloc.bar_time, style=label.style_label_down, textcolor=color.white, color=color.rgb(0, 180, 80), size=size.large)
    plannedSellLabel := label.new(sellTime, yTop, "SELL\\n${longSignal.exit_month_day}", xloc=xloc.bar_time, style=label.style_label_down, textcolor=color.white, color=color.rgb(0, 120, 60), size=size.large)
    plannedShortLabel := label.new(shortTime, yBottom, "SHORT\\n${shortSignal.entry_month_day}", xloc=xloc.bar_time, style=label.style_label_up, textcolor=color.white, color=color.rgb(220, 0, 0), size=size.large)
    plannedCoverLabel := label.new(coverTime, yBottom, "COVER\\n${shortSignal.exit_month_day}", xloc=xloc.bar_time, style=label.style_label_up, textcolor=color.white, color=color.rgb(120, 0, 0), size=size.large)
    nextSignalLabel := label.new(bar_index, yMid, "Lignes saisonnieres chargees\\nBUY ${longSignal.entry_month_day} | SELL ${longSignal.exit_month_day}\\nSHORT ${shortSignal.entry_month_day} | COVER ${shortSignal.exit_month_day}\\nSi une ligne est a droite, fais defiler le graphique vers le futur.", style=label.style_label_left, textcolor=color.white, color=color.rgb(30, 41, 59), size=size.normal)

var table signalTable = table.new(position.top_right, 2, 5, border_width=1)
if showTable and barstate.islast
    table.cell(signalTable, 0, 0, "Signal", bgcolor=color.gray, text_color=color.white)
    table.cell(signalTable, 1, 0, "Date", bgcolor=color.gray, text_color=color.white)
    table.cell(signalTable, 0, 1, "BUY entree", bgcolor=color.rgb(0, 180, 80), text_color=color.white)
    table.cell(signalTable, 1, 1, "${longSignal.entry_month_day}", text_color=color.white)
    table.cell(signalTable, 0, 2, "SELL sortie", bgcolor=color.rgb(0, 120, 60), text_color=color.white)
    table.cell(signalTable, 1, 2, "${longSignal.exit_month_day}", text_color=color.white)
    table.cell(signalTable, 0, 3, "SHORT entree", bgcolor=color.rgb(220, 0, 0), text_color=color.white)
    table.cell(signalTable, 1, 3, "${shortSignal.entry_month_day}", text_color=color.white)
    table.cell(signalTable, 0, 4, "COVER sortie", bgcolor=color.rgb(120, 0, 0), text_color=color.white)
    table.cell(signalTable, 1, 4, "${shortSignal.exit_month_day}", text_color=color.white)

alertcondition(isLongEntry, "LONG entree", "${stock.symbol} LONG entree saisonniere")
alertcondition(isLongExit, "LONG sortie", "${stock.symbol} LONG sortie saisonniere")
alertcondition(isShortEntry, "SHORT entree", "${stock.symbol} SHORT entree saisonniere")
alertcondition(isShortExit, "SHORT couverture", "${stock.symbol} SHORT couverture saisonniere")
`;
}

function parseMonthDay(value) {
  const [month, day] = String(value).split("-").map((part) => Number(part));
  return { month, day };
}

async function copyPineCode() {
  const text = state.lastPineCode || els.pineCode.value;
  if (!text) {
    return;
  }
  copyFromTextarea(els.pineCode, text, els.copyPine, "Pine Script copie. Dans TradingView: Pine Editor -> coller -> Add to chart.");
}

function copyFromTextarea(textarea, text, button, successMessage) {
  const originalHtml = button.innerHTML;
  textarea.hidden = false;
  textarea.value = text;
  textarea.removeAttribute("readonly");
  textarea.focus();
  textarea.select();
  textarea.setSelectionRange(0, textarea.value.length);
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch (error) {
    copied = false;
  }
  textarea.setAttribute("readonly", "");

  if (copied) {
    button.innerHTML = '<i data-lucide="check"></i> Copie';
    setStatus(successMessage);
  } else {
    button.innerHTML = '<i data-lucide="keyboard"></i> Commande+C';
    setStatus("Le texte est selectionne. Appuie sur Commande+C pour copier.", "error");
  }

  if (window.lucide) {
    window.lucide.createIcons();
  }
  setTimeout(() => {
    button.innerHTML = originalHtml;
    if (window.lucide) {
      window.lucide.createIcons();
    }
  }, copied ? 1800 : 3500);
}

function formatPct(value) {
  return `${Number(value).toFixed(2)}%`;
}

function formatNullablePct(value) {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  return `${Number(value).toFixed(2)}%`;
}

function formatNullablePrice(value) {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  return `${Number(value).toFixed(2)}$`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function debounce(fn, delay = 250) {
  let id;
  return (...args) => {
    clearTimeout(id);
    id = setTimeout(() => fn(...args), delay);
  };
}

els.searchInput.addEventListener("input", debounce(loadStocks));
els.sectorFilter.addEventListener("change", loadStocks);
els.industryFilter.addEventListener("change", loadStocks);
els.refreshListings.addEventListener("click", refreshListings);
els.runAnalysis.addEventListener("click", runAnalysis);
els.runWalkForward.addEventListener("click", runWalkForward);
els.runMarketAgent.addEventListener("click", runMarketAgent);
els.runYearMatch.addEventListener("click", runYearMatch);
els.sendTradeReport.addEventListener("click", sendTradeReport);
els.asOfInput.addEventListener("change", () => {
  if (!els.endDateInput.value || parseInputDate(els.endDateInput.value) <= parseInputDate(els.asOfInput.value)) {
    els.endDateInput.value = addMonths(els.asOfInput.value, 2);
  }
});
els.copyPine.addEventListener("click", copyPineCode);
els.copyWalkForward.addEventListener("click", copyWalkForward);
els.showConclusion.addEventListener("click", showWalkForwardConclusion);
els.excludedYearsInput.addEventListener("input", updateExcludedYearsUI);
els.clearExcludedYears.addEventListener("click", () => setExcludedYears([]));
els.eventPresets.querySelectorAll(".event-chip").forEach((button) => {
  button.addEventListener("click", () => toggleExcludedYear(Number(button.dataset.year)));
});
els.stockList.querySelectorAll(".stock-row").forEach((row) => {
  row.addEventListener("click", () => {
    updateSelected({
      symbol: row.dataset.symbol,
      name: row.querySelector("span").textContent,
      sector: "",
      industry: row.querySelector("small").textContent,
      exchange: "",
    });
  });
});

if (window.lucide) {
  window.lucide.createIcons();
}

initializeEndDate();
updateExcludedYearsUI();
loadTrackedTrades();
runAnalysis();
