const I18N = {
  en: {
    safe_badge: "Read-Only Logs · 0% Ban Risk",
    subtitle: "Permanent multi-year token ledger, cache savings & live telemetry across Claude Code, Codex & Antigravity",
    export_btn: "Export Report",
    rescan_btn: "Rescan Logs",
    window_label: "Window:",
    all_time: "All",
    agent_label: "Assistant:",
    opt_all: "All Assistants",
    budget_label: "Daily Budget ($):",
    archive_badge: "Permanent WAL Ledger",
    kpi_cost_label: "Equivalent API Cost",
    kpi_tokens_label: "Total Tokens Audited",
    kpi_cache_label: "Prompt Cache Saved",
    kpi_calls_label: "Sessions & Calls",
    chart_title: "Token & Equivalent Spend Trend",
    chart_desc: "Incrementally archived from earliest available logs — old rows are retained forever even if clients prune logs.",
    gran_day: "By Day",
    gran_month: "By Month",
    by_agent_title: "By AI Assistant",
    by_model_title: "By Model Efficiency",
    activity_title: "Activity & Session Ledger",
    activity_desc: "Inspect live recent calls, newest sessions, or highest-burn conversations in local time.",
    act_recent_calls: "Recent Calls",
    act_recent_sessions: "Recent Sessions",
    act_top_sessions: "Top Expensive",
    col_time: "Local Time",
    col_assistant: "Assistant",
    col_project: "Project",
    col_model: "Model",
    col_new_in: "New In",
    col_cache_tok: "Cache Read",
    col_out: "Output",
    col_calls: "Calls",
    col_tokens: "Total Tokens",
    col_cache: "Cache Hit",
    col_cost: "Equiv Cost",
    col_last: "Last Active (Local)",
    export_title: "Privacy-Safe Audit Report",
    export_desc: "Contains aggregate token/cost telemetry only — zero prompt text, code, or API keys.",
    copy_btn: "Copy",
    close_btn: "Close",
    no_data: "No usage logs found in the selected window.",
  },
  zh: {
    safe_badge: "只读本地日志 · 零封号风险",
    subtitle: "永久保存跨年 Token 台账（支持 .jsonl.zst/.gz 历史恢复），实时审计 Claude Code、Codex 与 Antigravity",
    export_btn: "导出审计报告",
    rescan_btn: "增量扫描日志",
    window_label: "统计周期：",
    all_time: "全部历史",
    agent_label: "筛选助手：",
    opt_all: "全部助手",
    budget_label: "每日预算 ($)：",
    archive_badge: "永久只增不删台账",
    kpi_cost_label: "折合 API 等效费用",
    kpi_tokens_label: "累计审计 Token 量",
    kpi_cache_label: "提示词缓存已省下",
    kpi_calls_label: "会话与调用次数",
    chart_title: "Token 与等效花费走势",
    chart_desc: "已从本机可追溯最早记录起增量入库；日后客户端清理旧日志，历史账单依然永久保留。",
    gran_day: "按天",
    gran_month: "按月（跨年）",
    by_agent_title: "各 AI 助手占比对比",
    by_model_title: "各模型消耗与单价",
    activity_title: "实时调用与会话明细",
    activity_desc: "按本机当地时间实时查看最新每一次调用、最近活跃会话或最烧钱会话排行。",
    act_recent_calls: "最近调用",
    act_recent_sessions: "最近活跃会话",
    act_top_sessions: "最烧钱会话",
    col_time: "本地时间",
    col_assistant: "AI 助手",
    col_project: "所属项目",
    col_model: "模型",
    col_new_in: "新输入",
    col_cache_tok: "缓存读",
    col_out: "输出",
    col_calls: "调用数",
    col_tokens: "总 Token",
    col_cache: "缓存命中",
    col_cost: "等效费用",
    col_last: "最近活跃 (本地时间)",
    export_title: "隐私脱敏审计报告",
    export_desc: "仅包含数值统计与项目文件夹名，绝不包含任何提示词正文、代码或 API 密钥。",
    copy_btn: "复制全文",
    close_btn: "关闭",
    no_data: "当前时间窗口内暂未发现本地用量日志。",
  },
};

const AGENT_COLORS = {
  "claude-code": "#fbbf24",
  codex: "#38bdf8",
  antigravity: "#34d399",
  "byok-proxy": "#a78bfa",
};

function detectLang() {
  const q = new URLSearchParams(window.location.search).get("lang");
  if (q === "en" || q === "zh") return q;
  const saved = localStorage.getItem("ai_audit_lang");
  if (saved === "en" || saved === "zh") return saved;
  return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en";
}

const state = {
  lang: detectLang(),
  days: "30",
  agent: "all",
  budget: "",
  granularity: "day",
  activityTab: "recent_events",
  report: null,
};

function t(key) {
  return (I18N[state.lang] && I18N[state.lang][key]) || I18N.en[key] || key;
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function fmtTokens(n) {
  if (n >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

function fmtLocalTime(isoUtc) {
  if (!isoUtc) return "-";
  const d = new Date(isoUtc);
  if (Number.isNaN(d.getTime())) return isoUtc;
  const pad = (x) => String(x).padStart(2, "0");
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  );
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 3400);
}

function applyLanguage() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.getElementById("btn-lang").textContent = state.lang === "en" ? "中文" : "EN";
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
}

function renderArchiveStrip(rep) {
  const arc = rep.archive || {};
  const zh = state.lang === "zh";
  const summaryEl = document.getElementById("archive-summary-text");
  const pathEl = document.getElementById("archive-db-path");
  const earliest = (arc.earliest_timestamp || "-").slice(0, 10);
  const latest = (arc.latest_timestamp || "-").slice(0, 10);
  const days = arc.archived_days || 0;
  const totalEv = (arc.total_events || 0).toLocaleString();

  if (arc.total_events) {
    summaryEl.textContent = zh
      ? `已保留全历史 ${earliest} → ${latest}（共 ${days} 天 · ${totalEv} 条调用记录 · 只增不删）`
      : `Full retained span: ${earliest} → ${latest} (${days} days · ${totalEv} calls · append-only)`;
  } else {
    summaryEl.textContent = zh ? "等待首次扫描归档" : "Waiting for initial archive scan";
  }
  pathEl.textContent = arc.db_path || "";
}

function renderKPIs(rep) {
  const s = rep.summary;
  const zh = state.lang === "zh";
  document.getElementById("version-pill").textContent = `v${rep.version || "0.2.0"}`;
  const pill = document.getElementById("mode-pill");
  if (rep.demo_mode) {
    pill.textContent = zh ? "演示沙盒" : "DEMO SANDBOX";
    pill.className = "pill pill-demo";
  } else {
    pill.textContent = zh ? "本机只读审计" : "LOCAL AUDIT";
    pill.className = "pill pill-local";
  }

  document.getElementById("kpi-cost").textContent = `$${s.total_cost_usd.toFixed(2)}`;
  document.getElementById("kpi-cost-hint").textContent = zh
    ? `今日消耗 $${s.today_cost_usd.toFixed(2)} · 峰值 $${s.peak_day_cost_usd.toFixed(2)}/天`
    : `Today $${s.today_cost_usd.toFixed(2)} · Peak $${s.peak_day_cost_usd.toFixed(2)}/day`;

  document.getElementById("kpi-tokens").textContent = fmtTokens(s.total_tokens);
  document.getElementById("kpi-tokens-hint").textContent = zh
    ? `新输入 ${fmtTokens(s.uncached_input_tokens)} · 输出 ${fmtTokens(s.output_tokens)}`
    : `New input ${fmtTokens(s.uncached_input_tokens)} · Output ${fmtTokens(s.output_tokens)}`;

  document.getElementById("kpi-cache").textContent = `$${s.cache_savings_usd.toFixed(2)}`;
  document.getElementById("kpi-cache-hint").textContent = zh
    ? `缓存命中率 ${s.cache_hit_rate_pct}%（${fmtTokens(s.cache_read_tokens)} 复用）`
    : `${s.cache_hit_rate_pct}% cache hit (${fmtTokens(s.cache_read_tokens)} cached)`;

  document.getElementById("kpi-calls").textContent = `${s.total_sessions} / ${s.total_events}`;
  document.getElementById("kpi-calls-hint").textContent = zh
    ? `覆盖 ${rep.by_project.length} 个项目目录`
    : `Across ${rep.by_project.length} project workspaces`;

  const banner = document.getElementById("budget-banner");
  if (s.budget_status === "exceeded") {
    banner.className = "alert-banner exceeded";
    banner.textContent = zh
      ? `预算超限提醒：今日等效消费 $${s.today_cost_usd.toFixed(2)} 已超过设定每日预算 $${Number(s.daily_budget_usd).toFixed(2)}`
      : `Daily budget exceeded: today's $${s.today_cost_usd.toFixed(2)} reached limit $${Number(s.daily_budget_usd).toFixed(2)}`;
  } else if (s.budget_status === "warning") {
    banner.className = "alert-banner";
    banner.textContent = zh
      ? `预算预警：今日等效消费 $${s.today_cost_usd.toFixed(2)} 已达每日预算（$${Number(s.daily_budget_usd).toFixed(2)}）的 80% 以上`
      : `Budget warning: today's $${s.today_cost_usd.toFixed(2)} is over 80% of daily limit $${Number(s.daily_budget_usd).toFixed(2)}`;
  } else {
    banner.className = "alert-banner hidden";
  }
}

function renderTrendChart(rep) {
  const wrap = document.getElementById("daily-chart");
  const readout = document.getElementById("chart-hover-readout");
  const isMonth = state.granularity === "month";
  const series = isMonth ? rep.by_month || [] : rep.by_day || [];
  if (!series.length) {
    wrap.innerHTML = `<div class="muted">${escapeHtml(t("no_data"))}</div>`;
    readout.textContent = "";
    return;
  }

  const w = 960;
  const h = 190;
  const padL = 48;
  const padR = 16;
  const padT = 16;
  const padB = 28;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const maxCost = Math.max(...series.map((d) => d.cost_usd), 0.01);
  const slotW = plotW / series.length;
  const barW = Math.max(8, Math.min(48, slotW * 0.56));

  const gridLines = [0, 0.5, 1]
    .map((ratio) => {
      const y = (padT + plotH * (1 - ratio)).toFixed(1);
      const val = (maxCost * ratio).toFixed(2);
      return `<line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#1e293b" stroke-dasharray="3 3" />
        <text x="${padL - 6}" y="${Number(y) + 4}" fill="#64748b" font-size="10" font-family="monospace" text-anchor="end">$${val}</text>`;
    })
    .join("");

  const pts = [];
  const bars = series
    .map((d, idx) => {
      const key = isMonth ? d.month : d.date;
      const shortLbl = isMonth ? key : key.slice(5);
      const cx = padL + slotW * (idx + 0.5);
      const barH = Math.max(3, (d.cost_usd / maxCost) * plotH);
      const x = cx - barW / 2;
      const y = padT + plotH - barH;
      pts.push(`${cx.toFixed(1)},${y.toFixed(1)}`);
      const showLbl = series.length <= 14 || idx % Math.ceil(series.length / 10) === 0;
      const dateLbl = showLbl
        ? `<text x="${cx.toFixed(1)}" y="${h - 8}" fill="#94a3b8" font-size="10" font-family="monospace" text-anchor="middle">${escapeHtml(shortLbl)}</text>`
        : "";
      return `<g class="chart-bar-g" data-day="${escapeHtml(key)}" data-cost="${d.cost_usd.toFixed(4)}" data-tok="${d.tokens}" data-ev="${d.events}">
        <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="4" fill="rgba(56, 189, 248, 0.35)" stroke="#38bdf8" stroke-width="1" />
        ${dateLbl}
      </g>`;
    })
    .join("");

  const poly = `<polyline fill="none" stroke="#34d399" stroke-width="2" points="${pts.join(" ")}" />`;
  wrap.innerHTML = `<svg viewBox="0 0 ${w} ${h}" class="chart-svg">${gridLines}${bars}${poly}</svg>`;

  const last = series[series.length - 1];
  const lastKey = isMonth ? last.month : last.date;
  readout.textContent = `${lastKey}: $${last.cost_usd.toFixed(3)} · ${fmtTokens(last.tokens)}`;
  wrap.querySelectorAll(".chart-bar-g").forEach((g) => {
    g.addEventListener("mouseenter", () => {
      readout.textContent = `${g.dataset.day}: $${Number(g.dataset.cost).toFixed(3)} · ${fmtTokens(Number(g.dataset.tok))} (${g.dataset.ev} calls)`;
    });
  });
}

function renderBreakdowns(rep) {
  const zh = state.lang === "zh";
  const agentWrap = document.getElementById("agent-bars");
  if (!rep.by_agent.length) {
    agentWrap.innerHTML = `<div class="muted">${escapeHtml(t("no_data"))}</div>`;
  } else {
    agentWrap.innerHTML = rep.by_agent
      .map((ag) => {
        const color = AGENT_COLORS[ag.agent] || "#38bdf8";
        return `<div class="bar-row">
          <div class="bar-top">
            <span class="bar-name" translate="no">
              <span class="agent-tag ag-${escapeHtml(ag.agent)}">${escapeHtml(ag.label)}</span>
              <span class="muted">${ag.share_pct}%</span>
            </span>
            <span class="bar-cost">$${ag.cost_usd.toFixed(4)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.max(3, ag.share_pct)}%;background:${color};"></div></div>
          <div class="bar-meta">
            <span>${ag.sessions} ${zh ? "会话" : "sessions"} · ${ag.events} ${zh ? "次调用" : "calls"}</span>
            <span>${fmtTokens(ag.total_tokens)} tokens · ${zh ? "省" : "saved"} $${ag.cache_savings_usd.toFixed(2)} (${ag.cache_hit_rate_pct}%)</span>
          </div>
        </div>`;
      })
      .join("");
  }

  const modelWrap = document.getElementById("model-list");
  if (!rep.by_model.length) {
    modelWrap.innerHTML = `<div class="muted">${escapeHtml(t("no_data"))}</div>`;
  } else {
    modelWrap.innerHTML = rep.by_model
      .slice(0, 6)
      .map((md) => {
        const pr = md.pricing;
        const tierNote =
          pr && pr.long_context_threshold
            ? ` (>${Math.round(pr.long_context_threshold / 1000)}K${zh ? "阶梯" : " tier"})`
            : "";
        const rateLine = pr
          ? `<div class="bar-meta" style="margin-top:3px;opacity:0.85;" translate="no"><span>${zh ? "单价" : "Rate"}: In $${pr.input_per_m} · Cache $${pr.cache_read_per_m} · Out $${pr.output_per_m} / 1M${escapeHtml(tierNote)}</span></div>`
          : "";
        return `<div class="bar-row">
          <div class="bar-top">
            <span class="bar-name mono" translate="no">${escapeHtml(md.model)} <span class="muted">(${md.share_pct}%)</span></span>
            <span class="bar-cost">$${md.cost_usd.toFixed(4)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.max(3, md.share_pct)}%;background:#34d399;"></div></div>
          <div class="bar-meta">
            <span>${md.events} ${zh ? "次" : "calls"} · ${zh ? "均" : "avg"} ${fmtTokens(md.avg_tokens_per_call)}/call</span>
            <span>${zh ? "总" : "total"} ${fmtTokens(md.total_tokens)} · ${zh ? "缓存" : "cache"} ${md.cache_hit_rate_pct}%</span>
          </div>
          ${rateLine}
        </div>`;
      })
      .join("");
  }
}

function renderActivity(rep) {
  const thead = document.getElementById("activity-thead");
  const tbody = document.getElementById("activity-tbody");

  if (state.activityTab === "recent_events") {
    thead.innerHTML = `<tr>
      <th>${escapeHtml(t("col_time"))}</th>
      <th>${escapeHtml(t("col_assistant"))}</th>
      <th>${escapeHtml(t("col_project"))}</th>
      <th>${escapeHtml(t("col_model"))}</th>
      <th>${escapeHtml(t("col_new_in"))}</th>
      <th>${escapeHtml(t("col_cache_tok"))}</th>
      <th>${escapeHtml(t("col_out"))}</th>
      <th>${escapeHtml(t("col_cost"))}</th>
    </tr>`;
    const rows = rep.recent_events || [];
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted">${escapeHtml(t("no_data"))}</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map(
        (ev) => `<tr>
          <td class="mono muted">${escapeHtml(fmtLocalTime(ev.timestamp))}</td>
          <td><span class="agent-tag ag-${escapeHtml(ev.agent)}" translate="no">${escapeHtml(ev.agent_label)}</span></td>
          <td class="mono" translate="no">${escapeHtml(ev.project)}</td>
          <td class="mono" translate="no">${escapeHtml(ev.model)}</td>
          <td class="mono">${ev.uncached_input_tokens.toLocaleString()}</td>
          <td class="mono">${ev.cache_read_tokens.toLocaleString()}</td>
          <td class="mono">${ev.output_tokens.toLocaleString()}</td>
          <td class="mono" style="color:var(--cyan);font-weight:700;">$${ev.cost_usd.toFixed(4)}</td>
        </tr>`
      )
      .join("");
    return;
  }

  thead.innerHTML = `<tr>
    <th>${escapeHtml(t("col_assistant"))}</th>
    <th>${escapeHtml(t("col_project"))}</th>
    <th>${escapeHtml(t("col_model"))}</th>
    <th>${escapeHtml(t("col_calls"))}</th>
    <th>${escapeHtml(t("col_tokens"))}</th>
    <th>${escapeHtml(t("col_cache"))}</th>
    <th>${escapeHtml(t("col_cost"))}</th>
    <th>${escapeHtml(t("col_last"))}</th>
  </tr>`;

  const rows = state.activityTab === "recent_sessions" ? (rep.recent_sessions || []) : (rep.top_sessions || []);
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="muted">${escapeHtml(t("no_data"))}</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map(
      (ss) => `<tr>
        <td><span class="agent-tag ag-${escapeHtml(ss.agent)}" translate="no">${escapeHtml(ss.agent_label)}</span></td>
        <td class="mono" translate="no">${escapeHtml(ss.project)}</td>
        <td class="mono" translate="no">${escapeHtml(ss.primary_model)}</td>
        <td class="mono">${ss.events}</td>
        <td class="mono">${ss.total_tokens.toLocaleString()}</td>
        <td class="mono">${ss.cache_hit_rate_pct}%</td>
        <td class="mono" style="color:var(--cyan);font-weight:700;">$${ss.cost_usd.toFixed(4)}</td>
        <td class="mono muted">${escapeHtml(fmtLocalTime(ss.last_seen))}</td>
      </tr>`
    )
    .join("");
}

function renderAll() {
  applyLanguage();
  if (!state.report) return;
  renderArchiveStrip(state.report);
  renderKPIs(state.report);
  renderTrendChart(state.report);
  renderBreakdowns(state.report);
  renderActivity(state.report);
}

async function fetchAudit(rescan = false) {
  if (rescan) {
    await fetch("/api/rescan", { method: "POST" });
  }
  const params = new URLSearchParams({ days: state.days, agent: state.agent });
  if (state.budget) params.set("budget", state.budget);
  const resp = await fetch(`/api/audit?${params.toString()}`);
  state.report = await resp.json();
  renderAll();
}

async function openExport(fmt) {
  const params = new URLSearchParams({ format: fmt, days: state.days, agent: state.agent });
  if (state.budget) params.set("budget", state.budget);
  const resp = await fetch(`/api/export?${params.toString()}`);
  const data = await resp.json();
  document.getElementById("export-drawer").classList.remove("hidden");
  document.getElementById("export-pre").textContent = data.content || "";
}

document.getElementById("btn-lang").addEventListener("click", () => {
  state.lang = state.lang === "en" ? "zh" : "en";
  localStorage.setItem("ai_audit_lang", state.lang);
  renderAll();
});

document.getElementById("days-group").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-days]");
  if (!btn) return;
  state.days = btn.dataset.days;
  document.querySelectorAll("#days-group .seg").forEach((s) => s.classList.toggle("active", s === btn));
  if ((state.days === "365" || state.days === "1095") && state.report && (state.report.by_month || []).length > 1) {
    state.granularity = "month";
    document.querySelectorAll("#granularity-group .seg").forEach((s) => s.classList.toggle("active", s.dataset.granularity === "month"));
  }
  fetchAudit(false).catch((err) => showToast(err.message));
});

document.getElementById("granularity-group").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-granularity]");
  if (!btn) return;
  state.granularity = btn.dataset.granularity;
  document.querySelectorAll("#granularity-group .seg").forEach((s) => s.classList.toggle("active", s === btn));
  if (state.report) renderTrendChart(state.report);
});

document.getElementById("activity-tab-group").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-activity]");
  if (!btn) return;
  state.activityTab = btn.dataset.activity;
  document.querySelectorAll("#activity-tab-group .seg").forEach((s) => s.classList.toggle("active", s === btn));
  if (state.report) renderActivity(state.report);
});

document.getElementById("agent-filter").addEventListener("change", (e) => {
  state.agent = e.target.value;
  fetchAudit(false).catch((err) => showToast(err.message));
});

document.getElementById("budget-input").addEventListener("input", (e) => {
  state.budget = e.target.value.trim();
  fetchAudit(false).catch((err) => showToast(err.message));
});

document.getElementById("btn-rescan").addEventListener("click", () =>
  fetchAudit(true).then(() => showToast(state.lang === "zh" ? "已完成增量扫描归档" : "Logs rescanned & archived"))
);

document.getElementById("btn-export").addEventListener("click", () => openExport("markdown"));
document.getElementById("btn-exp-md").addEventListener("click", () => openExport("markdown"));
document.getElementById("btn-exp-json").addEventListener("click", () => openExport("json"));
document.getElementById("btn-exp-close").addEventListener("click", () =>
  document.getElementById("export-drawer").classList.add("hidden")
);
document.getElementById("btn-exp-copy").addEventListener("click", async () => {
  const txt = document.getElementById("export-pre").textContent || "";
  if (navigator.clipboard && txt) {
    await navigator.clipboard.writeText(txt);
    showToast(state.lang === "zh" ? "已复制到剪贴板" : "Copied report");
  }
});

fetchAudit(false).catch((err) => showToast(err.message));
