/* Dalet dashboard (Spec-025).
   Plain JavaScript, no framework and no chart library: the page polls /api/telemetry
   and redraws a few lists. Every value that comes from Discord users goes through esc(). */
'use strict';

const KEY_STORAGE = 'dalet_dashboard_key';
const PAGES = { overview: 'Overview', ai: 'AI usage', feedback: 'Feedback', memory: 'Memory & data', system: 'System' };
const STATE_WORDS = { up: 'up', degraded: 'degraded', down: 'down', off: 'off', null: 'no data' };

let currentPage = 'overview';
let currentDbView = 'memories';
let memorySearch = '';
let searchTimer = null;
let refreshTimer = null;
let lastUpdate = 0;
let lastTelemetry = null;

/* ---------- small helpers ---------- */
const $ = (id) => document.getElementById(id);

function esc(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function fmt(n) {
    if (n === null || n === undefined || Number.isNaN(n)) return '-';
    return Number(n).toLocaleString('en-US');
}

/* 2410000 -> "2.41M": compact numbers are easier to scan in a KPI */
function compact(n) {
    if (n === null || n === undefined) return '-';
    return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(n);
}

function ms(n) {
    if (!n) return '-';
    return n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${Math.round(n)} ms`;
}

function setText(id, text) {
    const el = $(id);
    if (el) el.textContent = text;
}

/* ---------- auth (same storage key and ?key= support as before) ---------- */
function getKey() {
    const urlKey = new URLSearchParams(window.location.search).get('key');
    if (urlKey) localStorage.setItem(KEY_STORAGE, urlKey.trim());
    return (urlKey || localStorage.getItem(KEY_STORAGE) || '').trim();
}

function authHeaders() {
    const key = getKey();
    return key ? { 'X-Dashboard-Secret': key } : {};
}

function updateKeyButton() {
    const ok = Boolean(localStorage.getItem(KEY_STORAGE));
    $('btn-key').classList.toggle('ok', ok);
    setText('label-key', ok ? 'Access key saved' : 'Set access key');
}

function openKeyDialog() {
    const dialog = $('key-dialog');
    if (dialog.open) return;
    $('key-input').value = localStorage.getItem(KEY_STORAGE) || '';
    dialog.showModal();
}

$('key-dialog').addEventListener('close', () => {
    if ($('key-dialog').returnValue !== 'save') return;
    localStorage.setItem(KEY_STORAGE, $('key-input').value.trim());
    updateKeyButton();
    refresh();
});

/* fetch + the 401/503 handling every endpoint needs */
async function api(path) {
    const res = await fetch(path, { headers: authHeaders() });
    if (res.status === 401) {
        showBanner('This page needs the access key. Use "Set access key" in the sidebar.', true);
        openKeyDialog();
        return null;
    }
    if (res.status === 503) {
        showBanner('DASHBOARD_SECRET is not set on the server, so the data endpoints are disabled.', true);
        return null;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status} on ${path}`);
    return res.json();
}

function showBanner(text, warn) {
    const el = $('banner');
    if (!text) { el.hidden = true; return; }
    el.hidden = false;
    el.textContent = text;
    el.classList.toggle('warn', Boolean(warn));
}

/* ---------- navigation ---------- */
function showPage(page) {
    currentPage = page;
    document.querySelectorAll('.nav-item').forEach((btn) => {
        const active = btn.dataset.page === page;
        btn.classList.toggle('active', active);
        if (active) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });
    Object.keys(PAGES).forEach((p) => { $(`page-${p}`).hidden = p !== page; });
    setText('page-title', PAGES[page]);
    refresh();
}

document.querySelectorAll('.nav-item').forEach((btn) => btn.addEventListener('click', () => showPage(btn.dataset.page)));

function showDbView(view) {
    currentDbView = view;
    document.querySelectorAll('.seg').forEach((btn) => {
        const active = btn.dataset.dbview === view;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', String(active));
    });
    ['memories', 'mod', 'tables'].forEach((v) => { $(`dbview-${v}`).hidden = v !== view; });
    $('memory-search-wrap').hidden = view !== 'memories';
    fetchDatabase();
}

document.querySelectorAll('.seg').forEach((btn) => btn.addEventListener('click', () => showDbView(btn.dataset.dbview)));

$('memory-search').addEventListener('input', (e) => {
    memorySearch = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(fetchMemories, 300); // debounce: wait until typing stops
});

/* ---------- refresh loop ---------- */
async function refresh() {
    try {
        await fetchTelemetry();
        if (currentPage === 'feedback') await fetchFeedbacks();
        if (currentPage === 'memory') await fetchDatabase();
    } catch (err) {
        console.error(err);
        showBanner('Could not reach the bot. Retrying on the next refresh.', true);
    }
}

function setCadence(msValue) {
    clearInterval(refreshTimer);
    refreshTimer = msValue > 0 ? setInterval(refresh, msValue) : null;
}

$('cadence').addEventListener('change', (e) => setCadence(Number(e.target.value)));
$('btn-refresh').addEventListener('click', refresh);
$('btn-key').addEventListener('click', openKeyDialog);

/* "updated 4s ago" ticks every second without refetching */
setInterval(() => {
    if (!lastUpdate) return;
    const secs = Math.round((Date.now() - lastUpdate) / 1000);
    setText('last-update', secs < 2 ? 'updated just now' : `updated ${secs}s ago`);
}, 1000);

/* ---------- telemetry ---------- */
const PROVIDERS = [['deepseek', 'DeepSeek'], ['groq', 'Groq'], ['gemini', 'Gemini'], ['openrouter', 'OpenRouter']];

async function fetchTelemetry() {
    const data = await api('/api/telemetry');
    if (!data) return;
    lastTelemetry = data;
    lastUpdate = Date.now();
    showBanner(data.ai && data.ai.live === false ? 'Dalet is not connected right now. Showing the totals saved on disk.' : '');
    renderBrand(data);
    renderHero(data);
    renderStatus(data.status || []);
    renderKpis(data);
    renderTokensPerHour(data.tokens_per_hour || []);
    renderServers((data.ai || {}).top_servers_today || []);
    renderUsers((data.ai || {}).top_users_today || []);
    renderCommands(data.commands || {});
    renderProactive(data.proactive || null);
    renderFeed((data.ai || {}).recent_interactions || []);
    renderProviders(data.ai || {});
    renderInteractions((data.ai || {}).recent_interactions || []);
    renderSystem(data);
}

function totals(ai) {
    let requests = 0, prompt = 0, completion = 0, latencyWeighted = 0;
    PROVIDERS.forEach(([key]) => {
        const p = ai[key] || {};
        requests += p.requests || 0;
        prompt += p.prompt_tokens || 0;
        completion += p.completion_tokens || 0;
        latencyWeighted += (p.avg_latency_ms || 0) * (p.requests || 0);
    });
    return { requests, prompt, completion, tokens: prompt + completion, latency: requests ? latencyWeighted / requests : 0 };
}

function renderBrand(data) {
    const d = data.discord || {};
    setText('brand-name', d.name || 'Dalet');
    setText('brand-sub', d.online ? `online · up ${d.uptime_formatted || '-'}` : 'offline');
    const badge = $('env-badge');
    badge.textContent = data.env || 'prod';
    badge.classList.toggle('dev', data.env === 'dev');
    const avatar = $('brand-avatar');
    // Only trust Discord's CDN for the avatar image
    if (d.avatar_url && d.avatar_url.startsWith('https://cdn.discordapp.com/') && !avatar.querySelector('img')) {
        const img = document.createElement('img');
        img.src = d.avatar_url;
        img.alt = '';
        img.onerror = () => img.remove();
        avatar.textContent = '';
        avatar.appendChild(img);
    }
}

/* One plain sentence about her day, built from the same numbers shown below (no AI call). */
function renderHero(data) {
    const ai = data.ai || {};
    const today = ai.today || null;
    const servers = ai.top_servers_today || [];
    const status = data.status || [];
    const t = totals(ai);

    setText('hero-replies', today ? fmt(today.requests) : '-');
    setText('hero-tokens', today ? compact(today.tokens) : '-');
    setText('hero-latency', ms(t.latency));

    if (ai.live === false) {
        setText('hero-sentence', "She's offline right now. The numbers below are what was saved before she went quiet.");
        return;
    }
    const parts = [];
    if (today && today.requests) {
        parts.push(`${fmt(today.requests)} replies today across ${today.servers} server${today.servers === 1 ? '' : 's'}.`);
    } else {
        parts.push('No AI replies yet today.');
    }
    const cooling = status.filter((s) => PROVIDERS.some(([k]) => k === s.key) && s.state === 'degraded');
    const ready = status.filter((s) => PROVIDERS.some(([k]) => k === s.key) && s.state === 'up');
    if (cooling.length) {
        const backup = ready.length ? `${ready[0].name} is covering` : 'nobody is covering right now';
        parts.push(`${cooling.map((s) => s.name).join(' and ')} ${cooling.length > 1 ? 'are' : 'is'} cooling down, ${backup}.`);
    }
    const throttled = servers.filter((s) => s.limit && s.tokens >= s.limit);
    if (throttled.length) {
        parts.push(`${throttled.length} server${throttled.length > 1 ? 's' : ''} used up today's AI budget.`);
    }
    if (!cooling.length && !throttled.length) parts.push('Nothing on fire.');
    setText('hero-sentence', parts.join(' '));
}

function bucketLabel(index, total) {
    const minsAgo = (total - 1 - index) * 30;
    if (minsAgo === 0) return 'now';
    const h = Math.floor(minsAgo / 60), m = minsAgo % 60;
    return `${h ? `${h}h ` : ''}${m ? `${m}m ` : ''}ago`;
}

function renderStatus(rows) {
    $('status-list').innerHTML = rows.map((row) => {
        const history = row.history || [];
        const ticks = history.map((s, i) =>
            `<span class="${s ? `s-${s}` : ''}" title="${esc(bucketLabel(i, history.length))}: ${esc(STATE_WORDS[s] || 'no data')}"></span>`
        ).join('');
        const state = row.state || null;
        return `<div class="status-row">
            <span class="status-name"><span class="dot ${state ? `s-${state}` : ''}"></span>${esc(row.name)}</span>
            <span class="strip" aria-hidden="true">${ticks}</span>
            <span class="status-detail mono"><span class="t-${state || 'none'}">${esc(STATE_WORDS[state] || 'no data')}</span> · ${esc(row.detail || '')}</span>
        </div>`;
    }).join('');
}

function renderKpis(data) {
    const ai = data.ai || {};
    const d = data.discord || {};
    const t = totals(ai);
    setText('kpi-requests', compact(t.requests));
    setText('kpi-requests-sub', PROVIDERS.map(([k, n]) => `${n.slice(0, 2)} ${compact((ai[k] || {}).requests || 0)}`).join(' · '));
    setText('kpi-tokens', compact(t.tokens));
    setText('kpi-tokens-sub', `in ${compact(t.prompt)} / out ${compact(t.completion)}`);
    const cost = typeof ai.estimated_cost_usd === 'number' ? ai.estimated_cost_usd : 0;
    setText('kpi-spend', `$${cost.toFixed(2)}`);
    if (ai.credit_balance !== null && ai.credit_balance !== undefined) {
        setText('kpi-spend-sub', `$${Math.max(0, ai.credit_balance - cost).toFixed(2)} credit left`);
    } else {
        setText('kpi-spend-sub', 'DeepSeek only, the others are free tiers');
    }
    setText('kpi-servers', `${fmt(d.guilds || 0)} servers`);
    setText('kpi-servers-sub', `${compact(d.users || 0)} members · ping ${d.latency_ms || 0} ms`);
}

function renderTokensPerHour(values) {
    const chart = $('tph-chart');
    const known = values.filter((v) => v !== null);
    if (!known.length) {
        chart.innerHTML = '<span class="bars-empty">Collecting data. The first bars appear after the bot has been running for an hour.</span>';
        return;
    }
    const max = Math.max(1, ...known);
    chart.innerHTML = values.map((v, i) => {
        const label = `${values.length - 1 - i === 0 ? 'this hour' : `${values.length - 1 - i}h ago`}`;
        if (v === null) return `<span class="bar empty" title="${label}: no data"></span>`;
        return `<span class="bar" style="height:${Math.max(1, (v / max) * 100).toFixed(1)}%" title="${label}: ${fmt(v)} tokens"></span>`;
    }).join('');
    chart.setAttribute('aria-label', `Tokens per hour, highest ${fmt(max)}`);
}

function renderServers(rows) {
    renderBudgetTable('servers-body', rows, 'server_id', 'No AI replies in any server yet today.');
}

/* Spec-017: same table for users (their budget is global across servers). */
function renderUsers(rows) {
    renderBudgetTable('users-body', rows, 'user_id', 'No AI replies to any user yet today.');
}

function renderBudgetTable(bodyId, rows, idKey, emptyText) {
    const body = $(bodyId);
    if (!rows.length) {
        body.innerHTML = `<tr class="empty-row"><td colspan="5">${esc(emptyText)}</td></tr>`;
        return;
    }
    // Sorted by how close each row is to its limit, so problems float to the top
    const sorted = rows.map((r) => ({ ...r, pct: r.limit ? (r.tokens / r.limit) * 100 : null }))
        .sort((a, b) => (b.pct ?? -1) - (a.pct ?? -1) || b.tokens - a.tokens);
    body.innerHTML = sorted.map((r) => {
        let cls = '', state = 'OK', stateCls = 'muted';
        if (r.pct === null) { state = 'No limit'; }
        else if (r.pct >= 100) { cls = 'down'; state = 'Throttled'; stateCls = 't-down'; }
        else if (r.pct >= 80) { cls = 'warn'; state = 'Near limit'; stateCls = 't-degraded'; }
        const meter = r.pct === null
            ? '<span class="muted small">unlimited</span>'
            : `<div class="meter"><div class="meter-track"><div class="meter-fill ${cls}" style="width:${Math.min(100, r.pct).toFixed(1)}%"></div></div><span class="meter-label">${Math.round(r.pct)}%</span></div>`;
        return `<tr>
            <td>${esc(r.name || r[idKey])}</td>
            <td class="num">${fmt(r.requests)}</td>
            <td class="num">${compact(r.tokens)}</td>
            <td>${meter}</td>
            <td class="${stateCls}">${state}</td>
        </tr>`;
    }).join('');
}

// Spec-026: comandos más usados en los últimos 7 días (tabla CommandUsage)
function renderCommands(info) {
    const body = $('commands-body');
    const rows = info.top || [];
    const total = info.total || 0;
    setText('commands-summary', total
        ? `${fmt(total)} commands run, ${fmt(info.failed || 0)} failed`
        : 'slash (/) and prefix (d.) counted separately');
    if (!rows.length) {
        body.innerHTML = '<tr class="empty-row"><td colspan="5">No commands recorded in the last 7 days.</td></tr>';
        return;
    }
    body.innerHTML = rows.map((r) => {
        const pct = total ? (r.uses / total) * 100 : 0;
        const failCls = r.failed ? 't-degraded' : 'muted';
        return `<tr>
            <td class="mono">${esc(r.name)}</td>
            <td class="num">${fmt(r.uses)}</td>
            <td class="num">${fmt(r.users || 0)}</td>
            <td class="num ${failCls}">${fmt(r.failed || 0)}</td>
            <td><div class="meter"><div class="meter-track"><div class="meter-fill" style="width:${Math.min(100, pct).toFixed(1)}%"></div></div><span class="meter-label">${Math.round(pct)}%</span></div></td>
        </tr>`;
    }).join('');
}

// Spec-027: decisiones del modo proactivo de hoy (UTC) y motivos para quedarse callada
function renderProactive(info) {
    const body = $('proactive-body');
    if (!body) return;
    if (!info) {
        setText('proactive-summary', 'no data');
        body.innerHTML = '<tr class="empty-row"><td colspan="2">Proactive stats are not available.</td></tr>';
        return;
    }
    const lim = info.limits || {};
    setText('proactive-summary',
        `${compact(info.tokens || 0)} tokens · max ${lim.max_messages_per_channel_hour ?? '-'} lines and ` +
        `${lim.max_reactions_per_channel_hour ?? '-'} reactions per channel per hour · ` +
        `${Math.round((info.budget_share || 0) * 100)}% of each server budget`);
    const labels = {
        cooldown: 'Skipped: cooldown', few_messages: 'Skipped: not enough messages yet',
        not_meaningful: 'Skipped: message too short', few_authors: `Skipped: fewer than ${lim.min_authors ?? 2} people talking`,
        chance: 'Skipped: random roll', cap: 'Skipped: hourly line cap', budget: 'Skipped: proactive budget used up',
        ratelimit: 'Skipped: rate limit', other_bot: 'Skipped: talking to another bot', error: 'Skipped: error',
    };
    const rows = [
        ['Messages seen in proactive channels', info.evaluated],
        ['Pre-filter said yes', info.prefilter_yes],
        ['Pre-filter said no', info.prefilter_no],
        ['Spoke', info.spoke],
        ['Reacted', info.reacted],
        ['Chose to pass', info.passed],
    ];
    Object.entries(info.skipped || {}).forEach(([k, v]) => { if (v) rows.push([labels[k] || `Skipped: ${k}`, v]); });
    body.innerHTML = rows.map(([label, n]) => `<tr>
            <td>${esc(label)}</td>
            <td class="num">${fmt(n || 0)}</td>
        </tr>`).join('');
}

function renderFeed(items) {
    const latest = items.slice(-5).reverse();
    if (!latest.length) {
        $('feed-bubbles').innerHTML = '<div class="feed-empty">No conversations since the bot started.</div>';
        return;
    }
    $('feed-bubbles').innerHTML = latest.map((it) => `<div class="msg">
        <div class="msg-meta"><b>${esc(it.user || 'someone')}</b>${it.server ? `<span>in ${esc(it.server)}</span>` : ''}
            <span class="right">${esc(it.timestamp || '')} · ${esc(it.provider || '')} · ${fmt((it.prompt_tokens || 0) + (it.completion_tokens || 0))} tok</span></div>
        <div class="msg-user">${esc(it.trigger || '')}</div>
        ${it.reply ? `<div class="msg-reply">${esc(it.reply)}</div>` : ''}
    </div>`).join('');
}

function renderProviders(ai) {
    const status = (lastTelemetry && lastTelemetry.status) || [];
    setText('routing-mode', `routing: ${ai.routing_mode || 'auto'}, tried in this order`);
    $('providers-body').innerHTML = PROVIDERS.map(([key, name]) => {
        const p = ai[key] || {};
        const s = status.find((row) => row.key === key) || {};
        const state = s.state || null;
        return `<tr>
            <td>${esc(name)}</td>
            <td class="mono small">${esc(p.model || '-')}</td>
            <td><span class="t-${state || 'none'}">${esc(STATE_WORDS[state] || 'no data')}</span>${state === 'degraded' ? ` <span class="muted small">(${esc(s.detail)})</span>` : ''}</td>
            <td class="num">${fmt(p.requests || 0)}</td>
            <td class="num">${compact(p.prompt_tokens || 0)}</td>
            <td class="num">${compact(p.completion_tokens || 0)}</td>
            <td class="num">${p.avg_latency_ms ? ms(p.avg_latency_ms) : '-'}</td>
            <td class="num">${fmt(p.errors || 0)}</td>
        </tr>`;
    }).join('');
    setText('cost-note', 'Spend is estimated from DeepSeek token prices. Latency is the average of the last 20 replies per provider.');
}

function renderInteractions(items) {
    setText('interactions-count', `${items.length} kept in memory`);
    const rows = items.slice().reverse();
    $('interactions-body').innerHTML = rows.length ? rows.map((it) => `<tr>
        <td class="mono small">${esc(it.timestamp || '')}</td>
        <td>${esc(it.server || '-')}</td>
        <td>${esc(it.user || '-')}</td>
        <td class="clip" title="${esc(it.trigger || '')}">${esc(it.trigger || '')}</td>
        <td>${esc(it.provider || '')}</td>
        <td class="num">${fmt(it.prompt_tokens || 0)} / ${fmt(it.completion_tokens || 0)}</td>
        <td class="num">${ms(it.latency_ms)}</td>
    </tr>`).join('') : '<tr class="empty-row"><td colspan="7">No AI replies since the bot started.</td></tr>';
}

function renderSystem(data) {
    const d = data.discord || {};
    const db = data.db || {};
    const facts = [
        ['Environment', data.env === 'dev' ? 'dev (test bot, local database)' : 'prod'],
        ['Discord gateway', d.online ? `connected, ${d.latency_ms || 0} ms ping` : 'not connected'],
        ['Servers', fmt(d.guilds || 0)],
        ['Members in those servers', fmt(d.users || 0)],
        ['Uptime', d.uptime_formatted || '-'],
        ['Shard', String(d.shard_id ?? 0)],
        ['Database', db.turso_status || '-'],
        ['Local SQLite', db.sqlite_status || '-'],
        ['Users cached in memory', fmt(db.cache_items || 0)],
        ['Chat log buffer', `${db.log_buffer_size || 0} of ${db.log_buffer_max || 20} before flush`],
    ];
    $('system-facts').innerHTML = facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd class="mono">${esc(v)}</dd>`).join('');
}

/* ---------- feedback ---------- */
async function fetchFeedbacks() {
    const data = await api('/api/feedbacks');
    if (!data) return;
    const list = data.feedbacks || [];
    setText('count-feedback', list.length ? String(list.length) : '');
    if (!list.length) {
        $('feedback-list').innerHTML = '<div class="card pad muted" style="padding:24px">No feedback yet. It shows up here when someone uses /feedback in Discord.</div>';
        return;
    }
    const fallback = 'https://cdn.discordapp.com/embed/avatars/0.png';
    $('feedback-list').innerHTML = list.map((fb) => {
        const avatar = String(fb.user_avatar || fb.avatar_url || '');
        const src = avatar.startsWith('https://cdn.discordapp.com/') ? avatar : fallback;
        return `<article class="fb">
            <div class="fb-head">
                <img src="${esc(src)}" alt="" loading="lazy">
                <div><div class="fb-name">${esc(fb.user_name || 'Unknown user')}</div>
                <div class="muted small">${esc(fb.server_name || 'DM')} · #${esc(fb.channel_name || 'general')}</div></div>
            </div>
            <div class="fb-body">${esc(fb.content || '')}</div>
            <div class="fb-foot"><span>${esc(fb.user_id || '')}</span><span>${esc(fb.created_at || '')}</span></div>
        </article>`;
    }).join('');
}

/* ---------- memory & data ---------- */
async function fetchDatabase() {
    await fetchOverview();
    if (currentDbView === 'memories') await fetchMemories();
    if (currentDbView === 'mod') await fetchModActions();
}

async function fetchOverview() {
    const data = await api('/api/database/overview');
    if (!data) return;
    setText('db-engine', data.engine || '-');
    setText('db-rows', fmt(data.total_rows || 0));
    setText('db-tables-count', `${(data.tables || []).length} tables`);
    $('tables-body').innerHTML = (data.tables || []).map((t) => `<tr>
        <td class="mono small">${esc(t.table)}</td>
        <td class="muted">${esc(t.description || '')}</td>
        <td class="num">${fmt(t.row_count || 0)}</td>
    </tr>`).join('');
}

function field(label, value, quote) {
    if (!value) return '';
    return `<div><div class="field-label">${esc(label)}</div><div class="field${quote ? ' quote' : ''}">${esc(value)}</div></div>`;
}

function copyButton(id) {
    return `<button class="copy" type="button" data-copy="${esc(id)}" title="Copy user ID">${esc(id)}</button>`;
}

async function fetchMemories() {
    const q = memorySearch ? `?q=${encodeURIComponent(memorySearch)}` : '';
    const data = await api(`/api/database/memories${q}`);
    if (!data) return;
    const memories = data.memories || [];
    const personas = data.personas || [];
    const insights = data.insights || [];
    setText('db-memories', fmt(data.total || memories.length));

    if (!memories.length && !personas.length && !insights.length) {
        $('dbview-memories').innerHTML = `<div class="card muted" style="padding:24px">${memorySearch ? 'Nothing matches that search.' : 'No memories yet. Dalet saves them as she talks with people.'}</div>`;
        return;
    }
    const cards = [];
    insights.forEach((ins) => cards.push(`<article class="mem">
        <div class="mem-head"><span class="tag kind">style rule</span><span class="muted">from a chat with ${esc(ins.user_name || 'someone')}</span><span class="mem-time">${esc(ins.created_at || '')}</span></div>
        ${field('What they said', ins.user_message, true)}
        ${field('What went wrong', ins.critique)}
        ${field('Rule she follows now', ins.style_rule)}
    </article>`));
    personas.forEach((p) => cards.push(`<article class="mem">
        <div class="mem-head"><span class="tag kind">profile</span><b>${esc(p.user_name || 'User')}</b>${copyButton(p.user_id || '')}<span class="muted">${fmt(p.memory_count || 0)} updates</span><span class="mem-time">${esc(p.updated_at || '')}</span></div>
        ${field('Who they are (L3)', p.persona_l3 || 'still being built')}
        ${field('What is going on now (L2)', p.scenario_l2)}
    </article>`));
    memories.forEach((m) => cards.push(`<article class="mem">
        <div class="mem-head"><span class="tag kind">memory</span><span class="tag">${esc(m.topic || 'general')}</span>${copyButton(m.user_id || '')}<span class="mem-time">${esc(m.timestamp || '')}</span></div>
        ${field('They said', m.user_message, true)}
        ${field('She thought', m.dalet_thought, true)}
        ${field('Saved as', m.content)}
    </article>`));
    $('dbview-memories').innerHTML = cards.join('');
}

/* one listener for every copy button, even ones added later (event delegation) */
document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-copy]');
    if (!btn || !navigator.clipboard) return;
    navigator.clipboard.writeText(btn.dataset.copy).then(() => {
        const original = btn.textContent;
        btn.textContent = 'copied';
        setTimeout(() => { btn.textContent = original; }, 1200);
    });
});

async function fetchModActions() {
    const data = await api('/api/database/mod_actions');
    if (!data) return;
    const actions = data.actions || [];
    setText('db-mod', fmt(data.total || actions.length));
    $('mod-body').innerHTML = actions.length ? actions.map((a) => {
        const sev = String(a.severity || 'low').toLowerCase();
        const sevCls = sev === 'critical' || sev === 'high' ? 'sev-high' : sev === 'medium' ? 'sev-medium' : 'sev-low';
        return `<tr>
            <td class="mono small">${esc(a.occurred_at || '')}</td>
            <td class="${sevCls}">${esc(sev)}</td>
            <td class="mono small">${esc(a.method || 'rule')}</td>
            <td>${esc(a.user_name || 'Unknown')} <span class="muted mono small">${esc(a.user_id || '')}</span></td>
            <td>${esc(a.action_taken || 'notify')}</td>
            <td class="clip" title="${esc(a.reason || '')}">${esc(a.reason || '')}</td>
        </tr>`;
    }).join('') : '<tr class="empty-row"><td colspan="6">No moderation actions recorded.</td></tr>';
}

/* ---------- start ---------- */
updateKeyButton();
refresh();
fetchFeedbacks().catch(() => {}); // fills the sidebar count once
setCadence(10000);
