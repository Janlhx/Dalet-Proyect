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

