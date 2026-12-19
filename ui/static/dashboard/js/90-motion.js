/* Spec-034 fase 4: movimiento sin tocar la lógica de datos.
   - Los KPIs numéricos cuentan hasta su valor nuevo en vez de saltar.
   - Skeleton mientras un KPI muestra "-".
   - La sección que se abre entra con una animación.
   Todo respeta prefers-reduced-motion. */
const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function parseShown(text) {
    // "1,234" / "12.5k" / "$3.20" -> número + formato para volver a escribirlo
    const m = /^(\D*)([\d,.]+)([kKmM%]?)(.*)$/.exec((text || '').trim());
    if (!m) return null;
    const num = parseFloat(m[2].replace(/,/g, ''));
    if (Number.isNaN(num)) return null;
    const decimals = (m[2].split('.')[1] || '').length;
    return { prefix: m[1], num, suffix: m[3] + m[4], decimals, grouped: m[2].includes(',') };
}

function formatShown(p, value) {
    const s = p.grouped
        ? value.toLocaleString('en-US', { minimumFractionDigits: p.decimals, maximumFractionDigits: p.decimals })
        : value.toFixed(p.decimals);
    return `${p.prefix}${s}${p.suffix}`;
}

const lastShown = new WeakMap();
function animateValue(el) {
    const text = el.textContent;
    el.classList.toggle('is-loading', text.trim() === '-' || text.trim() === '');
    const prev = lastShown.get(el);
    lastShown.set(el, text);
    if (REDUCED_MOTION || !prev || prev === text) return;
    const from = parseShown(prev);
    const to = parseShown(text);
    if (!from || !to || from.prefix !== to.prefix || from.suffix !== to.suffix) return;
    el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump');
    const start = performance.now();
    const duration = 600;
    const step = (now) => {
        const k = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - k, 3);
        observer.disconnect();
        el.textContent = k < 1 ? formatShown(to, from.num + (to.num - from.num) * eased) : text;
        observeAll();
        if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
}

const observer = new MutationObserver((records) => {
    const seen = new Set();
    records.forEach((r) => {
        const el = r.target.nodeType === 1 ? r.target : r.target.parentElement;
        if (el && el.classList.contains('kpi-value') && !seen.has(el)) { seen.add(el); animateValue(el); }
    });
});
function observeAll() {
    document.querySelectorAll('.kpi-value').forEach((el) => observer.observe(el, { childList: true, characterData: true, subtree: true }));
}
document.querySelectorAll('.kpi-value').forEach((el) => { lastShown.set(el, el.textContent); el.classList.toggle('is-loading', el.textContent.trim() === '-'); });
observeAll();

/* animación de entrada al cambiar de sección (envuelve showPage sin cambiar lo que hace) */
const baseShowPage = showPage;
showPage = function (page) { // eslint-disable-line no-global-assign
    baseShowPage(page);
    const el = $(`page-${page}`);
    if (!el || REDUCED_MOTION) return;
    el.classList.remove('is-entering'); void el.offsetWidth; el.classList.add('is-entering');
};
