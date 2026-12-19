/* Dalet dashboard (Spec-025).
   Plain JavaScript, no framework and no chart library: the page polls /api/telemetry
   and redraws a few lists. Every value that comes from Discord users goes through esc(). */
'use strict';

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

/* ---------- auth (Spec-033) ----------
   The login lives on /login and the browser keeps a signed HttpOnly cookie, so this
   script never sees or stores the password. Old versions saved it in localStorage:
   wipe that copy so it does not stay on the machine. */
const OLD_KEY_STORAGE = 'dalet_dashboard_key';
try { localStorage.removeItem(OLD_KEY_STORAGE); } catch (e) { /* storage blocked */ }

/* fetch + the 401/503 handling every endpoint needs */
async function api(path) {
    const res = await fetch(path, { credentials: 'same-origin' });
    if (res.status === 401) {
        window.location.assign('/login');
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

