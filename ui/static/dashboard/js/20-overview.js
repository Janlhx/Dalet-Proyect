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
    renderSupporters((data.ai || {}).supporters);
    renderCommands(data.commands || {});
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
/* Spec-031: supporters de Ko-fi y su bolsa aparte (el extra no sale del presupuesto de los servidores) */
function renderSupporters(s) {
    if (!s) { setText('supporters-line', ''); return; }
    const cap = s.pool_limit > 0 ? compact(s.pool_limit) : 'no cap';
    setText('supporters-line', `Ko-fi supporters: ${fmt(s.active)} · supporter pool today: ${compact(s.pool_tokens)} / ${cap} tokens, ${fmt(s.pool_images)} images`);
}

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

