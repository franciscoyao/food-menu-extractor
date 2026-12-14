"""Local interactive Web Dashboard for multi-platform food menu extraction.

Supports Uber Eats, Bolt Food, and Glovo restaurant URLs.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# Multi-platform router — handles Uber Eats, Bolt Food, Glovo
from food_extractor.router import fetch_menu, fetch_via_cdp, detect_platform, platform_label, PLATFORMS

from .exporter import (
    build_csv_files_map,
    build_tsv,
    build_xlsx_bytes,
    build_zip_bytes,
    safe_stem,
)
from .models import MENU_COLUMNS, SIDE_COLUMNS, STRUCTURE_COLUMNS
from .parser import assemble_full_dataset
from .storage import ScrapeStorage

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Food Menu Extractor — Uber Eats, Bolt Food &amp; Glovo</title>
<style>
  :root {
    --bg: #0b1120;
    --panel: #111827;
    --panel-2: #1a2334;
    --border: #273248;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #06c167;
    --accent-hover: #05a859;
    --blue: #3b82f6;
    --amber: #f59e0b;
    --red: #ef4444;
    --radius: 12px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.45;
  }
  .layout {
    display: grid;
    grid-template-columns: 280px 1fr;
    min-height: 100vh;
  }
  @media (max-width: 960px) {
    .layout { grid-template-columns: 1fr; }
    .sidebar { border-right: none; border-bottom: 1px solid var(--border); }
  }
  .sidebar {
    background: var(--panel);
    border-right: 1px solid var(--border);
    padding: 20px 16px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    font-weight: 700;
    font-size: 16px;
    letter-spacing: -0.01em;
  }
  .brand-badge {
    width: 32px;
    height: 32px;
    border-radius: 9px;
    background: linear-gradient(135deg, #06c167, #059669);
    display: grid;
    place-items: center;
    color: #052e16;
    font-weight: 900;
    font-size: 15px;
  }
  .sidebar-title {
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--muted);
    margin-top: 8px;
  }
  .history-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    overflow-y: auto;
    max-height: calc(100vh - 150px);
  }
  .hist-item {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    cursor: pointer;
    transition: border-color .15s, transform .1s;
    position: relative;
  }
  .hist-item:hover, .hist-item.active {
    border-color: var(--accent);
  }
  .hist-name {
    font-weight: 600;
    font-size: 13px;
    padding-right: 20px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hist-meta {
    font-size: 11px;
    color: var(--muted);
    margin-top: 3px;
  }
  .hist-del {
    position: absolute;
    top: 8px;
    right: 8px;
    background: transparent;
    border: none;
    color: var(--muted);
    cursor: pointer;
    font-size: 14px;
    line-height: 1;
  }
  .hist-del:hover { color: var(--red); }

  .main {
    padding: 24px 28px 48px;
    max-width: 1440px;
    width: 100%;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 20px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px;
  }
  h1 {
    margin: 0 0 6px;
    font-size: 21px;
    font-weight: 700;
  }
  .subtitle {
    margin: 0 0 16px;
    color: var(--muted);
    font-size: 13px;
  }
  .url-row {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
  }
  input[type="text"], select {
    background: var(--panel-2);
    border: 1px solid var(--border);
    color: var(--text);
    border-radius: 9px;
    padding: 10px 13px;
    font-size: 14px;
    outline: none;
  }
  input[type="text"]:focus, select:focus {
    border-color: var(--accent);
  }
  .url-input {
    flex: 1;
    min-width: 280px;
  }
  .btn {
    border: none;
    border-radius: 9px;
    padding: 10px 16px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: opacity .15s, background .15s;
  }
  .btn:disabled { opacity: .5; cursor: not-allowed; }
  .btn-primary {
    background: var(--accent);
    color: #052e16;
  }
  .btn-primary:hover:not(:disabled) { background: var(--accent-hover); }
  .btn-secondary {
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
  }
  .btn-secondary:hover:not(:disabled) { border-color: var(--muted); }
  .btn-blue {
    background: var(--blue);
    color: #fff;
  }

  .options-row {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 10px;
    margin-top: 12px;
  }
  .field label {
    display: block;
    font-size: 11px;
    color: var(--muted);
    margin-bottom: 4px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .field select, .field input { width: 100%; padding: 8px 10px; font-size: 13px; }

  .progress-wrap {
    margin-top: 16px;
    display: none;
  }
  .progress-wrap.show { display: block; }
  .progress-bar-bg {
    height: 8px;
    background: var(--panel-2);
    border-radius: 99px;
    overflow: hidden;
  }
  .progress-bar-fill {
    height: 100%;
    width: 0%;
    background: linear-gradient(90deg, var(--accent), var(--blue));
    transition: width .25s ease;
  }
  .progress-msg {
    font-size: 13px;
    color: var(--muted);
    margin-top: 8px;
    display: flex;
    justify-content: space-between;
  }
  .error-box {
    margin-top: 12px;
    padding: 12px 14px;
    border-radius: 9px;
    background: rgba(239, 68, 68, 0.12);
    border: 1px solid rgba(239, 68, 68, 0.45);
    color: #fecaca;
    font-size: 13px;
    display: none;
  }
  .error-box.show { display: block; }

  .store-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    flex-wrap: wrap;
    gap: 16px;
  }
  .store-title {
    font-size: 22px;
    font-weight: 700;
    margin: 0;
  }
  .store-sub {
    color: var(--muted);
    font-size: 13px;
    margin-top: 4px;
  }
  .stats-row {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    margin-top: 14px;
  }
  .stat-pill {
    background: var(--panel-2);
    border: 1px solid var(--border);
    padding: 7px 12px;
    border-radius: 9px;
    font-size: 12px;
  }
  .stat-pill strong { color: var(--accent); font-size: 14px; margin-right: 4px; }
  .export-bar {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }

  .tabs {
    display: flex;
    gap: 6px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 10px;
    margin-bottom: 14px;
    flex-wrap: wrap;
  }
  .tab {
    background: transparent;
    border: 1px solid transparent;
    color: var(--muted);
    padding: 7px 13px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
  }
  .tab.active {
    background: var(--panel-2);
    border-color: var(--border);
    color: var(--text);
  }

  .filter-bar {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 12px;
    align-items: center;
  }
  .filter-bar input[type="text"] { min-width: 220px; flex: 1; padding: 8px 12px; font-size: 13px; }
  .filter-bar select { padding: 8px 10px; font-size: 13px; }
  .chk-label {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    color: var(--muted);
    cursor: pointer;
  }

  .split-view {
    display: grid;
    grid-template-columns: 1fr;
    gap: 16px;
  }
  .split-view.has-drawer {
    grid-template-columns: 1fr 380px;
  }
  @media (max-width: 1120px) {
    .split-view.has-drawer { grid-template-columns: 1fr; }
  }
  .table-wrap {
    overflow: auto;
    max-height: 62vh;
    border: 1px solid var(--border);
    border-radius: 10px;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  th, td {
    padding: 9px 11px;
    text-align: left;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  th {
    position: sticky;
    top: 0;
    background: #162033;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
    z-index: 2;
  }
  tr.clickable:hover { background: rgba(59, 130, 246, 0.09); cursor: pointer; }
  tr.selected { background: rgba(6, 193, 103, 0.12); }

  .badge {
    display: inline-block;
    padding: 2px 7px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 600;
  }
  .badge-green { background: rgba(6, 193, 103, 0.16); color: #34d399; }
  .badge-amber { background: rgba(245, 158, 11, 0.16); color: #fbbf24; }
  .badge-red { background: rgba(239, 68, 68, 0.16); color: #f87171; }
  .badge-blue { background: rgba(59, 130, 246, 0.18); color: #93c5fd; }

  .drawer {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
    max-height: 62vh;
    overflow-y: auto;
  }
  .drawer-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 10px;
    margin-bottom: 10px;
  }
  .drawer img {
    width: 100%;
    max-height: 170px;
    object-fit: cover;
    border-radius: 8px;
    margin-bottom: 10px;
  }
  .mod-group {
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
    margin-top: 10px;
    background: var(--panel);
  }
  .mod-group-title {
    font-weight: 600;
    font-size: 13px;
    display: flex;
    justify-content: space-between;
    gap: 8px;
  }
  .mod-opt {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    padding: 4px 0;
    border-top: 1px dashed rgba(148, 163, 184, 0.15);
    margin-top: 4px;
  }
  .nested-wrap {
    margin-left: 12px;
    padding-left: 8px;
    border-left: 2px solid var(--border);
  }
  .empty-state {
    text-align: center;
    padding: 48px 20px;
    color: var(--muted);
  }
  .toast {
    position: fixed;
    bottom: 20px;
    right: 20px;
    background: var(--accent);
    color: #052e16;
    font-weight: 700;
    padding: 10px 16px;
    border-radius: 9px;
    font-size: 13px;
    display: none;
    z-index: 99;
  }
  .toast.show { display: block; }
</style>
</head>
<body>
<div class="layout">
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-badge">🍽</div>
      <div>Food Menu Extractor</div>
    </div>
    <div style="font-size:12px;color:var(--muted);">
      Paste any <strong style="color:var(--accent)">Uber Eats</strong>, <strong style="color:#34d399">Bolt Food</strong>, or <strong style="color:#fbbf24">Glovo</strong> restaurant URL to extract its full menu, categories, items &amp; sides into Excel or CSV.
    </div>
    <div class="sidebar-title">Saved Restaurants</div>
    <div class="history-list" id="historyList">
      <div style="font-size:12px;color:var(--muted);">No scrapes yet.</div>
    </div>
  </aside>

  <main class="main">
    <section class="card">
      <h1>Extract Restaurant Menu &amp; Structure</h1>
      <p class="subtitle">Supports <strong>Uber Eats</strong>, <strong>Bolt Food</strong>, and <strong>Glovo</strong>. Captures all menus, categories, items, prices, descriptions, nutrition, and sides / customizations.</p>
      <div class="url-row">
        <input type="text" id="urlInput" class="url-input" placeholder="https://ubereats.com/… or food.bolt.eu/… or glovoapp.com/…" oninput="detectPlatformBadge()" />
        <span id="platformBadge" style="display:none;align-self:center;padding:5px 11px;border-radius:8px;font-size:12px;font-weight:700;"></span>
        <button class="btn btn-primary" id="extractBtn" onclick="startScrape()">Extract Full Menu</button>
      </div>
      <div class="options-row">
        <div class="field">
          <label>Browser Mode</label>
          <select id="modeSelect">
            <option value="headed" selected>Visible Browser (best if Uber asks security check)</option>
            <option value="headless">Headless (fastest after first session)</option>
            <option value="cdp">Attach to Open Chrome (--remote-debugging-port=9222)</option>
          </select>
        </div>
        <div class="field">
          <label>Sides &amp; Customizations</label>
          <select id="sidesSelect">
            <option value="auto" selected>Auto (all customizable items)</option>
            <option value="all">All items (also pulls extra nutrition/details)</option>
            <option value="none">Skip sides (fastest overview)</option>
          </select>
        </div>
        <div class="field">
          <label>Delivery Address (Optional)</label>
          <input type="text" id="addressInput" placeholder="e.g. San Francisco, CA" />
        </div>
      </div>

      <div class="progress-wrap" id="progressWrap">
        <div class="progress-bar-bg"><div class="progress-bar-fill" id="progressFill"></div></div>
        <div class="progress-msg">
          <span id="progressText">Starting...</span>
          <span id="progressPct">0%</span>
        </div>
      </div>
      <div class="error-box" id="errorBox"></div>
    </section>

    <section class="card" id="resultCard" style="display:none;">
      <div class="store-header">
        <div>
          <h2 class="store-title" id="storeTitle">Restaurant</h2>
          <div class="store-sub" id="storeMeta"></div>
        </div>
        <div class="export-bar">
          <button class="btn btn-primary" onclick="downloadExport('xlsx')">Download Excel (.xlsx)</button>
          <button class="btn btn-blue" onclick="downloadExport('zip')">Download All (.zip)</button>
          <button class="btn btn-secondary" onclick="downloadExport('csv')">Menu CSV</button>
          <button class="btn btn-secondary" onclick="downloadExport('sides.csv')">Sides CSV</button>
          <button class="btn btn-secondary" onclick="copyCurrentTable()">Copy Table (Sheets/Excel)</button>
        </div>
      </div>

      <div class="stats-row" id="statsRow"></div>

      <div class="tabs" style="margin-top:18px;">
        <button class="tab active" data-tab="menu" onclick="switchTab('menu')">Menu Items</button>
        <button class="tab" data-tab="sides" onclick="switchTab('sides')">Sides &amp; Customizations</button>
        <button class="tab" data-tab="structure" onclick="switchTab('structure')">Menu Structure</button>
        <button class="tab" data-tab="categories" onclick="switchTab('categories')">Categories &amp; Menus</button>
        <button class="tab" data-tab="info" onclick="switchTab('info')">Restaurant Info</button>
      </div>

      <div class="filter-bar" id="filterBar">
        <input type="text" id="searchInput" placeholder="Search dishes, descriptions, sides..." oninput="renderActiveTab()" />
        <select id="menuFilter" onchange="renderActiveTab()"><option value="">All Menus</option></select>
        <select id="catFilter" onchange="renderActiveTab()"><option value="">All Categories</option></select>
        <label class="chk-label"><input type="checkbox" id="onlyCustChk" onchange="renderActiveTab()" /> Only with sides</label>
        <label class="chk-label"><input type="checkbox" id="hideSoldOutChk" onchange="renderActiveTab()" /> Hide sold out</label>
      </div>

      <div class="split-view" id="splitView">
        <div class="table-wrap" id="tableWrap"></div>
        <div class="drawer" id="itemDrawer" style="display:none;"></div>
      </div>
    </section>

    <section class="card empty-state" id="emptyCard">
      <div style="font-size:16px;font-weight:600;color:var(--text);margin-bottom:6px;">Ready to Extract</div>
      <div>Paste an Uber Eats store URL above or select a previously extracted restaurant on the left.</div>
    </section>
  </main>
</div>
<div class="toast" id="toast"></div>

<script>
let currentJobResult = null;
let currentTab = 'menu';
let selectedItemId = null;

const PLATFORM_STYLES = {
  ubereats: { label: 'Uber Eats', bg: '#06c167', color: '#052e16' },
  bolt:     { label: 'Bolt Food', bg: '#34d399', color: '#052e16' },
  glovo:    { label: 'Glovo',     bg: '#fbbf24', color: '#1a1a00' },
};

function detectPlatformFromUrl(url) {
  if (!url) return null;
  const h = url.replace(/^https?:\/\/(www\.)?/, '').toLowerCase();
  if (h.startsWith('ubereats.com')) return 'ubereats';
  if (h.startsWith('food.bolt.eu') || h.startsWith('bolt.food') || h.startsWith('bolt.eu')) return 'bolt';
  if (h.startsWith('glovoapp.com') || h.startsWith('glovo.com')) return 'glovo';
  if (h.includes('ubereats')) return 'ubereats';
  if (h.includes('bolt') && (h.includes('food') || h.includes('bolt.eu'))) return 'bolt';
  if (h.includes('glovo')) return 'glovo';
  return null;
}

function detectPlatformBadge() {
  const url = document.getElementById('urlInput').value.trim();
  const badge = document.getElementById('platformBadge');
  const p = detectPlatformFromUrl(url);
  if (!p || !url) {
    badge.style.display = 'none';
    return;
  }
  const style = PLATFORM_STYLES[p];
  badge.textContent = style.label;
  badge.style.background = style.bg;
  badge.style.color = style.color;
  badge.style.display = 'inline-block';
}


function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2600);
}

async function loadHistory() {
  const res = await fetch('/api/history');
  const list = await res.json();
  const el = document.getElementById('historyList');
  if (!list.length) {
    el.innerHTML = '<div style="font-size:12px;color:var(--muted);">No scrapes yet.</div>';
    return;
  }
  el.innerHTML = list.map(h => `
    <div class="hist-item ${currentJobResult && currentJobResult.entry.id === h.id ? 'active' : ''}" onclick="loadResult('${esc(h.id)}')">
      <button class="hist-del" title="Remove" onclick="event.stopPropagation(); deleteHistory('${esc(h.id)}')">&times;</button>
      <div class="hist-name">${esc(h.restaurant_name)}${h.platform ? ` <span style="font-size:10px;padding:1px 5px;border-radius:4px;background:${(PLATFORM_STYLES[h.platform]||{}).bg||'#334155'};color:${(PLATFORM_STYLES[h.platform]||{}).color||'#fff'}">${esc((PLATFORM_STYLES[h.platform]||{}).label||h.platform)}</span>` : ''}</div>
      <div class="hist-meta">${h.item_count} items &middot; ${h.side_count} options</div>
      <div class="hist-meta">${esc(h.created_at)}</div>
    </div>
  `).join('');
}

async function deleteHistory(id) {
  await fetch(`/api/result/${encodeURIComponent(id)}`, { method: 'DELETE' });
  if (currentJobResult && currentJobResult.entry.id === id) {
    currentJobResult = null;
    document.getElementById('resultCard').style.display = 'none';
    document.getElementById('emptyCard').style.display = 'block';
  }
  loadHistory();
}

async function loadResult(id) {
  const res = await fetch(`/api/result/${encodeURIComponent(id)}`);
  if (!res.ok) return;
  const data = await res.json();
  currentJobResult = data;
  selectedItemId = null;
  document.getElementById('itemDrawer').style.display = 'none';
  document.getElementById('splitView').classList.remove('has-drawer');
  renderDataset();
  loadHistory();
}

async function startScrape() {
  const url = document.getElementById('urlInput').value.trim();
  if (!url) {
    showError('Please paste an Uber Eats restaurant URL.');
    return;
  }
  hideError();
  document.getElementById('extractBtn').disabled = true;
  const pw = document.getElementById('progressWrap');
  pw.classList.add('show');
  updateProgress(3, 'Submitting extraction job...');

  const body = {
    url,
    mode: document.getElementById('modeSelect').value,
    sides_mode: document.getElementById('sidesSelect').value,
    address: document.getElementById('addressInput').value.trim(),
  };

  try {
    const res = await fetch('/api/scrape', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Failed to start job');
    pollJob(data.job_id);
  } catch (e) {
    showError(e.message);
    document.getElementById('extractBtn').disabled = false;
  }
}

function pollJob(jobId) {
  const timer = setInterval(async () => {
    try {
      const res = await fetch(`/api/job/${encodeURIComponent(jobId)}`);
      const job = await res.json();
      updateProgress(job.pct || 0, job.message || 'Working...');
      if (job.status === 'done') {
        clearInterval(timer);
        document.getElementById('extractBtn').disabled = false;
        await loadResult(job.result_id);
      } else if (job.status === 'error') {
        clearInterval(timer);
        document.getElementById('extractBtn').disabled = false;
        showError(job.error || 'Extraction failed.');
      }
    } catch (e) {
      clearInterval(timer);
      document.getElementById('extractBtn').disabled = false;
      showError('Lost connection to local server.');
    }
  }, 700);
}

function updateProgress(pct, msg) {
  document.getElementById('progressFill').style.width = `${pct}%`;
  document.getElementById('progressPct').textContent = `${pct}%`;
  document.getElementById('progressText').textContent = msg;
}
function showError(msg) {
  const b = document.getElementById('errorBox');
  b.textContent = msg;
  b.classList.add('show');
}
function hideError() {
  document.getElementById('errorBox').classList.remove('show');
}

function renderDataset() {
  const ds = currentJobResult.dataset;
  const info = ds.store_info || {};
  document.getElementById('emptyCard').style.display = 'none';
  document.getElementById('resultCard').style.display = 'block';

  document.getElementById('storeTitle').textContent = info['Restaurant Name'] || ds.restaurant_name || 'Restaurant';
  const metaParts = [
    info['Rating'] ? `★ ${info['Rating']} (${info['Review Count'] || '0'} reviews)` : '',
    info['Cuisines / Categories'],
    info['Full Address'],
    info['Price Range'],
  ].filter(Boolean);
  document.getElementById('storeMeta').textContent = metaParts.join('  •  ');

  const menus = [...new Set((ds.menu_rows || []).map(r => r.Menu).filter(Boolean))];
  const cats = [...new Set((ds.menu_rows || []).map(r => r.Category).filter(Boolean))];

  document.getElementById('statsRow').innerHTML = `
    <div class="stat-pill"><strong>${menus.length}</strong>Menus</div>
    <div class="stat-pill"><strong>${cats.length}</strong>Categories</div>
    <div class="stat-pill"><strong>${(ds.menu_rows || []).length}</strong>Menu Items</div>
    <div class="stat-pill"><strong>${(ds.side_rows || []).length}</strong>Sides &amp; Options</div>
    <div class="stat-pill">Source: <strong>${esc(info['Extraction Source'] || 'api')}</strong></div>
  `;

  const mf = document.getElementById('menuFilter');
  mf.innerHTML = '<option value="">All Menus</option>' + menus.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
  const cf = document.getElementById('catFilter');
  cf.innerHTML = '<option value="">All Categories</option>' + cats.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');

  renderActiveTab();
}

function switchTab(tab) {
  currentTab = tab;
  document.querySelectorAll('.tab').forEach(el => el.classList.toggle('active', el.dataset.tab === tab));
  const showFilters = (tab === 'menu' || tab === 'sides' || tab === 'structure');
  document.getElementById('filterBar').style.display = showFilters ? 'flex' : 'none';
  if (tab !== 'menu') {
    document.getElementById('itemDrawer').style.display = 'none';
    document.getElementById('splitView').classList.remove('has-drawer');
  }
  renderActiveTab();
}

function filteredRows(rows) {
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const menu = document.getElementById('menuFilter').value;
  const cat = document.getElementById('catFilter').value;
  const onlyCust = document.getElementById('onlyCustChk').checked;
  const hideSold = document.getElementById('hideSoldOutChk').checked;
  return (rows || []).filter(r => {
    if (menu && r.Menu !== menu) return false;
    if (cat && r.Category !== cat) return false;
    if (onlyCust && r['Has Customizations'] !== 'Yes' && !r['Modifier Group']) return false;
    if (hideSold && (r['Sold Out'] === 'Yes' || r['Option Sold Out'] === 'Yes')) return false;
    if (q) {
      const hay = Object.values(r).join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderActiveTab() {
  if (!currentJobResult) return;
  const ds = currentJobResult.dataset;
  const wrap = document.getElementById('tableWrap');

  if (currentTab === 'menu') {
    const rows = filteredRows(ds.menu_rows);
    wrap.innerHTML = `<table>
      <thead><tr>
        <th>Menu</th><th>Category</th><th>Item</th><th>Price</th><th>Calories</th><th>Sides / Customizations</th><th>Status</th>
      </tr></thead>
      <tbody>
        ${rows.map((r, idx) => {
          const key = r['Item ID'] || `${r.Menu}|${r.Category}|${r.Item}`;
          const status = r['Sold Out'] === 'Yes'
            ? '<span class="badge badge-red">Sold Out</span>'
            : '<span class="badge badge-green">Available</span>';
          const custBadge = r['Has Customizations'] === 'Yes'
            ? `<span class="badge badge-blue">${r['Modifier Groups Count'] || ''} groups</span> `
            : '';
          return `<tr class="clickable ${selectedItemId === key ? 'selected' : ''}" onclick="openItemDrawer('${esc(key)}')">
            <td>${esc(r.Menu)}</td>
            <td>${esc(r.Category)}${r.Subsection ? `<div style="font-size:11px;color:var(--muted)">${esc(r.Subsection)}</div>` : ''}</td>
            <td><strong>${esc(r.Item)}</strong><div style="font-size:11px;color:var(--muted)">${esc(r.Description)}</div></td>
            <td style="white-space:nowrap">${esc(r.Currency)} ${esc(r.Price)}</td>
            <td>${esc(r.Calories)}</td>
            <td style="max-width:340px;font-size:12px;">${custBadge}${esc((r['Sides & Customizations Summary'] || '').slice(0, 140))}${(r['Sides & Customizations Summary'] || '').length > 140 ? '...' : ''}</td>
            <td>${status}</td>
          </tr>`;
        }).join('')}
      </tbody>
    </table>`;
  } else if (currentTab === 'sides') {
    const rows = filteredRows(ds.side_rows);
    wrap.innerHTML = `<table>
      <thead><tr>
        <th>Item</th><th>Modifier Group</th><th>Required</th><th>Min/Max</th><th>Option</th><th>Option Price</th><th>Parent</th><th>Status</th>
      </tr></thead>
      <tbody>
        ${rows.map(r => `<tr>
          <td><strong>${esc(r.Item)}</strong><div style="font-size:11px;color:var(--muted)">${esc(r.Category)}</div></td>
          <td>${esc(r['Modifier Group'])}</td>
          <td>${r.Required === 'Yes' ? '<span class="badge badge-amber">Required</span>' : '<span class="badge badge-blue">Optional</span>'}</td>
          <td>${esc(r['Min Selections'] || '0')} / ${esc(r['Max Selections'] || '∞')}</td>
          <td><strong>${esc(r.Option)}</strong></td>
          <td style="white-space:nowrap">${r['Option Price'] ? `+${esc(r.Currency)} ${esc(r['Option Price'])}` : 'Included'}</td>
          <td style="font-size:11px;color:var(--muted)">${r['Parent Option'] ? `${esc(r['Parent Group'])} -> ${esc(r['Parent Option'])}` : ''}</td>
          <td>${r['Option Sold Out'] === 'Yes' ? '<span class="badge badge-red">Sold Out</span>' : '<span class="badge badge-green">In Stock</span>'}</td>
        </tr>`).join('')}
      </tbody>
    </table>`;
  } else if (currentTab === 'structure') {
    const rows = filteredRows(ds.structure_rows);
    wrap.innerHTML = `<table>
      <thead><tr>
        <th>Level</th><th>Menu</th><th>Category</th><th>Item</th><th>Modifier Group</th><th>Option</th><th>Rule</th><th>Price</th>
      </tr></thead>
      <tbody>
        ${rows.map(r => `<tr>
          <td><span class="badge ${r.Level.includes('Menu') ? 'badge-blue' : r.Level.includes('Category') ? 'badge-amber' : 'badge-green'}">${esc(r.Level)}</span></td>
          <td>${esc(r.Menu)}</td>
          <td>${esc(r.Category)}</td>
          <td><strong>${esc(r.Item)}</strong></td>
          <td>${esc(r['Modifier Group'])}</td>
          <td>${esc(r.Option)}</td>
          <td style="font-size:12px;color:var(--muted)">${esc(r['Required / Rule'])}</td>
          <td style="white-space:nowrap">${esc(r.Currency)} ${esc(r.Price)}</td>
        </tr>`).join('')}
      </tbody>
    </table>`;
  } else if (currentTab === 'categories') {
    const rows = ds.category_rows || [];
    wrap.innerHTML = `<table>
      <thead><tr><th>Menu</th><th>Category</th><th>Items</th><th>Customizable</th><th>Min Price</th><th>Max Price</th><th>Avg Price</th></tr></thead>
      <tbody>
        ${rows.map(r => `<tr>
          <td>${esc(r.Menu)}</td>
          <td><strong>${esc(r.Category)}</strong></td>
          <td>${r['Item Count']}</td>
          <td>${r['Customizable Items']}</td>
          <td>${esc(r.Currency)} ${esc(r['Min Price'])}</td>
          <td>${esc(r.Currency)} ${esc(r['Max Price'])}</td>
          <td>${esc(r.Currency)} ${esc(r['Avg Price'])}</td>
        </tr>`).join('')}
      </tbody>
    </table>`;
  } else if (currentTab === 'info') {
    const info = ds.store_info || {};
    wrap.innerHTML = `<table>
      <thead><tr><th>Field</th><th>Value</th></tr></thead>
      <tbody>
        ${Object.entries(info).map(([k, v]) => `<tr><td style="width:240px;color:var(--muted)"><strong>${esc(k)}</strong></td><td>${esc(v)}</td></tr>`).join('')}
      </tbody>
    </table>`;
  }
}

function renderGroupsHtml(groups) {
  return (groups || []).map(g => `
    <div class="mod-group">
      <div class="mod-group-title">
        <span>${esc(g.title)}</span>
        <span class="badge ${g.required ? 'badge-amber' : 'badge-blue'}">
          ${g.required ? 'Required' : 'Optional'} (${g.min ?? 0}..${g.max ?? '∞'})
        </span>
      </div>
      ${(g.options || []).map(o => `
        <div class="mod-opt">
          <span>${esc(o.title)} ${o.sold_out ? '<span class="badge badge-red">Sold Out</span>' : ''}</span>
          <span>${Number(o.price) > 0 ? `+${esc(o.currency)} ${esc(o.price)}` : 'Included'}</span>
        </div>
        ${o.children && o.children.length ? `<div class="nested-wrap">${renderGroupsHtml(o.children)}</div>` : ''}
      `).join('')}
    </div>
  `).join('');
}

function openItemDrawer(key) {
  if (!currentJobResult) return;
  selectedItemId = key;
  const ds = currentJobResult.dataset;
  const item = (ds.menu_rows || []).find(r => (r['Item ID'] || `${r.Menu}|${r.Category}|${r.Item}`) === key);
  if (!item) return;

  const tree = (ds.item_trees || {})[key] || [];
  const drawer = document.getElementById('itemDrawer');
  drawer.style.display = 'block';
  document.getElementById('splitView').classList.add('has-drawer');

  drawer.innerHTML = `
    <div class="drawer-head">
      <div>
        <div style="font-size:11px;color:var(--muted)">${esc(item.Menu)} &bull; ${esc(item.Category)}</div>
        <h3 style="margin:2px 0 4px;font-size:17px;">${esc(item.Item)}</h3>
      </div>
      <button class="btn btn-secondary" style="padding:4px 9px;" onclick="closeDrawer()">&times;</button>
    </div>
    ${item['Image URL'] ? `<img src="${esc(item['Image URL'])}" alt="${esc(item.Item)}" />` : ''}
    <div style="font-size:15px;font-weight:700;color:var(--accent);margin-bottom:6px;">
      ${esc(item.Currency)} ${esc(item.Price)}
      ${item.Calories ? `<span style="font-size:12px;color:var(--muted);font-weight:400;margin-left:8px;">${esc(item.Calories)}</span>` : ''}
    </div>
    ${item.Description ? `<p style="font-size:13px;color:var(--muted);margin:0 0 10px;">${esc(item.Description)}</p>` : ''}
    ${item['Dietary / Tags'] ? `<div style="margin-bottom:10px;"><span class="badge badge-green">${esc(item['Dietary / Tags'])}</span></div>` : ''}
    <div style="font-size:12px;font-weight:700;text-transform:uppercase;color:var(--muted);margin-top:12px;">
      Sides &amp; Customizations (${tree.length} group${tree.length === 1 ? '' : 's'})
    </div>
    ${tree.length ? renderGroupsHtml(tree) : '<div style="font-size:12px;color:var(--muted);margin-top:6px;">No modifiers / customizations on this item.</div>'}
  `;
  renderActiveTab();
}

function closeDrawer() {
  selectedItemId = null;
  document.getElementById('itemDrawer').style.display = 'none';
  document.getElementById('splitView').classList.remove('has-drawer');
  renderActiveTab();
}

function downloadExport(kind) {
  if (!currentJobResult) return;
  const id = currentJobResult.entry.id;
  window.location.href = `/api/export/${encodeURIComponent(id)}/${kind}`;
}

async function copyCurrentTable() {
  if (!currentJobResult) return;
  const id = currentJobResult.entry.id;
  const res = await fetch(`/api/export/${encodeURIComponent(id)}/tsv?tab=${encodeURIComponent(currentTab)}`);
  const tsv = await res.text();
  await navigator.clipboard.writeText(tsv);
  showToast('Copied table! Paste directly into Excel or Google Sheets.');
}

loadHistory();
</script>
</body>
</html>
"""


class WebExtractorServer:
    """Thread-safe job manager + HTTP request handler state."""

    def __init__(self, storage: ScrapeStorage | None = None):
        self.storage = storage or ScrapeStorage()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    def start_scrape_job(
        self,
        url: str,
        mode: str = "headed",
        sides_mode: str = "auto",
        address: str = "",
        cdp_url: str = "http://localhost:9222",
    ) -> str:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        job_id = uuid.uuid4().hex[:10]
        with self.lock:
            self.jobs[job_id] = {
                "id": job_id,
                "status": "running",
                "stage": "queued",
                "message": "Starting...",
                "pct": 2,
                "error": None,
                "result_id": None,
            }

        def on_progress(stage: str, msg: str, pct: int) -> None:
            with self.lock:
                if job_id in self.jobs:
                    self.jobs[job_id].update({"stage": stage, "message": msg, "pct": pct})

        def runner() -> None:
            try:
                if mode == "cdp":
                    dataset, raw = fetch_via_cdp(
                        cdp_url=cdp_url,
                        url=url,
                        sides_mode=sides_mode,
                        address=address,
                        on_progress=on_progress,
                    )
                else:
                    dataset, raw = fetch_menu(
                        url=url,
                        headed=(mode == "headed"),
                        sides_mode=sides_mode,
                        address=address,
                        on_progress=on_progress,
                    )

                if not dataset.get("menu_rows"):
                    platform = detect_platform(url)
                    raise RuntimeError(
                        "No menu items were found. "
                        + ("If the site showed a security check, try Visible Browser mode." if platform == "ubereats"
                           else "Try Visible Browser mode or check the URL is a restaurant page.")
                    )

                entry = self.storage.save_result(url=url, dataset=dataset, raw_snapshot=raw)
                with self.lock:
                    self.jobs[job_id].update({
                        "status": "done",
                        "stage": "done",
                        "message": f"Extracted {entry['item_count']} items & {entry['side_count']} options.",
                        "pct": 100,
                        "result_id": entry["id"],
                    })
            except Exception as exc:
                with self.lock:
                    self.jobs[job_id].update({
                        "status": "error",
                        "stage": "error",
                        "message": str(exc),
                        "error": str(exc),
                    })

        threading.Thread(target=runner, daemon=True).start()
        return job_id


def make_handler(server_state: WebExtractorServer):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, obj: Any, status: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(
            self,
            data: bytes,
            content_type: str,
            filename: str | None = None,
            status: int = 200,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/":
                self._send_bytes(HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
                return

            if path == "/api/history":
                self._send_json(server_state.storage.list_history())
                return

            if path.startswith("/api/job/"):
                job_id = path.split("/api/job/", 1)[1]
                with server_state.lock:
                    job = server_state.jobs.get(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, 404)
                else:
                    self._send_json(job)
                return

            if path.startswith("/api/result/"):
                res_id = path.split("/api/result/", 1)[1]
                loaded = server_state.storage.load_dataset(res_id)
                if not loaded:
                    self._send_json({"error": "Result not found"}, 404)
                    return
                entry, dataset = loaded
                self._send_json({"entry": entry, "dataset": dataset})
                return

            if path.startswith("/api/export/"):
                rest = path.split("/api/export/", 1)[1]
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self._send_json({"error": "Invalid export path"}, 400)
                    return
                res_id, kind = parts
                loaded = server_state.storage.load_dataset(res_id)
                if not loaded:
                    self._send_json({"error": "Result not found"}, 404)
                    return
                entry, dataset = loaded
                stem = entry.get("stem") or safe_stem(dataset.get("restaurant_name", "menu"))

                if kind == "xlsx":
                    xb = build_xlsx_bytes(dataset)
                    if xb is None:
                        self._send_json({"error": "openpyxl not installed"}, 500)
                        return
                    self._send_bytes(
                        xb,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename=f"{stem}.xlsx",
                    )
                    return
                if kind == "zip":
                    zb = build_zip_bytes(dataset, stem)
                    self._send_bytes(zb, "application/zip", filename=f"{stem}_all_files.zip")
                    return
                if kind == "csv":
                    csv_map = build_csv_files_map(dataset, stem, include_extra_csvs=False)
                    content = next(iter(csv_map.values())).encode("utf-8")
                    self._send_bytes(content, "text/csv; charset=utf-8", filename=f"{stem}.csv")
                    return
                if kind in ("sides.csv", "structure.csv", "categories.csv", "restaurant.csv"):
                    csv_map = build_csv_files_map(dataset, stem, include_extra_csvs=True)
                    fname = f"{stem}_{kind}"
                    content = csv_map.get(fname, "").encode("utf-8")
                    self._send_bytes(content, "text/csv; charset=utf-8", filename=fname)
                    return
                if kind == "tsv":
                    tab = (qs.get("tab") or ["menu"])[0]
                    if tab == "sides":
                        tsv = build_tsv(dataset.get("side_rows", []), SIDE_COLUMNS)
                    elif tab == "structure":
                        tsv = build_tsv(dataset.get("structure_rows", []), STRUCTURE_COLUMNS)
                    else:
                        tsv = build_tsv(dataset.get("menu_rows", []), MENU_COLUMNS)
                    self._send_bytes(tsv.encode("utf-8"), "text/plain; charset=utf-8")
                    return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if self.path == "/api/scrape":
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                url = (body.get("url") or "").strip()
                if not url:
                    self._send_json({"error": "URL is required"}, 400)
                    return
                job_id = server_state.start_scrape_job(
                    url=url,
                    mode=body.get("mode", "headed"),
                    sides_mode=body.get("sides_mode", "auto"),
                    address=body.get("address", ""),
                    cdp_url=body.get("cdp_url", "http://localhost:9222"),
                )
                self._send_json({"job_id": job_id}, 202)
                return

            if self.path == "/api/import-json":
                length = int(self.headers.get("Content-Length", "0"))
                raw = json.loads(self.rfile.read(length) or b"{}")
                if isinstance(raw, dict) and "store_payloads" in raw:
                    ds = assemble_full_dataset(
                        raw.get("store_payloads") or [],
                        raw.get("item_details") or {},
                        source_url=raw.get("url", ""),
                        source=raw.get("source", "json"),
                    )
                else:
                    ds = assemble_full_dataset([raw], {}, source="json")
                entry = server_state.storage.save_result(raw.get("url", ""), ds, raw)
                self._send_json({"entry": entry})
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            if self.path.startswith("/api/result/"):
                res_id = self.path.split("/api/result/", 1)[1]
                ok = server_state.storage.delete_job(res_id)
                self._send_json({"deleted": ok})
                return
            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def run_web_ui(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    state = WebExtractorServer()
    httpd = ThreadingHTTPServer((host, port), make_handler(state))
    url = f"http://{host}:{port}"
    print(f"Food Menu Extractor Dashboard running at: {url}")
    print("Supports: Uber Eats · Bolt Food · Glovo")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        httpd.server_close()
