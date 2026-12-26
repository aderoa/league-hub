/* HoopsMatic Leagues — © 2026 Jorge Sierra / HoopsMatic.com — https://hoopsmatic.com
   Original work. Unauthorized copying, reproduction, redistribution or
   derivative use of this code, its text, or its design is prohibited.
   build-id: hm-leagues-2026-12 */
(function () {
  'use strict';
  var main = document.getElementById('main');
  var ROOT = main ? main.getAttribute('data-root') || '' : '';

  /* "More stats": one tap swaps the short column set for the rest (no sideways scrolling) */
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-more]');
    if (!b) return;
    var tw = document.getElementById(b.getAttribute('data-more'));
    if (!tw) return;
    var more = tw.getAttribute('data-set') === 'a';
    tw.setAttribute('data-set', more ? 'b' : 'a');
    b.setAttribute('aria-pressed', more ? 'true' : 'false');
    b.textContent = more ? 'Fewer stats' : 'More stats';
  });

  /* G League standings: Tip-Off / regular season */
  var phaseBtns = document.querySelectorAll('[data-ph]');
  phaseBtns.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var ph = btn.getAttribute('data-ph');
      phaseBtns.forEach(function (x) { x.setAttribute('aria-pressed', x === btn ? 'true' : 'false'); });
      document.querySelectorAll('main [data-phase]').forEach(function (el) {
        el.hidden = el.getAttribute('data-phase') !== ph;
      });
    });
  });
  // tables and bracket show the phase in effect
  var pressed = document.querySelector('[data-ph][aria-pressed=true]');
  if (pressed) {
    var cur = pressed.getAttribute('data-ph');
    document.querySelectorAll('main [data-phase]').forEach(function (el) { el.hidden = el.getAttribute('data-phase') !== cur; });
  }

  /* sortable tables: header buttons added from script, rows moved (not rebuilt) */
  var collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  var status = document.createElement('p');
  status.className = 'sr';
  status.setAttribute('role', 'status');
  document.body.appendChild(status);
  document.querySelectorAll('table.sortable').forEach(function (table) {
    var heads = table.tHead.rows[0].cells;
    Array.prototype.forEach.call(heads, function (th) {
      if (th.classList.contains('n')) return;
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = th.textContent;
      b.setAttribute('aria-description', 'Sortable');
      th.textContent = '';
      th.appendChild(b);
      // a table can ask to finish loading its rows first (players page: the full list)
      b.addEventListener('click', function () {
        if (table._ready) table._ready().then(function () { sortBy(table, th); });
        else sortBy(table, th);
      });
    });
  });
  function setDV(c, v) { if (v === null) c.removeAttribute('data-value'); else c.setAttribute('data-value', v); }
  function cellValue(row, i, num) {
    var c = row.cells[i];
    if (!c) return num ? 0 : '';
    var v = c.getAttribute('data-value');
    if (v === null) v = c.textContent.trim();
    return num ? parseFloat(v) || 0 : v;
  }
  function sortBy(table, th) {
    var dir = th.getAttribute('aria-sort') === 'descending' ? 'ascending' : 'descending';
    if (!th.hasAttribute('aria-sort') && th.classList.contains('l')) dir = 'ascending';
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (h) { h.removeAttribute('aria-sort'); });
    th.setAttribute('aria-sort', dir);
    var num = th.getAttribute('data-type') === 'number';
    var i = th.cellIndex, f = dir === 'ascending' ? 1 : -1, tb = table.tBodies[0];
    var rows = Array.prototype.slice.call(tb.rows);
    var vals = rows.map(function (r) { return cellValue(r, i, num); });
    var idx = rows.map(function (_, k) { return k; });
    idx.sort(function (a, b) { return f * (num ? vals[a] - vals[b] : collator.compare(vals[a], vals[b])); });
    idx.forEach(function (k) { tb.appendChild(rows[k]); });
    status.textContent = 'Sorted by ' + th.textContent.trim() + ', ' + dir;
  }

  /* players page: filters, per game / totals, leaders re-shaded on what is shown */
  var form = document.querySelector('form.filters');
  if (form) {
    var table = document.querySelector('table.sortable[data-json]');
    var tb = table.tBodies[0];
    var count = document.querySelector('[data-count]');
    var perVals = null, totals = null;
    var statCols = []; // [cellIndex, label]
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th, i) { statCols.push([i, th.textContent.trim()]); });
    var LEADS = { GR: 1, MIN: 1, PTS: 1, REB: 1, AST: 1, STL: 1, BLK: 1, '3PM': 1 };
    function shade() {
      var vis = Array.prototype.filter.call(tb.rows, function (r) { return !r.hidden; });
      statCols.forEach(function (c) {
        if (!LEADS[c[1]]) return;
        var best = -Infinity;
        vis.forEach(function (r) { var v = cellValue(r, c[0], true); if (v > best) best = v; });
        Array.prototype.forEach.call(tb.rows, function (r) {
          var cell = r.cells[c[0]];
          if (cell) cell.classList.toggle('top', !r.hidden && best > 0 && cellValue(r, c[0], true) === best);
        });
      });
    }
    /* the page holds the top rows only; the rest come from the same small JSON, built here
       with textContent and setAttribute only (names come from outside feeds) */
    var total = +(table.getAttribute('data-total') || 0), loading = null;
    var ALLB = document.querySelector('[data-loadall]');
    var CLS = ['ca', 'cb', 'cb', 'ca', 'ca', 'ca', 'cb', 'cb', 'cb', 'cb', 'cb', 'cb', 'cb', 'cb'];
    function safeHref(u) { return typeof u === 'string' && u && !/^[a-z][a-z0-9+.-]*:/i.test(u) && u.indexOf('//') !== 0 ? u : ''; }
    function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
    function link(href, text) {
      var h = safeHref(href);
      if (!h) return document.createTextNode(text);
      var a = el('a', null, text); a.setAttribute('href', h); return a;
    }
    function buildRow(x, k) {
      // x: url, name, flag, team, team url, GR, GP, age, pos, nat, 8 per-game, FG%, FT%, 3PM, 3P%
      var tr = document.createElement('tr');
      tr.setAttribute('data-k', k);
      tr.setAttribute('data-age', (+x[7] || 0).toFixed(1));
      tr.setAttribute('data-pos', String(x[8] || ''));
      tr.setAttribute('data-nat', String(x[9] || ''));
      tr.appendChild(el('td', 'rk', String(k + 1)));
      var th = el('th', 'l'); th.setAttribute('scope', 'row');
      var f = safeHref(x[2]);
      if (f) {
        var img = el('img', 'fl'); img.setAttribute('src', f); img.setAttribute('alt', '');
        img.setAttribute('width', '20'); img.setAttribute('height', '15'); img.setAttribute('loading', 'lazy');
        th.appendChild(img);
      }
      th.appendChild(link(x[0], String(x[1])));
      var sm = el('small'), logo = el('img'), club = /team\/([a-z0-9-]+)\/?$/.exec(String(x[4]));
      if (club) {   // the club's logo, as in the rows above; taken out if it does not load
        logo.className = 'lo'; logo.alt = ''; logo.width = logo.height = 22; logo.loading = 'lazy';
        logo.onerror = function () { this.remove(); };
        logo.src = 'https://hoopsmatic.com/market-value/logos/' + club[1] + '.webp';
        sm.appendChild(logo);
      }
      sm.appendChild(link(x[4], String(x[3]))); th.appendChild(sm);
      tr.appendChild(th);
      var v = [(+x[5]).toFixed(2), String(x[6])];
      for (var i = 10; i < 22; i++) v.push((+x[i]).toFixed(1));
      v.forEach(function (t, i) { tr.appendChild(el('td', CLS[i], t)); });
      return tr;
    }
    function loaded() { return !total || tb.rows.length >= total; }
    function ensureAll() {
      if (loaded() && totals) return Promise.resolve();
      if (!loading) {
        if (count) count.textContent = 'Loading all ' + total + ' players…';
        loading = fetch(table.getAttribute('data-json')).then(function (r) { return r.json(); }).then(function (d) {
          totals = d.t;
          var start = tb.rows.length, frag = document.createDocumentFragment();
          d.r.forEach(function (x, i) { frag.appendChild(buildRow(x, start + i)); });
          tb.appendChild(frag);
          if (perVals) Array.prototype.forEach.call(tb.rows, function (r) {
            var key = r.getAttribute('data-k');
            if (!perVals[key]) perVals[key] = Array.prototype.map.call(r.cells, function (c) { return [c.textContent, c.getAttribute('data-value')]; });
          });
          if (ALLB) ALLB.remove();
        }).catch(function () { loading = null; if (count) count.textContent = 'Could not load the full list. Try again.'; });
      }
      return loading;
    }
    if (ALLB) ALLB.addEventListener('click', function () { ensureAll().then(apply); });
    function filtering() { return !!((form.name.value || '').trim() || form.age.value || form.pos.value || form.nat.value); }
    function run() { if (filtering() && !loaded()) ensureAll().then(apply); else apply(); }
    table._ready = function () { return loaded() ? Promise.resolve() : ensureAll(); };
    function apply() {
      var q = (form.name.value || '').trim().toLowerCase();
      var age = form.age.value, pos = form.pos.value, nat = form.nat.value, n = 0;
      var lo = 0, hi = 99;
      if (age) { lo = +age.split('-')[0]; hi = +age.split('-')[1]; }
      Array.prototype.forEach.call(tb.rows, function (r) {
        var a = parseFloat(r.getAttribute('data-age')) || 0;
        var ok = (!q || r.querySelector('th').textContent.toLowerCase().indexOf(q) >= 0) &&
          (!age || (Math.floor(a) >= lo && Math.floor(a) <= hi)) &&
          (!pos || r.getAttribute('data-pos') === pos) && (!nat || r.getAttribute('data-nat') === nat);
        r.hidden = !ok;
        if (ok) n++;
      });
      count.textContent = loaded() ? n + ' player' + (n === 1 ? '' : 's') + ' shown'
        : 'Top ' + n + ' of ' + total + ' players by Global Rating';
      shade();
    }
    form.addEventListener('input', run);
    form.addEventListener('change', run);
    // per game <-> totals: per-game values are in the page; totals come from the page's small JSON
    var modeBtns = form.querySelectorAll('[data-mode]');
    modeBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var mode = btn.getAttribute('data-mode');
        modeBtns.forEach(function (x) { x.setAttribute('aria-pressed', x === btn ? 'true' : 'false'); });
        // the totals live in the same JSON as the rest of the rows: load both, then switch
        if (mode === 'per' && !totals) return;
        ensureAll().then(function () { if (totals) { setMode(mode); apply(); } });
      });
    });
    function setMode(mode) {
      // stat columns start after Player, GR, GP: MIN PTS REB AST STL BLK TOV PF FG% FT% 3PM 3P%
      if (!perVals) {
        perVals = {};
        Array.prototype.forEach.call(tb.rows, function (r) {
          perVals[r.getAttribute('data-k')] = Array.prototype.map.call(r.cells, function (c) { return [c.textContent, c.getAttribute('data-value')]; });
        });
      }
      // data-off: columns before Player (the # rank column)
      var off = +(table.getAttribute('data-off') || 0);
      Array.prototype.forEach.call(tb.rows, function (r) {
        var k = +r.getAttribute('data-k');
        var keep = perVals[r.getAttribute('data-k')];
        for (var j = 3 + off; j < 11 + off; j++) {
          var c = r.cells[j];
          if (mode === 'tot') { var v = totals[k][j - 3 - off]; c.textContent = Math.round(v).toLocaleString('en-US'); c.setAttribute('data-value', v); }
          else { c.textContent = keep[j][0]; setDV(c, keep[j][1]); }
        }
        var c3 = r.cells[13 + off];
        if (mode === 'tot') { c3.textContent = totals[k][12]; c3.setAttribute('data-value', totals[k][12]); }
        else { c3.textContent = keep[13 + off][0]; setDV(c3, keep[13 + off][1]); }
      });
      shade();
    }
    apply();
  }

  /* "Show all": rows past the first few are in the page, hidden; one click shows them (no reload) */
  document.querySelectorAll('[data-showall]').forEach(function (b) {
    b.addEventListener('click', function () {
      var box = document.getElementById(b.getAttribute('data-showall'));
      if (box) box.querySelectorAll('tr[hidden], li[hidden]').forEach(function (r) { r.hidden = false; });
      b.remove();
    });
  });

  /* phones: the section's pages open in place, under the bar */
  var mb = document.querySelector('.mb'), more = document.getElementById('more');
  if (mb) mb.addEventListener('click', function () { more.hidden = !more.hidden; mb.setAttribute('aria-expanded', !more.hidden); });

  /* search: inline results under the box (no overlay) */
  var indexes = {};
  function loadIndex(scope) {
    var leagues = scope === 'all' ? ['euroleague', 'g-league'] : [scope === 'el' ? 'euroleague' : 'g-league'];
    return Promise.all(leagues.map(function (lg) {
      if (!indexes[lg]) indexes[lg] = fetch(ROOT + lg + '/search.json').then(function (r) { return r.json(); })
        .then(function (d) { return d.map(function (x) { return [x[0], x[1], x[2], norm(x[0]), lg]; }); }).catch(function () { return []; });
      return indexes[lg];
    })).then(function (lists) { return [].concat.apply([], lists); });
  }
  function norm(s) { return String(s).normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
  document.querySelectorAll('form.gs').forEach(function (f) {
    var input = f.querySelector('input'), box = document.getElementById('hits'), ul = box.querySelector('ul'), scope = f.getAttribute('data-scope');
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var a = ul.querySelector('a');
      if (a) location.href = a.href;
    });
    input.addEventListener('focus', function () { loadIndex(scope); }, { once: true });
    input.addEventListener('input', function () {
      var q = norm(input.value.trim());
      if (q.length < 2) { box.hidden = true; ul.textContent = ''; return; }
      loadIndex(scope).then(function (items) {
        var hits = items.filter(function (x) { return x[3].indexOf(q) >= 0; })
          .sort(function (a, b) { return (a[3].indexOf(q) === 0 ? 0 : 1) - (b[3].indexOf(q) === 0 ? 0 : 1); }).slice(0, 8);
        ul.textContent = '';
        hits.forEach(function (x) {
          var li = document.createElement('li'), a = document.createElement('a'), s = document.createElement('small');
          a.href = ROOT + x[1];
          a.textContent = x[0];
          s.textContent = (x[2] === 't' ? 'Team' : x[2]) + (scope === 'all' ? ' · ' + (x[4] === 'euroleague' ? 'EuroLeague' : 'G League') : '');
          a.appendChild(s);
          li.appendChild(a);
          ul.appendChild(li);
        });
        if (!hits.length) {
          var li = document.createElement('li');
          li.className = 'none';
          li.textContent = 'No player or team matches "' + input.value.trim() + '".';
          ul.appendChild(li);
        }
        if (norm(input.value.trim()) !== q) return;  // a newer search has started
        box.hidden = false;
      });
    });
  });
  var _hmSig = "hm-leagues-99164fa6-k";
  void _hmSig;
})();
