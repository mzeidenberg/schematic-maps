"""
map_site.py — turn a schematic_map.py SVG + feature list into a single-file,
self-contained interactive web page (pan/zoom, clickable places, info cards,
searchable list). No external scripts; only Google Fonts are loaded.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path


def _json_script(obj) -> str:
    # safe to embed inside <script type="application/json">
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def write_site(svg_path: Path, features: list[dict], meta: dict, html_path: Path) -> Path:
    svg = meta.get("web_svg") or svg_path.read_text(encoding="utf-8")
    svg = re.sub(r"^<\?xml[^>]*\?>\s*", "", svg)
    P = meta["palette"]
    cats = meta["categories"]
    css_vars = {
        "--paper": P["paper"], "--paper-dark": P["paper_dark"], "--ink": P["ink"], "--ink-soft": P["ink_soft"],
        "--ribbon": P["ribbon"], "--ribbon-dark": P["ribbon_dark"], "--ribbon-text": P["ribbon_text"],
        "--pill": P["pill"], "--shadow": P["shadow"], "--park": P["park"], "--plaza": P["plaza"],
        "--transit": P["transit"], "--retail": cats["retail"][1], "--dining": cats["dining"][1],
        "--civic": cats["civic"][1],
    }
    vars_css = ";".join(f"{k}:{v}" for k, v in css_vars.items())
    page = (TEMPLATE
            .replace("__VARS__", vars_css)
            .replace("__TITLE__", html.escape(meta["title"]))
            .replace("__TITLE_TEXT__", html.escape(meta["title"].title().replace(" - ", " · ")))
            .replace("__SVG__", svg)
            .replace("__FEATURES__", _json_script(features))
            .replace("__META__", _json_script({k: meta[k] for k in ("title", "width", "height", "map_rect",
                                                                     "palette", "categories")})))
    html_path.write_text(page, encoding="utf-8")
    return html_path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE_TEXT__ — Illustrated Map</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Jost:wght@500;700&family=Nunito+Sans:wght@600;700;800&display=swap" rel="stylesheet">
<style>
:root{__VARS__;--side:360px;--font:Futura,Jost,'Avenir Next','Century Gothic','Trebuchet MS',sans-serif;
  --font-s:'Avenir Next','Nunito Sans','Segoe UI','Trebuchet MS',sans-serif}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--paper);color:var(--ink);font-family:var(--font-s)}
body{display:flex;flex-direction:column;overflow:hidden}
header{display:flex;align-items:center;gap:14px;padding:10px 18px;background:var(--ribbon);color:var(--ribbon-text);
  border-bottom:3px solid var(--ink);box-shadow:0 2px 0 rgba(0,0,0,.08)}
header h1{margin:0;font:700 22px/1.1 var(--font);letter-spacing:.14em;text-transform:uppercase}
header p{margin:0;font-size:13px;opacity:.9}
main{flex:1;display:flex;min-height:0}
#viewport{position:relative;flex:1;overflow:hidden;background:var(--paper);touch-action:none;cursor:grab}
#viewport.dragging{cursor:grabbing}
#stage{position:absolute;left:0;top:0;transform-origin:0 0;will-change:transform}
#stage.anim{transition:transform .45s cubic-bezier(.2,.8,.2,1)}
#stage svg{display:block}
a.poi{cursor:pointer}
a.poi:hover,a.poi.hot{filter:drop-shadow(0 0 3px #fff) drop-shadow(0 0 6px var(--ribbon))}
a.poi.dim{opacity:.16;transition:opacity .2s}
a.pin circle{transform-box:fill-box;transform-origin:center;transform:scale(max(1,calc(.9 / var(--k,1))))}
a.pin:hover circle,a.pin.hot circle{transform:scale(calc(1.9 * max(1,calc(.9 / var(--k,1)))))}
.pulse{fill:none;stroke:var(--ribbon);stroke-width:4;animation:pulse 1.4s ease-out 2;transform-box:fill-box;transform-origin:center}
@keyframes pulse{from{opacity:1;transform:scale(.4)}to{opacity:0;transform:scale(2.2)}}
.zoom{position:absolute;right:14px;top:14px;display:flex;flex-direction:column;gap:6px;z-index:3}
.zoom button{width:38px;height:38px;border-radius:12px;border:2px solid var(--ink);background:var(--pill);color:var(--ink);
  font:700 20px/1 var(--font);cursor:pointer;box-shadow:2px 3px 0 rgba(0,0,0,.18)}
.zoom button:hover{background:var(--paper-dark)}
#tip{position:absolute;pointer-events:none;z-index:4;background:var(--ink);color:#fff;padding:5px 9px;border-radius:8px;
  font:700 12.5px/1.25 var(--font-s);white-space:nowrap;transform:translate(14px,14px);display:none}
#tip small{display:block;font-weight:600;opacity:.75}
#card{position:absolute;left:16px;bottom:16px;z-index:5;width:min(370px,calc(100% - 32px));max-height:calc(100% - 32px);overflow:auto;
  background:var(--pill);border:2.5px solid var(--ink);border-radius:18px;padding:16px 18px 14px;box-shadow:4px 5px 0 rgba(0,0,0,.2);cursor:auto}
#card[hidden]{display:none}
#card .close{position:absolute;right:10px;top:8px;border:0;background:none;font:700 22px/1 var(--font);color:var(--ink-soft);cursor:pointer}
#card .kind{display:inline-flex;align-items:center;gap:6px;font:800 11px/1 var(--font-s);letter-spacing:.08em;text-transform:uppercase;color:var(--ink-soft)}
#card .kind i{width:11px;height:11px;border-radius:50%;border:1.5px solid var(--ink);display:inline-block}
#card h2{margin:6px 28px 4px 0;font:700 21px/1.15 var(--font)}
#card .subtitle{margin:0 0 8px;font-style:italic;font-size:13.5px;color:var(--ink-soft)}
#card .summary{margin:8px 0 4px;font-size:14px;line-height:1.45}
#card .attrib{font-size:11.5px;color:var(--ink-soft)}
#card dl{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;margin:10px 0 4px;font-size:13.5px}
#card dt{font-weight:800;color:var(--ink-soft)}#card dd{margin:0;overflow-wrap:anywhere}
#card .links{display:flex;flex-wrap:wrap;gap:7px;margin-top:12px}
#card .links a{display:inline-flex;align-items:center;gap:5px;padding:7px 12px;border-radius:999px;border:2px solid var(--ink);
  color:var(--ink);background:var(--paper);text-decoration:none;font:800 13px/1 var(--font-s)}
#card .links a.primary{background:var(--ribbon);color:var(--ribbon-text)}
#card .links a:hover{filter:brightness(.95)}
#card .note{font-size:11.5px;color:var(--ink-soft);margin-top:6px}
nav#side{width:var(--side);display:flex;flex-direction:column;border-left:3px solid var(--ink);background:var(--paper);min-height:0}
#side .search{padding:14px 14px 8px}
#q{width:100%;padding:10px 14px;border-radius:999px;border:2px solid var(--ink);background:var(--pill);color:var(--ink);font:700 14px var(--font-s)}
#chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 10px}
#chips button{padding:6px 11px;border-radius:999px;border:2px solid var(--ink);background:var(--pill);color:var(--ink);
  font:800 12px/1 var(--font-s);cursor:pointer}
#chips button[aria-pressed=true]{background:var(--ink);color:var(--pill)}
#list{list-style:none;margin:0;padding:0 8px 8px;overflow:auto;flex:1}
#list h3{margin:12px 8px 4px;font:700 12px/1 var(--font);letter-spacing:.12em;text-transform:uppercase;color:var(--ink-soft)}
#list button{width:100%;display:flex;align-items:center;gap:10px;text-align:left;border:0;background:none;padding:7px 8px;border-radius:10px;
  color:var(--ink);cursor:pointer;font:inherit}
#list button:hover,#list button:focus-visible{background:var(--paper-dark);outline:none}
#list i{flex:none;width:13px;height:13px;border-radius:50%;border:1.5px solid var(--ink)}
#list b{display:block;font:700 14px/1.2 var(--font-s)}#list small{display:block;color:var(--ink-soft);font-size:12px}
#list .ext{margin-left:auto;font-size:12px;color:var(--ink-soft)}
#side footer{padding:10px 14px 12px;font-size:11.5px;line-height:1.4;color:var(--ink-soft);border-top:2px dashed var(--paper-dark)}
#side footer a{color:inherit}
@media (max-width:640px){#card{max-height:62%}}
@media (max-width:1100px){header p{display:none}}
@media (max-width:820px){
  main{flex-direction:column}
  nav#side{width:auto;height:42vh;border-left:0;border-top:3px solid var(--ink)}
  header h1{font-size:17px}header p{display:none}
}
</style>
</head>
<body>
<header><h1>__TITLE__</h1><p>Click any label or dot for details &amp; links · dots are shops and places to eat · drag to pan, scroll to zoom</p></header>
<main>
  <section id="viewport" aria-label="Map">
    <div id="stage">__SVG__</div>
    <div class="zoom"><button id="zin" title="Zoom in" aria-label="Zoom in">+</button>
      <button id="zout" title="Zoom out" aria-label="Zoom out">−</button>
      <button id="zfit" title="Fit map" aria-label="Fit map">⤢</button></div>
    <div id="tip"></div>
    <aside id="card" hidden aria-live="polite"></aside>
  </section>
  <nav id="side" aria-label="Places">
    <div class="search"><input id="q" type="search" placeholder="Search places…" autocomplete="off"></div>
    <div id="chips" role="toolbar"></div>
    <ul id="list"></ul>
    <footer>Map data © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL).
      Descriptions from <a href="https://www.wikipedia.org/">Wikipedia</a> (CC BY-SA) and
      <a href="https://www.wikidata.org/">Wikidata</a> (CC0). Websites as tagged in OSM — details may be out of date.</footer>
  </nav>
</main>
<script type="application/json" id="features">__FEATURES__</script>
<script type="application/json" id="meta">__META__</script>
<script>
(() => {
const F = JSON.parse(document.getElementById('features').textContent);
const M = JSON.parse(document.getElementById('meta').textContent);
const vp = document.getElementById('viewport'), stage = document.getElementById('stage');
const svg = stage.querySelector('svg'), card = document.getElementById('card'), tip = document.getElementById('tip');
svg.setAttribute('width', M.width); svg.setAttribute('height', M.height);
const NS = 'http://www.w3.org/2000/svg';
const safe = u => (typeof u === 'string' && /^https?:\/\//i.test(u)) ? u : null;
const host = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return u; } };
const C = M.categories, P = M.palette;
const color = f => ({dining: C.dining[1], retail: C.retail[1], civic: C.civic[1], statue: C.civic[1],
  park: P.park, plaza: P.plaza, transit: P.transit, office: C.office[1], residential: C.residential[1]})[f.style] || C.civic[1];
const group = f => f.tier === 0 ? 'landmarks' : (f.cat === 'dining' ? 'dining' : f.cat === 'retail' ? 'retail' : 'culture');
const inGroup = (f, g) => g === 'all' || (g === 'landmarks' ? f.tier === 0 : g === 'transit' ? f.style === 'transit'
  : g === 'culture' ? ['civic', 'statue', 'park', 'plaza'].includes(f.style) || f.cat === 'civic' : f.cat === g || f.style === g);
const ELS = {};
svg.querySelectorAll('a.poi').forEach(a => (ELS[a.getAttribute('data-fid')] ||= []).push(a));
const els = id => ELS[id] || [];

/* ---------- pan & zoom ---------- */
let s = 1, tx = 0, ty = 0, fitS = 1;
const apply = () => { stage.style.transform = `translate(${tx}px,${ty}px) scale(${s})`; stage.style.setProperty('--k', s); };
function fit() {
  const r = vp.getBoundingClientRect();
  fitS = Math.min(r.width / M.width, r.height / M.height);
  s = fitS; tx = (r.width - M.width * s) / 2; ty = (r.height - M.height * s) / 2; apply();
}
function zoomAt(f, cx, cy) {
  const ns = Math.min(Math.max(s * f, fitS * 0.8), Math.max(fitS * 10, 3));
  tx = cx - (cx - tx) * (ns / s); ty = cy - (cy - ty) * (ns / s); s = ns; apply();
}
function animate() { stage.classList.add('anim'); clearTimeout(animate.t); animate.t = setTimeout(() => stage.classList.remove('anim'), 480); }
const centre = () => { const r = vp.getBoundingClientRect(); return [r.width / 2, r.height / 2]; };
document.getElementById('zin').onclick = () => { animate(); zoomAt(1.5, ...centre()); };
document.getElementById('zout').onclick = () => { animate(); zoomAt(1 / 1.5, ...centre()); };
document.getElementById('zfit').onclick = () => { animate(); fit(); };
vp.addEventListener('wheel', e => {
  if (e.target.closest('#card')) return;
  e.preventDefault(); const r = vp.getBoundingClientRect();
  zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), e.clientX - r.left, e.clientY - r.top);
}, {passive: false});

const ptrs = new Map(); let drag = null, moved = false, pinch = null;
vp.addEventListener('pointerdown', e => {
  if (e.target.closest('#card,.zoom')) return;
  ptrs.set(e.pointerId, [e.clientX, e.clientY]);
  if (ptrs.size === 1) { drag = {x: e.clientX, y: e.clientY, tx, ty}; moved = false; }
  else if (ptrs.size === 2) {
    const [a, b] = [...ptrs.values()];
    pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]), s}; moved = true;
  }
});
vp.addEventListener('pointermove', e => {
  if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, [e.clientX, e.clientY]);
  if (pinch && ptrs.size === 2) {
    const [a, b] = [...ptrs.values()], r = vp.getBoundingClientRect();
    const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    zoomAt(pinch.s * d / pinch.d / s, (a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top);
    return;
  }
  if (drag) {
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!moved && Math.hypot(dx, dy) > 5) { moved = true; vp.classList.add('dragging'); tip.style.display = 'none'; }
    if (moved) { tx = drag.tx + dx; ty = drag.ty + dy; apply(); }
    return;
  }
  hover(e);
});
const endPtr = e => {
  ptrs.delete(e.pointerId);
  if (ptrs.size < 2) pinch = null;
  if (ptrs.size === 0) { drag = null; vp.classList.remove('dragging'); }
};
vp.addEventListener('pointerup', endPtr); vp.addEventListener('pointercancel', endPtr);
vp.addEventListener('pointerleave', () => { tip.style.display = 'none'; setHot(null); });

/* ---------- hover & click ---------- */
let hot = null;
function setHot(id) {
  if (hot === id) return;
  if (hot !== null) els(hot).forEach(a => a.classList.remove('hot'));
  hot = id; if (id !== null) els(id).forEach(a => a.classList.add('hot'));
}
function hover(e) {
  const a = e.target.closest && e.target.closest('a.poi');
  if (!a) { tip.style.display = 'none'; setHot(null); return; }
  const f = F[+a.getAttribute('data-fid')], r = vp.getBoundingClientRect();
  setHot(+a.getAttribute('data-fid'));
  tip.replaceChildren(document.createTextNode(f.name)); const sm = document.createElement('small');
  sm.textContent = f.type + (f.website ? ' · ' + host(f.website) : ''); tip.append(sm);
  tip.style.left = (e.clientX - r.left) + 'px'; tip.style.top = (e.clientY - r.top) + 'px'; tip.style.display = 'block';
}
vp.addEventListener('click', e => {
  if (e.target.closest('#card,.zoom')) return;
  if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; return; }
  const a = e.target.closest('a.poi');
  if (!a) { closeCard(); return; }
  if (e.metaKey || e.ctrlKey || e.shiftKey) return;   // let modified clicks open the link directly
  e.preventDefault();
  openCard(F[+a.getAttribute('data-fid')]);
}, true);

/* ---------- info card ---------- */
function linkBtn(href, text, primary) {
  const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
  a.textContent = text + ' ↗'; if (primary) a.className = 'primary'; return a;
}
function openCard(f) {
  card.replaceChildren();
  const x = document.createElement('button'); x.className = 'close'; x.ariaLabel = 'Close'; x.textContent = '×';
  x.onclick = closeCard; card.append(x);
  const k = document.createElement('div'); k.className = 'kind';
  const dot = document.createElement('i'); dot.style.background = color(f); k.append(dot, document.createTextNode(f.type || 'Place'));
  const h = document.createElement('h2'); h.textContent = f.name; card.append(k, h);
  if (f.subtitle) { const p = document.createElement('p'); p.className = 'subtitle'; p.textContent = f.subtitle; card.append(p); }
  if (f.summary) {
    const p = document.createElement('p'); p.className = 'summary'; p.textContent = f.summary; card.append(p);
    if (safe(f.wikipedia_url)) {
      const at = document.createElement('div'); at.className = 'attrib';
      const a = document.createElement('a'); a.href = f.wikipedia_url; a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.textContent = 'Wikipedia'; at.append('From ', a, ' · CC BY-SA'); card.append(at);
    }
  }
  const rows = [['Cuisine', f.cuisine], ['Hours', f.hours && f.hours.replace(/;\s*/g, '; ')], ['Address', f.address], ['Phone', f.phone]];
  if (rows.some(r => r[1])) {
    const dl = document.createElement('dl');
    rows.forEach(([t, v]) => { if (!v) return; const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = t; dd.textContent = v; dl.append(dt, dd); });
    card.append(dl);
  }
  const L = document.createElement('div'); L.className = 'links';
  const web = safe(f.website);
  if (web) L.append(linkBtn(web, f.website_note ? 'Brand website' : 'Website', true));
  if (safe(f.wikipedia_url)) L.append(linkBtn(f.wikipedia_url, 'Wikipedia', !web));
  if (f.lat != null) L.append(linkBtn(`https://www.google.com/maps/search/?api=1&query=${f.lat},${f.lon}`, 'Directions', false));
  if (safe(f.osm_url)) L.append(linkBtn(f.osm_url, 'OpenStreetMap', !web && !safe(f.wikipedia_url)));
  card.append(L);
  if (web) { const n = document.createElement('div'); n.className = 'note';
    n.textContent = (f.website_note ? 'Chain homepage (no branch page tagged): ' : 'Official site: ') + host(web); card.append(n); }
  card.hidden = false; card.scrollTop = 0;
  pulse(f);
}
function closeCard() { card.hidden = true; }
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeCard(); });
function pulse(f) {
  const c = document.createElementNS(NS, 'circle');
  c.setAttribute('cx', f.px[0]); c.setAttribute('cy', f.px[1]); c.setAttribute('r', 22); c.setAttribute('class', 'pulse');
  svg.append(c); setTimeout(() => c.remove(), 3000);
}
function focusFeature(f) {
  const r = vp.getBoundingClientRect();
  const ns = Math.max(s, Math.min(fitS * 2.6, Math.max(fitS * 10, 3)));
  animate(); s = ns;
  // keep the pin clear of the card (card sits bottom-left, ~386px wide)
  const wide = r.width > 640;
  const cx = wide ? (386 + r.width) / 2 : r.width / 2, cy = wide ? r.height / 2 : r.height * 0.22;
  tx = cx - f.px[0] * s; ty = cy - f.px[1] * s; apply();
  openCard(f);
}

/* ---------- side list ---------- */
const GROUPS = [['all', 'All'], ['landmarks', 'Landmarks'], ['dining', 'Food & drink'], ['retail', 'Shops'],
  ['culture', 'Culture & parks'], ['transit', 'Transit']];
let filter = 'all', query = '';
const chips = document.getElementById('chips'), list = document.getElementById('list'), q = document.getElementById('q');
GROUPS.forEach(([key, label]) => {
  const n = F.filter(f => inGroup(f, key)).length; if (!n && key !== 'all') return;
  const b = document.createElement('button'); b.textContent = `${label} ${n}`; b.dataset.k = key;
  b.setAttribute('aria-pressed', key === filter); b.onclick = () => { filter = key; render(); }; chips.append(b);
});
let webOnly = false;
{ const b = document.createElement('button'); b.dataset.k = 'web';
  b.textContent = `🔗 Has website ${F.filter(f => f.website).length}`;
  b.onclick = () => { webOnly = !webOnly; render(); }; chips.append(b); }
q.addEventListener('input', () => { query = q.value.trim().toLowerCase(); render(); });
function matches(f) {
  if (!inGroup(f, filter) || (webOnly && !f.website)) return false;
  if (!query) return true;
  return [f.name, f.type, f.cuisine, f.subtitle, f.address].some(v => v && v.toLowerCase().includes(query));
}
const SECTIONS = [['landmarks', 'Landmarks'], ['dining', 'Food & drink'], ['retail', 'Shops'], ['culture', 'Culture & more']];
function render() {
  chips.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === 'web' ? webOnly : b.dataset.k === filter));
  list.replaceChildren();
  const shown = new Set();
  SECTIONS.forEach(([g, title]) => {
    const items = F.map((f, i) => [f, i]).filter(([f]) => group(f) === g && matches(f))
      .sort((a, b) => g === 'landmarks' ? a[1] - b[1] : a[0].name.localeCompare(b[0].name));
    if (!items.length) return;
    const h = document.createElement('h3'); h.textContent = `${title} · ${items.length}`; list.append(h);
    items.forEach(([f, i]) => {
      shown.add(i);
      const li = document.createElement('li'), b = document.createElement('button');
      const dot = document.createElement('i'); dot.style.background = color(f);
      const t = document.createElement('span'), nm = document.createElement('b'), ty = document.createElement('small');
      nm.textContent = f.name; ty.textContent = [f.type, f.cuisine, f.address].filter(Boolean).join(' · '); t.append(nm, ty);
      b.append(dot, t);
      if (f.website) { const e = document.createElement('span'); e.className = 'ext'; e.textContent = '🔗'; e.title = 'Has website'; b.append(e); }
      b.onclick = () => focusFeature(f);
      b.onmouseenter = () => setHot(i); b.onmouseleave = () => setHot(null);
      li.append(b); list.append(li);
    });
  });
  if (!shown.size) { const p = document.createElement('li'); p.style.padding = '12px'; p.textContent = 'No matching places.'; list.append(p); }
  const filtering = filter !== 'all' || query || webOnly;
  F.forEach((f, i) => els(i).forEach(a => a.classList.toggle('dim', !!filtering && !shown.has(i))));
}
render();
window.addEventListener('resize', fit);
fit();
})();
</script>
</body>
</html>
"""
