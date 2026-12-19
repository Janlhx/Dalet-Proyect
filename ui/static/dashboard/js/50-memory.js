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
refresh();
fetchFeedbacks().catch(() => {}); // fills the sidebar count once
setCadence(10000);
