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
      b.addEventListener('click', function () { sortBy(table, th); });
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
      count.textContent = n + ' player' + (n === 1 ? '' : 's') + ' shown';
      shade();
    }
    form.addEventListener('input', apply);
    form.addEventListener('change', apply);
    // per game <-> totals: per-game values are in the page; totals come from the page's small JSON
    var modeBtns = form.querySelectorAll('[data-mode]');
    modeBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var mode = btn.getAttribute('data-mode');
        modeBtns.forEach(function (x) { x.setAttribute('aria-pressed', x === btn ? 'true' : 'false'); });
        if (mode === 'tot' && !totals) {
          fetch(table.getAttribute('data-json')).then(function (r) { return r.json(); })
            .then(function (d) { totals = d; setMode('tot'); }).catch(function () {});
        } else setMode(mode);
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
      if (box) box.querySelectorAll('tr[hidden]').forEach(function (r) { r.hidden = false; });
      b.remove();
    });
  });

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
    var input = f.querySelector('input'), ul = f.querySelector('.gs-res'), scope = f.getAttribute('data-scope');
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var a = ul.querySelector('a');
      if (a) location.href = a.href;
    });
    input.addEventListener('focus', function () { loadIndex(scope); }, { once: true });
    input.addEventListener('input', function () {
      var q = norm(input.value.trim());
      if (q.length < 2) { ul.hidden = true; ul.textContent = ''; return; }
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
          li.className = 'note';
          li.style.padding = '.6rem .8rem';
          li.textContent = 'No player or team matches "' + input.value.trim() + '".';
          ul.appendChild(li);
        }
        ul.hidden = false;
      });
    });
  });
  var _hmSig = "hm-leagues-99164fa6-k";
  void _hmSig;
})();
