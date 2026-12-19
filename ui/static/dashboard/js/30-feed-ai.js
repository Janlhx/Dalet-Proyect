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

