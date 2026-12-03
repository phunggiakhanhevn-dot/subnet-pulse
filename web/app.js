const $ = (id) => document.getElementById(id);
const HIGH_COPY = 0.95;
const HIGH_CONC_GINI = 0.95;
const HIGH_CONC_TOP1 = 0.50;

let DATA = null;
let sortKey = "emission_share";
let sortDir = -1;

const fmtPct = (x, d = 2) => (x == null || Number.isNaN(x) ? "—" : (x * 100).toFixed(d) + "%");
const fmtNum = (x, d = 2) => (x == null || Number.isNaN(x) ? "—" : Number(x).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }));
const fmtInt = (x) => (x == null ? "—" : Number(x).toLocaleString());
const shortKey = (s) => (s && s.length > 14 ? s.slice(0, 6) + "…" + s.slice(-4) : s || "—");

function deltaSpan(d, asPct) {
  if (d == null || d === 0) return "";
  const cls = d > 0 ? "up" : "down";
  const sign = d > 0 ? "+" : "";
  const t = asPct ? sign + (d * 100).toFixed(2) + "pp" : sign + (Number.isInteger(d) ? d : d.toFixed(3));
  return `<span class="delta ${cls}">${t}</span>`;
}

function highCopy(s) {
  return (s.copy_suspicion != null && s.copy_suspicion >= HIGH_COPY) || (s.copy_pairs_ge_99 || 0) >= 1;
}
function highConc(s) {
  return (s.stake_gini != null && s.stake_gini >= HIGH_CONC_GINI) || (s.stake_top1 != null && s.stake_top1 >= HIGH_CONC_TOP1);
}
function diverseWeights(s) {
  return s.copy_max_cosine != null && s.copy_max_cosine < 0.95;
}

function formatWhen(iso, block) {
  if (!iso && block == null) return "—";
  const parts = [];
  if (iso) {
    try {
      const dt = new Date(iso);
      parts.push(dt.toLocaleString("en-VN", { timeZone: "Asia/Saigon", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) + " (Asia/Saigon)");
    } catch {
      parts.push(iso);
    }
  }
  if (block != null) parts.push("block " + Number(block).toLocaleString());
  return parts.join(" · ");
}

function renderStatus() {
  const ok = DATA && DATA.block;
  const el = $("status");
  const age = DATA.compare_age_blocks ? `compared with ${DATA.compare_age_blocks.toLocaleString()} blocks earlier` : "no historical compare";
  el.innerHTML = `<span class="status"><span class="pulse${ok ? "" : " warn"}"></span><span>As of ${formatWhen(DATA.collected_at_ict || DATA.collected_at_utc, DATA.block)}</span></span>
    <span class="status">${age}</span>
    <span class="status">RPC finney (read-only)</span>`;
}

function topMover() {
  const emits = (DATA.digest || []).filter((d) => d.kind === "emission_share");
  if (!emits.length) return null;
  return emits.slice().sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))[0];
}
function maxBy(field) {
  return (DATA.subnets || []).filter((s) => !s.is_root && s[field] != null).sort((a, b) => b[field] - a[field])[0];
}
function minBy(field) {
  return (DATA.subnets || []).filter((s) => !s.is_root && s[field] != null).sort((a, b) => a[field] - b[field])[0];
}

function renderKpis() {
  const t = DATA.totals || {};
  const mover = topMover();
  const mostDiverse = minBy("copy_max_cosine");
  const giniS = maxBy("stake_gini");
  const cells = [
    ["Subnets", fmtInt(t.subnets), `${fmtInt(t.emission_enabled)} with emission enabled`],
    ["Block emission", fmtNum(DATA.block_emission_tao, 2) + " τ", "per block, from chain"],
    ["Validators", fmtInt(t.validators), "with a validator permit"],
    [
      "Biggest emission move",
      mover ? ((mover.delta > 0 ? "+" : "") + (mover.delta * 100).toFixed(2) + " pp") : "—",
      mover ? `SN${mover.netuid} ${mover.name}` : (DATA.compare_error ? "Historical read failed" : "No move above the threshold"),
    ],
    [
      "Nearly identical weights",
      t.subnets_max_cosine_ge_99 != null ? `${fmtInt(t.subnets_max_cosine_ge_99)} / ${fmtInt(t.copy_compared)}` : "—",
      "subnets with max cosine ≥ 99%",
    ],
    [
      "More diverse weights",
      t.subnets_max_cosine_lt_95 != null ? fmtInt(t.subnets_max_cosine_lt_95) : "—",
      mostDiverse ? `lowest max cosine: SN${mostDiverse.netuid} ${mostDiverse.name}` : "max cosine below 95%",
    ],
    [
      "Most concentrated",
      giniS ? fmtPct(giniS.stake_gini, 1) + " Gini" : "—",
      giniS ? `SN${giniS.netuid} ${giniS.name}` : "—",
    ],
  ];
  $("kpis").innerHTML = cells.map(([l, v, s]) => `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
}

function kindLabel(kind, delta) {
  const map = {
    emission_share: "Emission",
    stake_gini: "Gini",
    copy_suspicion: "Copy score",
    validator_count: "Validators",
    new_subnet: "New",
    removed_subnet: "Removed",
  };
  const up = delta == null ? "new" : delta > 0 ? "up" : delta < 0 ? "down" : "new";
  return `<span class="k ${up}">${map[kind] || kind}</span>`;
}

function digestText(d) {
  if (d.kind === "new_subnet") return `New subnet appeared, emission share ${fmtPct(d.emission_share)}.`;
  if (d.kind === "removed_subnet") return `Subnet no longer present (was ${fmtPct(d.emission_share)}).`;
  const sign = d.delta > 0 ? "rose" : "fell";
  if (d.kind === "emission_share") return `Emission share ${sign} from ${fmtPct(d.from)} to ${fmtPct(d.to)} (${d.delta > 0 ? "+" : ""}${(d.delta * 100).toFixed(2)} pp).`;
  if (d.kind === "stake_gini") return `Stake Gini ${sign} from ${fmtPct(d.from)} to ${fmtPct(d.to)}.`;
  if (d.kind === "copy_suspicion") return `Copy suspicion ${sign} from ${fmtPct(d.from, 1)} to ${fmtPct(d.to, 1)}.`;
  if (d.kind === "validator_count") return `Validator count ${sign} from ${d.from} to ${d.to}.`;
  return JSON.stringify(d);
}

function renderDigest() {
  const d = DATA.digest || [];
  $("digestMeta").textContent = d.length ? `${d.length} measured change${d.length === 1 ? "" : "s"}` : "";
  if (!d.length) {
    const why = DATA.compare_error
      ? `No digest: the historical snapshot failed (${DATA.compare_error}).`
      : DATA.compare_block
        ? "No measured changes crossed the digest thresholds between the two snapshots."
        : "No day-over-day digest yet — the historical snapshot was not available.";
    $("digestList").innerHTML = `<div class="muted">${why}</div>`;
    return;
  }
  $("digestList").innerHTML = d.map((item) => `
    <div class="item" data-netuid="${item.netuid}">
      ${kindLabel(item.kind, item.delta)}
      <div class="t"><b>SN${item.netuid} ${item.name || ""}</b> — ${digestText(item)}</div>
      <div class="n">${item.delta == null ? "" : (item.delta > 0 ? "+" : "") + (item.kind === "validator_count" ? item.delta : (item.delta * 100).toFixed(2) + " pp")}</div>
    </div>`).join("");
  $("digestList").querySelectorAll(".item").forEach((el) => {
    el.addEventListener("click", () => openDetail(+el.dataset.netuid));
  });
}

function filtered() {
  const q = ($("q").value || "").trim().toLowerCase();
  const onlyCopy = $("flagCopy").checked;
  const onlyConc = $("flagConc").checked;
  return (DATA.subnets || []).filter((s) => {
    if (onlyCopy && !highCopy(s)) return false;
    if (onlyConc && !highConc(s)) return false;
    if (!q) return true;
    return String(s.netuid) === q || String(s.netuid).includes(q) || (s.name || "").toLowerCase().includes(q);
  });
}

function flags(s) {
  let h = "";
  if (!s.is_root && !s.emission_enabled) h += `<span class="pill off">emission off</span>`;
  if (diverseWeights(s)) h += `<span class="pill off" style="color:var(--g);border-color:#4ade8066">diverse</span>`;
  else if (highCopy(s)) h += `<span class="pill copy">aligned</span>`;
  if (highConc(s)) h += `<span class="pill conc">concentrated</span>`;
  return h;
}

function renderTable() {
  const rows = filtered().slice().sort((a, b) => {
    const av = a[sortKey], bv = b[sortKey];
    if (av == null && bv == null) return a.netuid - b.netuid;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === "string") return av.localeCompare(bv) * sortDir;
    return (av - bv) * sortDir;
  });
  $("tableMeta").textContent = `${rows.length} shown / ${(DATA.subnets || []).length}`;
  $("rows").innerHTML = rows.map((s) => {
    const w = Math.max(0, Math.min(100, (s.emission_share || 0) * 1000)); // 10% share = 100px-ish via %
    const barW = Math.round(Math.min(72, (s.emission_share || 0) * 720));
    return `<tr data-netuid="${s.netuid}">
      <td class="num">${s.netuid}</td>
      <td>${s.name || "—"}${flags(s)}</td>
      <td class="num"><span class="bar" style="width:${barW}px"></span>${s.is_root ? "—" : fmtPct(s.emission_share, 2)}${deltaSpan(s.emission_share_delta, true)}</td>
      <td class="num">${s.is_root ? "—" : fmtNum(s.est_tao_per_day, 1)}</td>
      <td class="num">${fmtInt(s.validator_count)}${deltaSpan(s.validator_count_delta, false)}</td>
      <td class="num">${fmtPct(s.stake_gini, 1)}${deltaSpan(s.stake_gini_delta, true)}</td>
      <td class="num">${fmtPct(s.stake_top5, 1)}</td>
      <td class="num">${fmtPct(s.copy_suspicion, 1)}${deltaSpan(s.copy_suspicion_delta, true)}</td>
    </tr>`;
  }).join("");
  $("rows").querySelectorAll("tr").forEach((tr) => tr.addEventListener("click", () => openDetail(+tr.dataset.netuid)));
  document.querySelectorAll("th[data-key]").forEach((th) => {
    th.classList.toggle("active", th.dataset.key === sortKey);
  });
  $("tableNote").textContent = "Click a row for validator pairs and the raw metric values. On many subnets the revealed weight vectors are nearly identical — “aligned” means max cosine ≥ 0.99 or suspicion ≥ 95%. “diverse” means max cosine is below 95%. “concentrated” means Gini ≥ 0.95 or a single neuron holds ≥ 50% of stake weight.";
}

function metric(label, value, sub) {
  return `<div class="metric"><div class="l">${label}</div><div class="v">${value}</div>${sub ? `<div class="muted">${sub}</div>` : ""}</div>`;
}

function openDetail(netuid) {
  const s = (DATA.subnets || []).find((x) => x.netuid === netuid);
  if (!s) return;
  const ident = s.identity || {};
  const links = [ident.subnet_url, ident.github_repo, ident.url].filter(Boolean);
  const pairs = (s.similar_pairs || []).map((p) => {
    const an = p.a_name ? `${p.a_name} ` : "";
    const bn = p.b_name ? `${p.b_name} ` : "";
    return `<div class="row"><div>UID ${p.a_uid} ${an}<span class="hk">${shortKey(p.a_hotkey)}</span> · UID ${p.b_uid} ${bn}<span class="hk">${shortKey(p.b_hotkey)}</span></div><div class="num">${fmtPct(p.cosine, 2)}</div></div>`;
  }).join("") || `<p class="muted">No validator pairs at or above 90% cosine in this snapshot.${s.commit_reveal_enabled ? " This subnet uses commit-reveal, so the latest weights may not be visible yet." : ""}</p>`;
  const skipped = s.copy_validators_skipped
    ? `${s.copy_validators_skipped} permitted validator${s.copy_validators_skipped === 1 ? "" : "s"} had no usable (non-self) weight row and were skipped.`
    : "Every permitted validator had a usable weight row.";
  $("detailBody").innerHTML = `
    <div class="mh">
      <h3>SN${s.netuid} ${s.name || ""}</h3>
      <div class="muted">${s.is_root ? "Root network · " : ""}${s.symbol ? "token " + s.symbol + " · " : ""}${s.emission_enabled ? "emission enabled" : "emission disabled"}${s.commit_reveal_enabled ? " · commit-reveal on" : ""}${flags(s)}</div>
      ${links.length ? `<div class="muted">${links.map((u) => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`).join(" · ")}</div>` : ""}
    </div>
    <div class="grid2">
      ${metric("Emission share", s.is_root ? "—" : fmtPct(s.emission_share, 3), "demand " + fmtPct(s.demand_share, 3) + (s.emission_share_delta != null ? " · Δ " + (s.emission_share_delta * 100).toFixed(2) + " pp" : ""))}
      ${metric("Est. τ / day", s.is_root ? "—" : fmtNum(s.est_tao_per_day, 2), "share × block emission × 7,200")}
      ${metric("Moving price", fmtNum(s.moving_price, 6), s.spot_price != null ? "spot " + fmtNum(s.spot_price, 6) : "")}
      ${metric("Validators", fmtInt(s.validator_count), `of ${fmtInt(s.neuron_count)} neurons (cap ${fmtInt(s.max_validators)})`)}
      ${metric("Stake Gini", fmtPct(s.stake_gini, 2), `top-1 ${fmtPct(s.stake_top1, 1)} · top-5 ${fmtPct(s.stake_top5, 1)} · top-10 ${fmtPct(s.stake_top10, 1)}`)}
      ${metric("Validator Gini", fmtPct(s.validator_stake_gini, 2), `top validator ${fmtPct(s.validator_stake_top1, 1)} of validator stake`)}
      ${metric("Copy suspicion", fmtPct(s.copy_suspicion, 1), `max cosine ${fmtPct(s.copy_max_cosine, 2)} · ${s.copy_pairs_ge_99 || 0} pairs ≥ 99% · ${s.copy_pairs_ge_95 || 0} pairs ≥ 95%`)}
      ${metric("Stake weight", fmtNum(s.total_stake_weight, 1), "alpha + TAO × TaoWeight, in alpha terms")}
    </div>
    <h3 style="margin:18px 0 4px;font-size:16px">Most similar validator weight vectors</h3>
    <p class="muted">${skipped} Compared ${fmtInt(s.copy_validators_compared)} validators. Pairs shown are cosine ≥ 90% after dropping self-weights.</p>
    <div class="pairs">${pairs}</div>
    <p class="muted" style="margin-top:16px">Owner hotkey <span class="hk">${s.owner_hotkey || "—"}</span>${s.registered_at ? " · registered at block " + s.registered_at.toLocaleString() : ""}</p>
  `;
  $("detail").hidden = false;
}

function closeDetail() { $("detail").hidden = true; }

async function boot() {
  try {
    const res = await fetch("data/latest.json", { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    DATA = await res.json();
  } catch (err) {
    $("status").innerHTML = `<span class="status"><span class="pulse warn"></span><span>Could not load data/latest.json (${err.message}). Serve the web/ folder over HTTP and run python collect.py first.</span></span>`;
    return;
  }
  renderStatus();
  renderKpis();
  renderDigest();
  renderTable();
  $("q").addEventListener("input", renderTable);
  $("flagCopy").addEventListener("change", renderTable);
  $("flagDiverse").addEventListener("change", renderTable);
  $("flagConc").addEventListener("change", renderTable);
  document.querySelectorAll("th[data-key]").forEach((th) => {
    th.addEventListener("click", () => {
      const k = th.dataset.key;
      if (sortKey === k) sortDir *= -1;
      else { sortKey = k; sortDir = k === "name" ? 1 : -1; }
      renderTable();
    });
  });
  $("close").addEventListener("click", closeDetail);
  $("detail").addEventListener("click", (e) => { if (e.target.id === "detail") closeDetail(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDetail(); });
}
boot();
