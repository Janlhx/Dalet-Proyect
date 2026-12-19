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

/* "updated 4s ago" ticks every second without refetching */
setInterval(() => {
    if (!lastUpdate) return;
    const secs = Math.round((Date.now() - lastUpdate) / 1000);
    setText('last-update', secs < 2 ? 'updated just now' : `updated ${secs}s ago`);
}, 1000);

