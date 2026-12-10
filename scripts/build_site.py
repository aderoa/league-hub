"""Build the HoopsMatic Leagues section (/leagues/) from Alberto's hub-data.json
(main branch) and our saved data (hoopsmatic branch).

python3 scripts/build_site.py --main <main checkout> --hm <hoopsmatic checkout> --out _site [--today YYYY-MM-DD]

Writes _site/leagues/** and _site/404.html. Never writes anything else at the
artifact root (the workflow copies main's files there afterwards). Updates, in
the hoopsmatic checkout: data/slugs.json, data/sitemap_lastmod.json,
data/rv-snapshots/<Madrid date>.json, data/trade-him-candidates.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import os
import re
import shutil
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import esc, read_json, slugify, write_json  # noqa: E402
from model import (AST, BLK, FGA, FGM, FTA, FTM, MIN, NAME, PF, PTS, REB, STL, TOV, TPA, TPM,  # noqa: E402
                   League, Sources, game_score, match_players)
import render as R  # noqa: E402
import text as T  # noqa: E402



class Site:
    def __init__(self, hub, src, hm, today):
        self.hub = hub
        self.src = src
        self.hm = hm
        self.today = today
        self.min_games = int(hub.get("min") or 3)
        self.leagues = {}
        for raw in hub["leagues"]:
            L = League(raw, hub["today"])
            self.leagues[L.key] = L
        match_players(list(self.leagues.values()), src)
        self.flags_avail = {os.path.basename(f)[:-4] for f in glob.glob(f"{hm}/assets/flags-all/*.svg")}
        self.flags_used = set()
        self.asset_v = "0"
        self.pages = {}  # path -> (html, index, hashable content)
        self._slugs()

    # ------------------------------------------------------------ stable slugs
    def _slugs(self):
        path = f"{self.hm}/data/slugs.json"
        m = read_json(path, {}) or {}
        for L in self.leagues.values():
            for kind, items in (("team", L.teams.values()), ("player", L.players.values())):
                book = m.setdefault(f"{L.key}:{kind}", {})
                taken = set(book.values())
                for it in sorted(items, key=lambda x: getattr(x, "key", None) or x.name):
                    k = getattr(it, "key", None) or it.name
                    if kind == "team":
                        k = it.name
                    if k not in book:
                        s = slugify(it.name)
                        if s in taken:  # name clash: add the player id
                            pid = (getattr(it, "rank", None) or {}).get("id") or (it.rows[0].get("id") if getattr(it, "rows", None) else "")
                            s = f"{s}-{slugify(str(pid))}" if pid else f"{s}-2"
                        book[k] = s
                        taken.add(s)
                    it.slug = book[k]
                    it.url = f"{L.path}/{kind}/{it.slug}/"
        self.slug_map = m
        write_json(path, m, pretty=True)

    # ------------------------------------------------------------ output
    def add(self, path, html, index):
        self.pages[path] = (html, index)


# =================================================================== helpers
def rank_list(L, key):
    ps = [p for p in L.players.values() if p.rank]
    return sorted(ps, key=lambda p: -(getattr(p, key) or 0))


def gr_rank(L):
    return {p.key: i for i, p in enumerate(rank_list(L, "gr"), 1)}


def last_night(L):
    """The latest date with games: its games and the best individual game."""
    ok = [g for g in L.games if not g.broken]
    if not ok:
        return None, [], None
    d = ok[-1].d
    games = [g for g in ok if g.d == d]
    best = None
    for g in games:
        for s in "ah":
            for r in g.side(s)["p"]:
                gs = game_score(r)
                if best is None or gs > best[0]:
                    best = (gs, g, s, r)
    return d, games, best


def night_label(d, today):
    t = dt.date.fromisoformat(today)
    x = dt.date.fromisoformat(d)
    if x == t - dt.timedelta(days=1):
        return "Last night"
    if x == t:
        return "Today"
    return "Latest games: " + R.ddate(d, weekday=True)


def notes_for_night(L, d, games, best):
    """3-5 more lines: other big games, biggest upset, overtime games, debuts, season highs."""
    notes = []
    before = L.records_before()
    used = set()
    if best:
        used.add(L.key_for(best[3][NAME]))
    # biggest upset (both teams 3+ games before, winner with the lower win%)
    up = None
    for g in games:
        w = g.winner
        l = "h" if w == "a" else "a"
        wr, lr = before[(g.side(w)["n"], g.d, g.id)], before[(g.side(l)["n"], g.d, g.id)]
        if sum(wr) < 3 or sum(lr) < 3:
            continue
        gap = lr[0] / sum(lr) - wr[0] / sum(wr)
        if gap >= 0.15 and (up is None or gap > up[0]):
            up = (gap, g)
    if up:
        notes.append(T.note_upset(up[1], before))
    for g in games:
        if g.ot:
            notes.append(T.note_ot(g))
    # other big games
    rows = []
    for g in games:
        for s in "ah":
            for r in g.side(s)["p"]:
                rows.append((game_score(r), g, s, r))
    rows.sort(key=lambda x: -x[0])
    for gs, g, s, r in rows[1:4]:
        k = L.key_for(r[NAME])
        if gs >= 18 and k not in used:
            notes.append(T.note_big_game(g, s, r, k))
            used.add(k)
    # season highs (3+ earlier games) and first games of the season
    for g in games:
        for s in "ah":
            for r in g.side(s)["p"]:
                k = L.key_for(r[NAME])
                p = L.players.get(k)
                if not p or k in used:
                    continue
                prev = [x for (gg, ss, x) in p.games if gg.d < g.d and not gg.broken]
                if len(prev) >= 3:
                    for stat, idx, floor in (("points", PTS, 20), ("rebounds", REB, 12), ("assists", AST, 9)):
                        hi = max(x[idx] for x in prev)
                        if r[idx] >= floor and r[idx] > hi:
                            notes.append(T.note_season_high(g, s, r, k, hi, stat))
                            used.add(k)
                            break
                elif not prev and len(L.games) > 40 and game_score(r) >= 12:
                    notes.append(T.note_debut(g, s, r, k))
                    used.add(k)
    return notes[:5]


def lead_block(ctx, L, short=False):
    d, games, best = last_night(L)
    if not best:
        return ""
    gs, g, s, r = best
    key = L.key_for(r[NAME])
    p = L.players.get(key)
    win = g.winner == s
    face = ""
    if p and p.ext.get("headshot"):
        face = (f'<img class="lead-face" src="{esc(R.HEADSHOT + p.ext["headshot"])}.webp" alt="" width="56" height="56" '
                f'onerror="this.onerror=null;this.remove()">')
    elif p:
        face = ctx.flag(p.flag, "flb")
    a, h = g.a, g.h
    sent = T.lead_sentence(g, s, r, win)
    notes = notes_for_night(L, d, games, best)
    notes_html = "".join(f"<li>{ctx.segs(L.key, n)}</li>" for n in notes)
    ot = f' ({"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"})' if g.ot else ""
    inner = (
        f'<div class="lead">{face}<div class="lead-main">'
        f'<h3 class="lead-name">{ctx.player(L.key, key, r[NAME])} <span class="tag">Best game</span>'
        f'<span class="gs"><abbr title="Game Score">GS</abbr> {gs:.1f}</span></h3>'
        f'<p class="lead-meta">{ctx.team(L.key, a["n"], flag=False, dual=True)} {a["s"]} <span class="at">at</span> '
        f'{ctx.team(L.key, h["n"], flag=False, dual=True)} {h["s"]}{ot}</p>'
        f'<p class="lead-text">{ctx.segs(L.key, sent)} <a href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}">Box score</a></p>'
        f'</div></div>'
        + (f'<ul class="ln-notes">{notes_html}</ul>' if notes_html and not short else "")
    )
    return inner


def tonight_block(ctx, L):
    if not L.next:
        return ""
    d = L.next[0]["d"]
    games = [n for n in L.next if n["d"] == d]
    label = "Tonight" if d == ctx.site.hub["today"] else ("Tomorrow" if d == (dt.date.fromisoformat(ctx.site.hub["today"]) + dt.timedelta(days=1)).isoformat() else R.ddate(d, weekday=True))
    # top 4 by win% in the current phase
    rows = [t for t in L.teams.values() if t.stand and t.stand.get("gp")]
    top4 = {t.name for t in sorted(rows, key=lambda t: (-t.stand["pct"], -(t.stand["pf"] - t.stand["pa"])))[:4]}
    gotn = None
    for n in games:
        if n["a"] in top4 and n["h"] in top4:
            sc = L.teams[n["a"]].stand["pct"] + L.teams[n["h"]].stand["pct"]
            if gotn is None or sc > gotn[0]:
                gotn = (sc, n["id"])
    items = []
    for n in games:
        tag = ' <span class="tag">Game of the night</span>' if gotn and n["id"] == gotn[1] else ""
        items.append(R.fixture_row(ctx, L.key, n, tag=tag))
    return R.block(f"{esc(label)}: {len(games)} game{'s' if len(games) != 1 else ''}", f'<ul class="lines">{"".join(items)}</ul>')


def snapshots(site):
    files = sorted(glob.glob(f"{site.hm}/data/rv-snapshots/*.json"))
    return [(os.path.basename(f)[:-5], f) for f in files]


def movers_block(ctx, L):
    snaps = snapshots(ctx.site)
    if len(snaps) < 2:
        return ""  # hidden until two snapshots exist
    today = ctx.site.today
    prev = [s for s in snaps if s[0] < today]
    if not prev:
        return ""
    val = "iv" if L.key == "el" else "rv"
    label = "Intl Value" if L.key == "el" else "Real Value"

    def compare(snap_file):
        old = {}
        for pid, lg, rv, iv in read_json(snap_file, {}).get("players", []):
            if lg == L.key:
                old[pid] = rv if val == "rv" else iv
        ch = []
        for p in L.players.values():
            if p.rank and p.rank.get("id") in old and getattr(p, val) is not None and old[p.rank["id"]] is not None:
                ch.append((getattr(p, val) - old[p.rank["id"]], p))
        return ch

    out = []
    for title, snap in (("Since yesterday", prev[-1]),
                        ("Since a week ago", next((s for s in prev if s[0] == (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat()), None))):
        if not snap:
            continue
        ch = [c for c in compare(snap[1]) if c[0]]
        if not ch:
            continue
        ch.sort(key=lambda c: -c[0])
        up = [c for c in ch if c[0] > 0][:5]
        down = [c for c in reversed(ch) if c[0] < 0][:5]

        def lst(xs, cls):
            return "".join(f'<li><span class="mv-n">{ctx.player(L.key, p.key, flag=True)}</span>'
                           f'<span class="mv-v">{R.money(getattr(p, val))}</span><span class="mv-d {cls}">{"+" if d > 0 else "−"}{R.money(abs(d))[0:]}</span></li>'
                           for d, p in xs)
        if up or down:
            out.append(f'<h3>{title}</h3><div class="mv">'
                       + (f'<ul class="mvl">{lst(up, "up")}</ul>' if up else "")
                       + (f'<ul class="mvl">{lst(down, "down")}</ul>' if down else "") + "</div>")
    if not out:
        return ""
    return R.block(f"{label} movers", '<div class="box">' + "".join(out) + "</div>")


def standings_table(ctx, L, group, limit=None, tid="st", compact=False):
    rows = group["rows"][:limit] if limit else group["rows"]
    zones = group.get("zones") or []

    def zone(i, r):
        for upto, lab, key in zones:
            if i <= upto:
                return key, lab
        q = r.get("q")
        if q == "lead":
            return "po", "Region leader"
        if q == "wild":
            return "pi", "Wild card"
        return "", ""
    body = []
    seen = {}  # compact: zone labels move to one legend line under the table
    best_pct = max((r["pct"] for r in rows), default=0)
    for i, r in enumerate(rows, 1):
        zk, zl = zone(i, r)
        if compact and zl and zk != "out":
            seen.setdefault(zk, zl)
            zl = ""
        diff = r["pf"] - r["pa"]
        t = L.teams.get(r["team"])
        frm = R.form_html(L.form(t)) if t else ""
        body.append(
            f'<tr class="z-{zk}"><td class="n">{i}</td><th scope="row" class="l">{ctx.team(L.key, r["team"])}'
            + (f'<small>{esc(zl)}</small>' if zl and zk != "out" else "") + "</th>"
            f'<td data-value="{r["w"]}">{r["w"]}</td><td data-value="{r["l"]}">{r["l"]}</td>'
            f'<td data-value="{r["pct"]}"{" class=top" if r["pct"] == best_pct and r["gp"] else ""}>{r["pct"]:.3f}</td>'
            f'<td class="cb" data-value="{r["pf"]}">{r["pf"]}</td><td class="cb" data-value="{r["pa"]}">{r["pa"]}</td>'
            f'<td class="cb {"up" if diff > 0 else "down" if diff < 0 else ""}" data-value="{diff}">{"+" if diff > 0 else ""}{diff}</td>'
            f'<td class="cb">{esc(r["home"])}</td><td class="cb">{esc(r["away"])}</td><td class="cb">{frm}</td></tr>')
    html = (f'<div class="tw" data-set="a" id="{tid}"><table class="st std"><caption class="sr">{esc(group["title"])}</caption><thead><tr>'
            '<th scope="col" class="n">#</th><th scope="col" class="l">Team</th><th scope="col">W</th><th scope="col">L</th><th scope="col">PCT</th>'
            '<th scope="col" class="cb">PF</th><th scope="col" class="cb">PA</th><th scope="col" class="cb">+/-</th>'
            '<th scope="col" class="cb">Home</th><th scope="col" class="cb">Away</th><th scope="col" class="cb">Last 5</th>'
            f'</tr></thead><tbody>{"".join(body)}</tbody></table>{R.more_button(tid)}</div>')
    if compact and seen:
        html += '<p class="legend">' + " ".join(f'<span class="lg z-{k}">{esc(v)}</span>' for k, v in seen.items()) + "</p>"
    return html


def leaders_table(ctx, L, n=10):
    ps = rank_list(L, "gr")[:n]
    rows = "".join(f'<li><span class="ln-r">{i}</span><span class="ln-n">{ctx.player(L.key, p.key, flag=True)}'
                   f'<small>{ctx.team(L.key, p.team, flag=False)}</small></span><b>{p.gr:.2f}</b></li>'
                   for i, p in enumerate(ps, 1))
    return f'<ol class="ldr">{rows}</ol>'


# =================================================================== NBA watch
def nba_watch_lists(L, site):
    ps = [p for p in L.players.values() if p.rank]
    if L.key == "gl":
        free = sorted([p for p in ps if not p.ext.get("nba_deal")], key=lambda p: -(p.gr or 0))
        deal = sorted([p for p in ps if p.ext.get("nba_deal")], key=lambda p: -(p.gr or 0))
        return [("Call-up watch", "The best players by Global Rating who are not on an NBA contract right now.", free[:30], "free"),
                ("Assigned from the NBA", "Players on NBA contracts, with their call-ups and assignments.", deal, "deal")]
    young = sorted([p for p in ps if (p.age or 99) < 24 and p.nba_exp == 0], key=lambda p: -(p.rv or 0))
    former = sorted([p for p in ps if p.nba_exp > 0 or p.ext.get("nba_stops")], key=lambda p: -(p.iv or 0))
    return [("Not yet in the NBA", "23 or younger, no NBA season on record, by NBA Real Value.", young[:30], "young"),
            ("Former NBA players", "Players with NBA seasons on record, with the NBA teams they played for.", former, "former")]


def nba_team_from_th(th):
    return {"atlanta": "Atlanta Hawks", "boston": "Boston Celtics", "brooklyn": "Brooklyn Nets", "charlotte": "Charlotte Hornets",
            "chicago": "Chicago Bulls", "cleveland": "Cleveland Cavaliers", "dallas": "Dallas Mavericks", "denver": "Denver Nuggets",
            "detroit": "Detroit Pistons", "golden-state": "Golden State Warriors", "houston": "Houston Rockets",
            "indiana": "Indiana Pacers", "la-clippers": "LA Clippers", "la-lakers": "Los Angeles Lakers",
            "memphis": "Memphis Grizzlies", "miami": "Miami Heat", "milwaukee": "Milwaukee Bucks",
            "minnesota": "Minnesota Timberwolves", "new-orleans": "New Orleans Pelicans", "new-york": "New York Knicks",
            "oklahoma-city": "Oklahoma City Thunder", "orlando": "Orlando Magic", "philadelphia": "Philadelphia 76ers",
            "phoenix": "Phoenix Suns", "portland": "Portland Trail Blazers", "sacramento": "Sacramento Kings",
            "san-antonio": "San Antonio Spurs", "toronto": "Toronto Raptors", "utah": "Utah Jazz",
            "washington": "Washington Wizards"}.get(th[1] if th else "", None)


DEAL_WORDS = {"GUARANTEED": "standard contract", "TWO-WAY": "two-way contract", "PARTIAL G": "partially guaranteed contract",
              "10-DAY": "10-day contract", "NOT G": "non-guaranteed contract"}


def nba_team_of(p):
    th = p.ext.get("tradehim")
    t = nba_team_from_th(th)
    if t:
        return t
    c = p.ext.get("contract") or {}
    return c.get("team")


def moves_sentence(p, season_start="2026-10-01"):
    """Call-ups and assignments in plain words, NBA parent club only (no affiliate names)."""
    gl = p.ext.get("gleague")
    if not gl:
        return ""
    asg = [a for a in gl.get("asg", []) if a[0] >= season_start]
    cu = gl.get("cu", [])
    parts = []
    if asg:
        clubs = []
        for a in asg:
            if a[2] not in clubs:
                clubs.append(a[2])
        last = asg[0]
        s = f"Assigned to the G League {len(asg)} time{'s' if len(asg) != 1 else ''} this season by the {' and the '.join(clubs)}"
        s += f", most recently on {R.ddate(last[0])}" + (f" (recalled {R.ddate(last[1])})." if last[1] else ".")
        parts.append(s)
    elif gl.get("asg"):
        a = gl["asg"][0]
        parts.append(f"Last assigned by the {a[2]} on {R.ddate(a[0], year=True)}.")
    if cu:
        c = cu[0]
        more = f" ({len(cu)} call-ups in all)" if len(cu) > 1 else ""
        parts.append(f"Latest call-up: {R.ddate(c[0], year=True)} by the {c[2]}, {c[1].lower()} deal{more}.")
    return " ".join(parts)


def salary_now(p):
    c = p.ext.get("contract") or {}
    if c.get("sal"):
        return c["sal"]
    s = p.ext.get("salary") or {}
    for season, team, sal in reversed(s.get("rows", [])):
        if season == "2026-27" and sal:
            return sal
    return None


# =================================================================== pages
def page_landing(site):
    ctx = R.Ctx("", site)
    cards = []
    for L in site.leagues.values():
        cards.append(f'<section class="block half" aria-labelledby="h-{L.key}"><h2 class="bh" id="h-{L.key}">'
                     f'<a href="{esc(ctx.url(L.path + "/"))}">{esc(L.name)}</a></h2>{lead_block(ctx, L, short=True)}'
                     f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/"))}">{esc(L.name)} today</a>'
                     f'<a href="{esc(ctx.url(L.path + "/standings/"))}">Standings</a>'
                     f'<a href="{esc(ctx.url(L.path + "/players/"))}">Players</a>'
                     f'<a href="{esc(ctx.url(L.path + "/nba-watch/"))}">NBA watch</a></p></section>')
    body = f'<div class="two">{"".join(cards)}</div>'
    html = R.page(ctx, title="EuroLeague and G League stats, standings and Real Value | HoopsMatic",
                  desc="Daily EuroLeague and G League dashboards: the best game of the night, standings, box scores, Global Rating, Real Value and NBA watch.",
                  h1="EuroLeague and G League", body=body, league=None,
                  sub="The best game of each league's latest night, then everything else a click away.")
    site.add("", html, True)


def page_dashboard(site, L):
    ctx = R.Ctx(L.path + "/", site)
    d, games, best = last_night(L)
    parts = []
    top = ""
    if best:
        top += R.block(esc(night_label(d, site.hub["today"])), lead_block(ctx, L), hid="lead")
    top += tonight_block(ctx, L)
    parts.append(f'<div class="two">{top}</div>')
    mv = movers_block(ctx, L)
    parts.append(mv)
    g0 = L.cur_groups()
    stand_html = ""
    if g0:
        merged = {"title": "Standings", "rows": sorted([r for g in g0 for r in g["rows"]], key=lambda r: (-r["pct"], -(r["pf"] - r["pa"]))),
                  "zones": g0[0].get("zones") if len(g0) == 1 else []}
        stand_html = standings_table(ctx, L, merged, limit=10, tid="st10", compact=True)
    two = (f'<div class="two">'
           + R.block("Standings, top 10", stand_html + f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/standings/"))}">Full standings</a></p>')
           + R.block("Global Rating leaders", leaders_table(ctx, L) + f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/players/"))}">All players</a></p>')
           + "</div>")
    parts.append(two)
    lists = nba_watch_lists(L, site)
    t = lists[0]
    # never repeat a name already in the Global Rating leaders list above
    shown = {p.key for p in rank_list(L, "gr")[:10]}
    pick = [p for p in t[2] if p.key not in shown][:5]
    teaser = R.block(f"NBA watch: {esc(t[0][0].lower() + t[0][1:])}",
                     watch_table(ctx, L, t[3], pick, "tw-" + t[3], limit=5)
                     + f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/nba-watch/"))}">NBA watch</a></p>')
    dates = sorted({g.d for g in L.games})[-2:]
    days = ""
    for dd in reversed(dates):
        res = "".join(R.compact_result(ctx, g) for g in reversed(L.games) if g.d == dd)
        days += f'<h3 class="day-h">{R.time_tag(dd, weekday=True)}</h3><ul class="lines">{res}</ul>'
    parts.append('<div class="two">' + teaser + R.block("Latest results", days + f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/schedule/"))}">Schedule and all results</a></p>') + "</div>")
    season = site.hub["season"]
    lead_name = best[3][NAME] if best else ""
    html = R.page(ctx, title=f"{L.name} today: best game, standings and leaders {season} | HoopsMatic",
                  desc=f"{L.name} {season} daily dashboard: {lead_name + ' had the best game of the latest night, ' if lead_name else ''}plus standings, Global Rating leaders{', Real Value movers' if mv else ''} and NBA watch.",
                  h1=f"{esc(L.name)} today", body="".join(p for p in parts if p), league=L.key, nav_key="")
    site.add(L.path + "/", html, True)


def bracket_html(ctx, L):
    B = L.raw.get("bracket") or {}
    if not B:
        return ""

    def mu(cap, a, b):
        def t(x):
            team, seed, tbd = x
            return (f'<div class="bt"><span class="sd">{esc(seed or "")}</span>'
                    + (ctx.team(L.key, team) if team else f'<span class="tbd">{esc(tbd)}</span>') + "</div>")
        return f'<div class="mu">{f"<p class=cap>{esc(cap)}</p>" if cap else ""}{t(a)}{t(b)}</div>'

    def col(title, mus):
        return f'<div class="bcol"><h3>{esc(title)}</h3>{"".join(mus)}</div>'
    if B.get("type") == "el":
        s = B.get("seeds") or []
        if len(s) < 10:
            return ""
        S = lambda i: s[i - 1]  # noqa: E731
        cols = [
            col("Play-In", [mu("Game A, winner is the 7th seed", (S(7), 7, ""), (S(8), 8, "")),
                            mu("Game B, loser is out", (S(9), 9, ""), (S(10), 10, "")),
                            mu("Game C, winner is the 8th seed", (None, "", "Loser of A"), (None, "", "Winner of B"))]),
            col("Quarterfinals, best of five", [mu("", (S(1), 1, ""), (None, 8, "Winner of Game C")), mu("", (S(4), 4, ""), (S(5), 5, "")),
                                                mu("", (S(3), 3, ""), (S(6), 6, "")), mu("", (S(2), 2, ""), (None, 7, "Winner of Game A"))]),
            col("Final Four semifinals", [mu("", (None, "", "Winner 1 v 8"), (None, "", "Winner 4 v 5")),
                                          mu("", (None, "", "Winner 2 v 7"), (None, "", "Winner 3 v 6"))]),
            col("Championship", [mu("", (None, "", "Semifinal 1 winner"), (None, "", "Semifinal 2 winner"))]),
        ]
        return R.block("Bracket as of today", '<p class="note">If the season ended now. Play-In single games, quarterfinals best of five.</p>'
                       f'<div class="brk">{"".join(cols)}</div>')
    # G League: Winter Showcase (Tip-Off) and conference playoffs (regular season)
    tip = ""
    q = B.get("showcase") or []
    if q:
        rows = "".join(f'<li><span class="sd">{i}</span>{ctx.team(L.key, t)}<span class="tag">{"Region leader" if how == "lead" else "Wild card"}</span></li>'
                       for i, (t, how) in enumerate(q, 1))
        tip = (f'<div data-phase="tip"><h3 class="bsub">Winter Showcase qualifiers as of today</h3>'
               f'<p class="note">Ordered by record; the official pairings may differ.</p><ol class="sc">{rows}</ol></div>')
    confs = []
    for c, s in (B.get("conf") or {}).items():
        S = lambda i, s=s: s[i - 1] if len(s) >= i else None  # noqa: E731
        cols = [col("First round", [mu("", (S(1), 1, "1st"), (S(8), 8, "8th")), mu("", (S(4), 4, "4th"), (S(5), 5, "5th")),
                                    mu("", (S(3), 3, "3rd"), (S(6), 6, "6th")), mu("", (S(2), 2, "2nd"), (S(7), 7, "7th"))]),
                col("Conference semifinals", [mu("", (None, "", "Winner 1 v 8"), (None, "", "Winner 4 v 5")),
                                              mu("", (None, "", "Winner 2 v 7"), (None, "", "Winner 3 v 6"))]),
                col("Conference final", [mu("", (None, "", "Semifinal winners"), (None, "", ""))])]
        confs.append(f'<h3 class="bsub">{esc(c)}ern Conference playoffs as of today</h3><div class="brk">{"".join(cols)}</div>')
    reg = f'<div data-phase="reg"><p class="note">Single elimination; Finals best of three. Top eight of each conference.</p>{"".join(confs)}</div>' if confs else ""
    return R.block("Bracket as of today", tip + reg)


def page_standings(site, L):
    ctx = R.Ctx(L.path + "/standings/", site)
    parts = []
    seg = ""
    if L.key == "gl":
        phases = [("tip", "Tip-Off Tournament"), ("reg", "Regular season")]
        seg = ('<div class="seg" role="group" aria-label="Phase">' +
               "".join(f'<button type="button" data-ph="{k}" aria-pressed="{"true" if k == L.phase else "false"}">{lab}</button>'
                       for k, lab in phases) + "</div>")
    for i, g in enumerate(L.groups):
        ph = g.get("phase") or "reg"
        hidden = " hidden" if L.key == "gl" and ph != L.phase else ""
        if not g["rows"]:
            continue
        has_games = any(r["gp"] for r in g["rows"])
        inner = standings_table(ctx, L, g, tid=f"st{i}") if has_games or ph == L.phase else '<p class="note">No games yet: records reset when this phase starts.</p>'
        parts.append(f'<div data-phase="{ph}"{hidden}>' + R.block(esc(g["title"]), inner) + "</div>")
    note = L.raw["stand"].get("note") or ""
    body = seg + "".join(parts) + bracket_html(ctx, L) + (f'<p class="note">{esc(note)}</p>' if note else "")
    season = site.hub["season"]
    html = R.page(ctx, title=f"{L.name} standings {season} and playoff bracket | HoopsMatic",
                  desc=f"Full {L.name} {season} standings with home and away records, points difference, last five games and the bracket if the season ended today.",
                  h1=f"{esc(L.name)} standings", body=body, league=L.key, nav_key="standings/")
    site.add(L.path + "/standings/", html, True)


def page_schedule(site, L):
    ctx = R.Ctx(L.path + "/schedule/", site)
    by_day = {}
    for g in L.games:
        by_day.setdefault(g.d, []).append(g)
    res = "".join(f'<section class="day"><h3>{R.time_tag(d, weekday=True)}</h3><ul class="results grid">{"".join(R.result_line(ctx, g, show_date=False) for g in gs)}</ul></section>'
                  for d, gs in sorted(by_day.items(), reverse=True))
    up_by = {}
    for n in L.next:
        up_by.setdefault(n["d"], []).append(n)
    ups = "".join(f'<section class="day"><h3>{R.time_tag(d, weekday=True)}</h3><ul class="fixtures">'
                  f'{"".join(R.fixture_line(ctx, L.key, n) for n in ns)}</ul></section>'
                  for d, ns in sorted(up_by.items()))
    body = (R.block(f"Results, newest first ({len(L.games)} games)", res)
            + R.block(f"Still to play ({len(L.next)} games)", '<p class="note">Dates only: the data has no tip times.</p>' + ups))
    season = site.hub["season"]
    html = R.page(ctx, title=f"{L.name} schedule and results {season} | HoopsMatic",
                  desc=f"Every {L.name} {season} result with box scores, newest first, and the rest of the season's schedule.",
                  h1=f"{esc(L.name)} schedule and results", body=body, league=L.key, nav_key="schedule/")
    site.add(L.path + "/schedule/", html, True)


def player_row_values(p):
    t = p.totals()
    gp = max(p.gp, 1)
    mn, pts, reb, oreb, ast, stl, blk, tov, pf, fgm, fga, tpm, tpa, ftm, fta = t
    per = [mn / gp, pts / gp, reb / gp, ast / gp, stl / gp, blk / gp, tov / gp, pf / gp]
    tot = [mn, pts, reb, ast, stl, blk, tov, pf]
    fgp = 100 * fgm / fga if fga else 0
    ftp = 100 * ftm / fta if fta else 0
    tpp = 100 * tpm / tpa if tpa else 0
    return per, tot, (fgm, fga, fgp), (ftm, fta, ftp), (tpm, tpa, tpp)


def page_players(site, L):
    ctx = R.Ctx(L.path + "/players/", site)
    ps = rank_list(L, "gr")
    rows = []
    data = []
    rest = []  # players past the first SHOW: built in the browser from players.json, only when needed
    SHOW = 50
    labels = ["MIN", "PTS", "REB", "AST", "STL", "BLK", "TOV", "PF"]
    best = {}
    vals = {p.key: player_row_values(p) for p in ps}
    for i, lab in enumerate(labels[:6]):
        best[lab] = max((vals[p.key][0][i] for p in ps), default=0)
    best["GR"] = max((p.gr or 0 for p in ps), default=0)
    for rk, p in enumerate(ps, 1):
        per, tot, fg, ft, tp = vals[p.key]
        cells = []
        for i, lab in enumerate(labels):
            st = "a" if lab in ("PTS", "REB", "AST") else "b"
            lead = " top" if lab in best and abs(per[i] - best[lab]) < 1e-9 and per[i] > 0 else ""
            cells.append(f'<td class="c{st}{lead}">{per[i]:.1f}</td>')
        cells.append(f'<td class="cb">{fg[2]:.1f}</td>')
        cells.append(f'<td class="cb">{ft[2]:.1f}</td>')
        cells.append(f'<td class="cb">{tp[0] / max(p.gp, 1):.1f}</td>')
        cells.append(f'<td class="cb">{tp[2]:.1f}</td>')
        grl = " top" if p.gr == best["GR"] else ""
        data.append([round(x, 1) for x in tot] + [int(fg[0]), int(fg[1]), int(ft[0]), int(ft[1]), int(tp[0]), int(tp[1])])
        if rk > SHOW:
            t = L.teams.get(p.team)
            rest.append([ctx.url(p.url), p.name, ctx.url("assets/flags/" + p.flag + ".svg") if p.flag in site.flags_used else "",
                         p.team, ctx.url(t.url) if t else "", round(p.gr or 0, 2), p.gp, round(p.age or 0, 1), p.pos or "", p.nat or ""]
                        + [round(x, 1) for x in per] + [round(fg[2], 1), round(ft[2], 1), round(tp[0] / max(p.gp, 1), 1), round(tp[2], 1)])
            continue
        rows.append(
            f'<tr data-k="{len(data) - 1}" data-age="{p.age or 0:.1f}" data-pos="{esc(p.pos or "")}" data-nat="{esc(p.nat or "")}">'
            f'<td class="rk">{rk}</td><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}<small>{ctx.team(L.key, p.team, flag=False)}</small></th>'
            f'<td class="ca{grl}">{(p.gr or 0):.2f}</td><td class="cb">{p.gp}</td>{"".join(cells)}</tr>')
    nats = sorted({p.nat for p in ps if p.nat})
    poss = [x for x in ("PG", "SG", "SF", "PF", "C") if any(p.pos == x for p in ps)]
    heads = ('<th scope="col" class="rk n" title="Global Rating rank">#</th><th scope="col" class="l">Player</th><th scope="col" class="ca" data-type="number">GR</th><th scope="col" class="cb" data-type="number">GP</th>'
             + "".join(f'<th scope="col" class="c{"a" if lab in ("PTS", "REB", "AST") else "b"}" data-type="number">{lab}</th>' for lab in labels)
             + '<th scope="col" class="cb" data-type="number">FG%</th><th scope="col" class="cb" data-type="number">FT%</th>'
             '<th scope="col" class="cb" data-type="number">3PM</th><th scope="col" class="cb" data-type="number">3P%</th>')
    filters = (
        '<form class="filters" aria-label="Filter players" onsubmit="return false">'
        '<label>Name<input type="search" name="name" autocomplete="off" spellcheck="false" placeholder="Search a player…"></label>'
        '<label>Age<select name="age"><option value="">All ages</option><option value="0-23">23 or younger</option>'
        '<option value="24-29">24 to 29</option><option value="30-99">30 or older</option></select></label>'
        '<label>Position<select name="pos"><option value="">All positions</option>'
        + "".join(f'<option>{esc(x)}</option>' for x in poss) + '</select></label>'
        '<label>Nationality<select name="nat"><option value="">All countries</option>'
        + "".join(f'<option>{esc(x)}</option>' for x in nats) + '</select></label>'
        '<div class="seg" role="group" aria-label="Per game or totals"><button type="button" data-mode="per" aria-pressed="true">Per game</button>'
        '<button type="button" data-mode="tot" aria-pressed="false">Totals</button></div></form>'
        '<p class="note" role="status" aria-live="polite" data-count></p>')
    tid = "players"
    allb = (f'<button type="button" class="more" data-loadall>Show all {len(ps)} players</button>' if rest else "")
    table = (f'<div class="tw" data-set="a" id="{tid}"><table class="st sortable" data-json="players.json" data-off="1" data-total="{len(ps)}">'
             f'<thead><tr>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table><div class="tbtns">{allb}{R.more_button(tid)}</div></div>')
    body = filters + table + f'<p class="note">Players with at least {site.min_games} games. GR is Global Rating. Tap a column to sort; leaders are shaded.</p>'
    # t: season totals for every player (Totals view); r: the rows not in the page, in rank order
    write_side_json(site, L.path + "/players/players.json", {"t": data, "r": rest})
    season = site.hub["season"]
    html = R.page(ctx, title=f"{L.name} player stats and Global Rating {season} | HoopsMatic",
                  desc=f"All {len(ps)} {L.name} {season} players ranked by Global Rating, with per-game and total stats, filters by age, position and nationality.",
                  h1=f"{esc(L.name)} players", body=body, league=L.key, nav_key="players/")
    site.add(L.path + "/players/", html, True)


def write_side_json(site, path, obj):
    import json
    site.side_files[path] = json.dumps(obj, separators=(",", ":"))


def page_real_value(site, L):
    ctx = R.Ctx(L.path + "/real-value/", site)
    main = "iv" if L.key == "el" else "rv"
    ps = sorted([p for p in L.players.values() if p.rank and p.rv is not None], key=lambda p: -(getattr(p, main) or 0))
    best = {"rv": max((p.rv or 0 for p in ps), default=0), "iv": max((p.iv or 0 for p in ps), default=0)}
    rows = []
    for i, p in enumerate(ps, 1):
        rows.append(f'<tr><td class="n">{i}</td><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}<small>{esc(p.team)}</small></th>'
                    f'<td class="ca{" top" if p.iv == best["iv"] else ""}" data-value="{p.iv or 0}">{R.money(p.iv)}</td>'
                    f'<td class="ca{" top" if p.rv == best["rv"] else ""}" data-value="{p.rv or 0}">{R.money(p.rv)}</td>'
                    f'<td class="cb" data-value="{p.gr or 0}">{(p.gr or 0):.2f}</td><td class="cb" data-value="{p.age or 0}">{int(p.age or 0)}</td>'
                    f'<td class="cb">{esc(p.pos or "")}</td><td class="cb" data-value="{p.nba_exp}">{p.nba_exp}</td></tr>')
    if L.key == "gl":  # NBA Real Value first in the G League
        heads = ['<th scope="col" class="n">#</th><th scope="col" class="l">Player</th>',
                 '<th scope="col" class="ca" data-type="number">Intl Value</th><th scope="col" class="ca" data-type="number">Real Value</th>']
    else:
        heads = ['<th scope="col" class="n">#</th><th scope="col" class="l">Player</th>',
                 '<th scope="col" class="ca" data-type="number">Intl Value</th><th scope="col" class="ca" data-type="number">Real Value</th>']
    heads.append('<th scope="col" class="cb" data-type="number">GR</th><th scope="col" class="cb" data-type="number">Age</th>'
                 '<th scope="col" class="cb">Pos</th><th scope="col" class="cb" data-type="number">NBA seasons</th>')
    tid = "rv"
    table = (f'<div class="tw" data-set="a" id="{tid}"><table class="st sortable"><caption class="sr">{esc(L.name)} Real Value</caption>'
             f'<thead><tr>{"".join(heads)}</tr></thead><tbody>{"".join(rows)}</tbody></table>{R.more_button(tid)}</div>')
    if L.key == "el":
        sub = ("Sorted by International Real Value: what a FIBA club should pay, gross, the number that fits a European club. "
               "NBA Real Value is what an NBA team would pay for the same production.")
    else:
        sub = ("Sorted by NBA Real Value: what an NBA team would pay for this production. "
               "International Real Value is what a FIBA club would pay, gross.")
    body = table + '<p class="note">Open a player for the full breakdown, step by step.</p>'
    season = site.hub["season"]
    html = R.page(ctx, title=f"{L.name} Real Value {season}: what every player is worth | HoopsMatic",
                  desc=f"{L.name} {season} players priced in dollars: NBA Real Value and International Real Value, with Global Rating, age and NBA seasons.",
                  h1=f"{esc(L.name)} Real Value", body=body, sub=esc(sub), league=L.key, nav_key="real-value/")
    if L.key == "gl":
        # NBA Real Value is the default sort: mark it and swap the two value columns
        html = html.replace('<th scope="col" class="ca" data-type="number">Intl Value</th><th scope="col" class="ca" data-type="number">Real Value</th>',
                            '<th scope="col" class="ca" data-type="number">Intl Value</th><th scope="col" class="ca" data-type="number" aria-sort="descending">Real Value</th>')
    else:
        html = html.replace('<th scope="col" class="ca" data-type="number">Intl Value</th>',
                            '<th scope="col" class="ca" data-type="number" aria-sort="descending">Intl Value</th>', 1)
    site.add(L.path + "/real-value/", html, True)


def combine_line(pr):
    m = pr.get("m") or {}

    def ft(v):
        if v is None:
            return None
        f, i = divmod(float(v), 12)
        return f"{int(f)}' {i:g}\""
    bits = []
    if m.get("Height without shoes (in)"):
        bits.append(f"{ft(m['Height without shoes (in)'])} barefoot")
    if m.get("Wingspan (in)"):
        bits.append(f"{ft(m['Wingspan (in)'])} wingspan")
    if m.get("Standing reach (in)"):
        bits.append(f"{ft(m['Standing reach (in)'])} standing reach")
    if m.get("Max Vertical Leap (in)"):
        bits.append(f"{m['Max Vertical Leap (in)']:g}\" max vertical")
    if m.get("Weight (lbs)"):
        bits.append(f"{m['Weight (lbs)']:.0f} lbs")
    return ", ".join(bits)


def prospect_link(pr):
    return f"{R.HM}/prospect-database?player={pr['slug']}" + (f"&season={pr['season']}" if pr.get("season") else "")


DEAL_SHORT = {"GUARANTEED": "Standard", "TWO-WAY": "Two-way", "PARTIAL G": "Standard", "NOT G": "Standard", "10-DAY": "10-day"}


def watch_table(ctx, L, kind, ps, tid, limit=15):
    """NBA watch list as a table: # and Player first, the list's own columns after.
    Rows past `limit` are rendered hidden behind a same-page "Show all"."""
    # phones show the "a" columns; "b" columns sit behind "More stats"
    heads = {"free": [("GR", "a"), ("NBA seasons", "a"), ("Last call-up", "b")],
             "deal": [("GR", "b"), ("NBA team", "b"), ("Deal", "b"), ("Paid", "a"), ("Worth", "a")],
             "young": [("Age", "a"), ("GR", "b"), ("Intl Value", "a"), ("Real Value", "b")],
             "former": [("GR", "a"), ("NBA teams", "b"), ("NBA seasons", "a")]}[kind]
    rows = []
    for i, p in enumerate(ps, 1):
        cells = []
        gr = f"{(p.gr or 0):.2f}"
        if kind == "free":
            gl = p.ext.get("gleague") or {}
            cu = gl.get("cu") or []
            last = f"{R.ddate(cu[0][0], year=True)} · {R.short_team(cu[0][2])}" if cu else ""
            vals = [gr, str(p.nba_exp or 0), esc(last)]
        elif kind == "deal":
            c = p.ext.get("contract") or {}
            nt = nba_team_of(p)
            sal = salary_now(p)
            worth = p.rv
            cls = ""
            if sal and worth is not None:
                cls = " up" if worth > sal else (" down" if worth < sal else "")
            vals = [gr, esc(R.short_team(nt) if nt else ""), esc(DEAL_SHORT.get((c.get("st") or "").upper(), "")),
                    R.money(sal) if sal else "", (R.money(worth) if worth is not None else "", cls)]
        elif kind == "young":
            vals = [str(int(p.age or 0)), gr, R.money(p.iv), R.money(p.rv)]
        else:
            stops = p.ext.get("nba_stops") or []
            teams = []
            for y, t in stops:
                st = R.short_team(t)
                if st not in teams:
                    teams.append(st)
            vals = [gr, esc(", ".join(teams)), str(p.nba_exp or 0)]
        for (lab, st), v in zip(heads, vals):
            v, cls = (v if isinstance(v, tuple) else (v, ""))
            wrap = " w" if lab in ("NBA teams", "Last call-up") else ""
            cells.append(f'<td class="c{st}{cls}{wrap}">{v}</td>')
        hid = " hidden" if i > limit else ""
        rows.append(f'<tr{hid}><td class="rk">{i}</td><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}'
                    f'<small>{ctx.team(L.key, p.team, flag=False)}</small></th>{"".join(cells)}</tr>')
    if not rows:
        return ""
    hs = '<th scope="col" class="rk">#</th><th scope="col" class="l">Player</th>' + "".join(f'<th scope="col" class="c{st}">{esc(lab)}</th>' for lab, st in heads)
    has_b = any(st == "b" for _, st in heads)
    more = R.more_button(tid) if has_b else ""
    extra = R.show_all(tid, len(ps)) if len(ps) > limit else ""
    return (f'<div class="tw" data-set="a" id="{tid}"><table class="st wt"><thead><tr>{hs}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table><div class="tbtns">{extra}{more}</div></div>')


def page_nba_watch(site, L):
    ctx = R.Ctx(L.path + "/nba-watch/", site)
    blocks = []
    for title, sub, ps, kind in nba_watch_lists(L, site):
        tbl = watch_table(ctx, L, kind, ps, "w-" + kind)
        if tbl:
            blocks.append(R.block(esc(title), tbl))
    season = site.hub["season"]
    if L.key == "gl":
        desc = f"G League {season} call-up watch: the best players not on an NBA deal, and every NBA player on assignment with his call-ups, salary and Real Value."
    else:
        desc = f"EuroLeague {season} NBA watch: the best young players not yet in the NBA, and former NBA players with the teams they played for."
    html = R.page(ctx, title=f"{L.name} NBA watch {season} | HoopsMatic", desc=desc,
                  h1=f"{esc(L.name)} NBA watch", body="".join(blocks), league=L.key, nav_key="nba-watch/")
    site.add(L.path + "/nba-watch/", html, True)


def page_team(site, L, t):
    ctx = R.Ctx(t.url, site)
    s = t.stand or {}
    gp = len(t.games)
    w = sum(1 for g, sd in t.games if g.winner == sd)
    pf = sum(g.side(sd)["s"] for g, sd in t.games)
    pa = sum(g.side("h" if sd == "a" else "a")["s"] for g, sd in t.games)
    facts = [f"<b>{w}-{gp - w}</b> overall"]
    if s and t.group:
        facts.append(f"<b>{t.place}</b> in {esc(t.group['title'])} ({s['w']}-{s['l']})")
    if gp:
        facts.append(f"<b>{pf / gp:.1f}</b> points for, <b>{pa / gp:.1f}</b> against per game")
    if s:
        facts.append(f"Home <b>{esc(s.get('home', ''))}</b>, away <b>{esc(s.get('away', ''))}</b>")
    frm = L.form(t)
    if frm:
        facts.append(f"Last 5: {R.form_html(frm)}")
    roster = sorted(t.players, key=lambda p: -(p.gr or -1))
    rows = []
    for p in roster:
        g_here = sum(1 for g, sd, r in p.games if g.side(sd)["n"] == t.name)
        rows.append(f'<tr><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}<small>{esc(p.pos or "")}{" · now " + esc(p.team) if p.team != t.name else ""}</small></th>'
                    f'<td class="ca" data-value="{p.gr or 0}">{"—" if p.gr is None else f"{p.gr:.2f}"}</td>'
                    f'<td class="ca" data-value="{p.rv or 0}">{R.money(p.rv)}</td><td class="ca" data-value="{p.iv or 0}">{R.money(p.iv)}</td>'
                    f'<td class="cb" data-value="{g_here}">{g_here}</td></tr>')
    tid = "roster"
    roster_html = (f'<div class="tw" data-set="a" id="{tid}"><table class="st sortable"><caption class="sr">{esc(t.name)} roster</caption><thead><tr>'
                   '<th scope="col" class="l">Player</th><th scope="col" class="ca" data-type="number">GR</th>'
                   '<th scope="col" class="ca" data-type="number">Real Value</th><th scope="col" class="ca" data-type="number">Intl Value</th>'
                   f'<th scope="col" class="cb" data-type="number">GP</th></tr></thead><tbody>{"".join(rows)}</tbody></table>{R.more_button(tid)}</div>')
    results = "".join(R.result_line(ctx, g) for g, sd in reversed(t.games))
    ups = "".join(R.upcoming_line(ctx, L.key, n) for n in t.next)
    # Elsewhere on HoopsMatic
    links = []
    if L.key == "el":
        club = site.src.careermap.get("clubs", {}).get(t.name)
        if club:
            links.append(f'<li><a href="{esc(R.HM)}/nba-career-map/teams.html?club={esc(quote_q(club))}">{esc(t.name)} on the NBA Career Map</a>: every NBA player who passed through the club.</li>')
    else:
        glt = (site.src.gleague.get("teams") or {}).get(t.name)
        if glt:
            links.append(f'<li><a href="{esc(R.HM)}/g-league/{esc(glt)}">{esc(t.name)} in the G League tracker</a>: assignments and call-ups.</li>')
        parent = (site.src.careermap.get("affiliates") or {}).get(t.name)
        if parent:
            nslug = slugify(parent)
            if nslug in (site.src.gleague.get("nba_teams") or {}):
                links.append(f'<li>NBA parent club: <a href="{esc(R.HM)}/g-league/nba-teams/{esc(nslug)}/">{esc(parent)}</a>, its assignments and call-ups.</li>')
            else:
                links.append(f"<li>NBA parent club: {esc(parent)}.</li>")
    else_html = R.block("Elsewhere on HoopsMatic", f'<ul class="links">{"".join(links)}</ul>') if links else ""
    body = (f'<p class="facts">{" · ".join(facts)}</p>'
            + R.block("Roster", roster_html + '<p class="note">GR is Global Rating. Players with a dash have fewer than ' + str(site.min_games) + ' games.</p>')
            + R.block(f"Results ({gp})", f'<ul class="results grid">{results}</ul>' if results else '<p class="note">No games yet.</p>')
            + (R.block(f"Still to play ({len(t.next)})", f'<p class="note">Dates only: no tip times in the data.</p><ul class="results grid">{ups}</ul>') if ups else "")
            + else_html)
    season = site.hub["season"]
    h1 = f'{ctx.flag(t.flag, "flb")}{esc(t.name)}'
    html = R.page(ctx, title=f"{t.name} {season} {L.name} record, roster and results | HoopsMatic",
                  desc=f"{t.name} in the {L.name} {season}: {w}-{gp - w}, {pf / max(gp, 1):.1f} points per game, roster with Global Rating and Real Value, every result and the games still to play.",
                  h1=h1, body=body, league=L.key, nav_key="standings/")
    site.add(t.url, html, True)


def quote_q(s):
    from urllib.parse import quote
    return quote(s, safe="")


def rv_steps(p):
    """Alberto's Real Value steps from rvd, as plain sentences (escaped text)."""
    d = p.rvd
    if not d:
        return []
    st = []
    ng = sum(c[1] for c in d.get("comps", []))
    comps = ", ".join(f"{c[0]} ({c[1]} game{'s' if c[1] != 1 else ''}, ×{c[7]:.3f})" for c in d.get("comps", []))
    st.append(f"Every game he played from {R.ddate(d['window'][0], year=True)} to {R.ddate(d['window'][1], year=True)} counts, in every competition: "
              f"{comps}. Each competition is put on the NBA scale with its own factor (the NBA is 1.000), which gives {d['flat']:.2f} a game over {ng} games.")
    sh = (d["eq"] / d["ref"]) ** d["volume"] if d.get("ref") else 1
    st.append(f"Those games are worth {d['eq']:.1f} NBA games, against {d['ref']:.1f} for the busiest season of anyone, "
              f"so they count ×{sh:.2f}. That makes his All-World rating {d['rating']:.2f}.")
    if d.get("slot") is not None:
        st.append(f"Projected pick #{d.get('pick')}: a rookie from that slot is expected to produce {d['slot']:.2f}. "
                  f"With his sample, his own play weighs {round(100 * d['ramp_w'])}% and the slot the rest: {d['used']:.2f}.")
    if d.get("page") is not None:
        st.append(f"He is an NBA player: his Real Value on HoopsMatic is {R.money(d['page'])}, from his NBA games. "
                  f"His other games take his rating from {d['nba_only']:.2f} to {d['used']:.2f}, worth {R.money(d['extra'])} more. Other competitions can only add.")
    else:
        st.append("He is priced the way an NBA team would pay for that rating: what NBA players who produce it are worth on HoopsMatic's Real Value.")
    am, ex = d.get("age_mult") or 1, d.get("nba_exp") or 0
    if am > 1:
        s = f"Age adjustment ×{am:.2f}: younger players get more for their upside, the most at 19 and nothing from 26. "
        s += (f"It shrinks with NBA experience: {ex} NBA season{'s' if ex != 1 else ''} on record." if ex else "He has never played in the NBA, so he gets all of it.")
    elif am < 1:
        s = f"Age adjustment ×{am:.2f}: from 29, value goes down 2.5% a year."
    else:
        s = "No age adjustment between 26 and 29."
    st.append(s)
    st.append(f"NBA Real Value: {R.money(d['value'])}.")
    return st


def iv_steps(p):
    v = p.ivd
    if not v or p.iv is None:
        return []
    nba, gross, mpg, elmin, prem = v
    st = [f"International Real Value is what a FIBA club should pay him, gross: {R.money(p.iv)}.",
          f"It starts from the same production priced in the European market ({R.money(gross)} gross for a full role) "
          f"rather than the NBA's ({R.money(nba)}).",
          f"He plays {mpg:.1f} minutes a game; a EuroLeague team would give him about {elmin:.1f}, and the price follows that role."]
    if prem:
        st.append(f"EuroLeague star premium: ×{1 + prem:.2f}." if prem < 5 else f"EuroLeague star premium applied ({prem:g}).")
    return st


def calc_details(p):
    """Collapsed "How it's calculated": competitions table, then at most 3 short sentences."""
    d = p.rvd
    if not d and p.iv is None:
        return ""
    out = []
    if d and d.get("comps"):
        rows = "".join(f'<tr><th scope="row" class="l">{esc(c[0])}</th><td>{c[1]}</td><td>×{c[7]:.3f}</td></tr>' for c in d["comps"])
        out.append(f'<table class="st mini"><thead><tr><th scope="col" class="l">Competition</th><th scope="col">GP</th>'
                   f'<th scope="col">Factor</th></tr></thead><tbody>{rows}</tbody></table>')
    sents = []
    if d:
        sents.append(f"Games from {R.ddate(d['window'][0], year=True)} to {R.ddate(d['window'][1], year=True)}, each scaled to the NBA "
                     f"(NBA = 1.000), give {d['flat']:.2f} a game and a rating of {d['rating']:.2f}.")
        am = d.get("age_mult") or 1
        age = f"age ×{am:.2f}" if am != 1 else "no age adjustment"
        if d.get("page") is not None:
            sents.append(f"His NBA games are worth {R.money(d['page'])}; other games add {R.money(d['extra'])}, {age}: "
                         f"NBA Real Value {R.money(d['value'])}.")
        elif d.get("slot") is not None:
            sents.append(f"Blended with projected pick #{d.get('pick')} to {d['used']:.2f}, {age}: NBA Real Value {R.money(d['value'])}.")
        else:
            sents.append(f"Priced at what NBA players with that rating earn, {age}: NBA Real Value {R.money(d['value'])}.")
    if p.ivd and p.iv is not None:
        nba, gross, mpg, elmin, prem = p.ivd
        pr = f", star premium ×{1 + prem:.2f}" if prem and prem < 5 else ""
        sents.append(f"Intl Value prices the same play for a FIBA club at about {elmin:.0f} EuroLeague minutes{pr}: {R.money(p.iv)} gross.")
    out.append("".join(f"<p>{esc(x)}</p>" for x in sents[:3]))
    return f'<details class="calc"><summary>How it\'s calculated</summary>{"".join(out)}</details>'


def page_player(site, L, p, grk):
    ctx = R.Ctx(p.url, site)
    index = L.indexed(p, site.min_games)
    per, tot, fg, ft, tp = player_row_values(p)
    gp = p.gp
    season = site.hub["season"]
    parts = []
    ext = p.ext
    # ---- Season: values row, one stats row, best game line, "How it's calculated"
    season_html = ""
    vals = []
    if p.gr is not None:
        vals.append(f'<div><b>{p.gr:.2f}</b><span>Global Rating · #{grk.get(p.key, "—")} of {len(grk)}</span></div>')
    if p.rv is not None:
        vals.append(f'<div><b>{R.money(p.rv)}</b><span>Real Value · NBA team would pay</span></div>')
    if p.iv is not None:
        vals.append(f'<div><b>{R.money(p.iv)}</b><span>Intl Value · FIBA club would pay</span></div>')
    if vals:
        season_html += f'<div class="vals">{"".join(vals)}</div>'
    if gp:
        heads = [("GP", "a"), ("MIN", "a"), ("PTS", "a"), ("REB", "a"), ("AST", "a"), ("STL", "b"), ("BLK", "b"), ("TOV", "b"),
                 ("PF", "b"), ("FG%", "b"), ("FT%", "b"), ("3PM", "b"), ("3P%", "b")]
        nums = [str(gp)] + [f"{x:.1f}" for x in per] + [f"{fg[2]:.1f}", f"{ft[2]:.1f}", f"{tp[0] / gp:.1f}", f"{tp[2]:.1f}"]
        season_html += (f'<div class="tw" data-set="a" id="season"><table class="st sl"><caption class="sr">{esc(p.name)} per game, {esc(season)}</caption>'
                        f'<thead><tr>{"".join(f"<th scope=col class=c{st}>{lab}</th>" for lab, st in heads)}</tr></thead>'
                        f'<tbody><tr>{"".join(f"<td class=c{st}>{v}</td>" for (lab, st), v in zip(heads, nums))}</tr></tbody></table>'
                        f'{R.more_button("season")}</div>')
    if p.games:
        g, sd, r = max(p.games, key=lambda x: game_score(x[2]))
        opp = g.side("h" if sd == "a" else "a")["n"]
        season_html += (f'<p class="line">Best game: <b>{game_score(r):.1f}</b> Game Score, {esc(T.short_stats(r))} '
                        f'{"vs" if sd == "h" else "at"} {ctx.team(L.key, opp, flag=False)}, {R.time_tag(g.d)} · '
                        f'{ctx.game(L.key, g.id, "Box score")}</p>')
    calc = calc_details(p)
    if calc:
        season_html += calc
    if season_html:
        parts.append(R.block(f"{esc(season)} season", f'<div class="card">{season_html}</div>'))
    # ---- Game log: 10 rows, the rest behind "Show all"
    if p.games:
        rows = []
        for n, (g, sd, r) in enumerate(reversed(p.games), 1):
            oth = "h" if sd == "a" else "a"
            opp = g.side(oth)["n"]
            res = ("W" if g.winner == sd else "L") + f" {g.side(sd)['s']}-{g.side(oth)['s']}"
            hid = " hidden" if n > 10 else ""
            rows.append(f'<tr{hid}><th scope="row" class="l gl"><a href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}">{esc(R.ddate(g.d))}</a>'
                        f' · {"vs" if sd == "h" else "at"} {ctx.team(L.key, opp, flag=False, short=True)} · {esc(res)}</th>{R.box_cells(r)}</tr>')
        tid = "log"
        extra = R.show_all(tid, gp, "games") if gp > 10 else ""
        parts.append(R.block(f"Game log ({gp})", f'<div class="tw" data-set="a" id="{tid}"><table class="st glog"><caption class="sr">{esc(p.name)} game log</caption>'
                             f'<thead><tr><th scope="col" class="l">Game</th>{R.stat_heads()}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
                             f'<div class="tbtns">{extra}{R.more_button(tid)}</div></div>'))
    # ---- Elsewhere on HoopsMatic: one line each, label first, link last; lines without data are skipped
    lines = []

    def line(label, text, links):
        lk = " · ".join(links)
        lines.append(f'<li><span class="k">{esc(label)}</span><span class="v">{text}{(" · " + lk) if text and lk else lk}</span></li>')
    cm = ext.get("careermap")
    if cm and len(cm.get("stops", [])) > 1:
        teams = []
        for y, tname, c in cm["stops"]:
            nm = R.short_team(tname) if (tname in site.src.nba_names or tname in site.leagues["gl"].teams) else tname
            if nm and (not teams or teams[-1] != nm):
                teams.append(nm)
        txt = " → ".join((["…"] + teams[-5:]) if len(teams) > 5 else teams)
        line("Career", esc(txt), [f'<a href="{esc(R.HM)}/nba-career-map/player/{esc(cm_slug(cm["n"]))}.html">Map</a>'])
    gl = ext.get("gleague")
    if gl and (gl.get("cu") or gl.get("asg")):
        allm = f'<a href="{esc(R.HM)}/g-league/{esc(gl["url"])}">All moves</a>'
        if gl.get("cu"):
            c = gl["cu"][0]
            line("Call-ups", esc(f"{len(gl['cu'])} (latest {R.ddate(c[0], year=True)}, {R.short_team(c[2])}, {c[1].lower()})"), [allm])
        else:
            a = gl["asg"][0]
            line("Assignments", esc(f"{len(gl['asg'])} (latest {R.ddate(a[0], year=True)}, {R.short_team(a[2])})"), [allm])
    sal = salary_now(p)
    c = ext.get("contract") or {}
    sl = []
    s_ = ext.get("salary")
    if s_ and s_.get("slug"):
        sl.append(f'<a href="{esc(R.HM)}/salary-season-finder/player/{esc(s_["slug"])}/">History</a>')
    if c:
        sl.append(f'<a href="{esc(R.HM)}/contracts#{esc(quote_q(c["name"]))}">Contract</a>')
    if sl or sal:
        deal = DEAL_SHORT.get((c.get("st") or "").upper())
        nt = nba_team_of(p)
        bits = [x for x in (deal.lower() if deal else "", R.short_team(nt) if nt else "") if x]
        txt = f"{R.money(sal)} in 2026-27" + (f" ({', '.join(bits)})" if bits else "") if sal else ""
        line("Salary", esc(txt), sl)
    pr = ext.get("prospect")
    if pr:
        cl = combine_line(pr)
        if cl:
            line(f"Combine {pr.get('season')}", esc(cl.replace(", ", " · ")), [f'<a href="{esc(prospect_link(pr))}">Profile</a>'])
    cmpo = ext.get("compare")
    if cmpo and (p.nba_exp > 0 or ext.get("nba_stops")):
        cl_ = [f'<a href="{esc(R.HM)}/compare?p1={esc(quote_q(cmpo["p1"]))}&amp;p2={esc(quote_q(cmpo["opp"]))}">vs {esc(cmpo["opp"])}</a>']
        if cmpo.get("pair"):
            cl_.append(f'<a href="{esc(R.HM)}/head-to-head/{esc(cmpo["pair"])}/">Head to Head</a>')
        line("Compare", "", cl_)
    if p.rvd and p.rvd.get("page") is not None and (p.nba_id or ext.get("careermap")):
        line("NBA Real Value", "", [f'<a href="{R.HM}/real-value">See where he\'d rank among NBA players</a>'])
    if lines:
        parts.append(R.block("Elsewhere on HoopsMatic", f'<ul class="else">{"".join(lines)}</ul>'))
    body = "".join(parts)
    nb = R.name_block(ctx, p, L)
    gr_txt = f", Global Rating {p.gr:.2f}" if p.gr is not None else ""
    rv_txt = f", Real Value {R.money(p.rv)}" if p.rv is not None else ""
    desc = (f"{p.name} ({p.team}) in the {L.name} {season}: {per[1]:.1f} points, {per[2]:.1f} rebounds and {per[3]:.1f} assists "
            f"in {gp} game{'s' if gp != 1 else ''}{gr_txt}{rv_txt}. Game log and box scores.")
    attrs = f' data-pid="{esc(p.nba_id)}"' if p.nba_id and p.ext.get("tradehim") else ""
    html = R.page(ctx, title=f"{p.name} {season} {L.name} stats, Global Rating and Real Value | HoopsMatic", desc=desc,
                  h1=None, body=nb + "<!--srch-->" + body, league=L.key, nav_key="players/", index=index, body_attrs=attrs,
                  bottom_search=False)
    site.add(p.url, html, index)


def cm_slug(name):
    import unicodedata
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def page_game(site, L, g):
    path = f"{L.path}/game/{g.id}/"
    ctx = R.Ctx(path, site)
    best = None
    for s in "ah":
        for r in g.side(s)["p"]:
            gs = game_score(r)
            if best is None or gs > best[0]:
                best = (gs, s, r)
    a, h = g.a, g.h
    score = (f'<p class="score"><span>{ctx.team(L.key, a["n"])} <b>{a["s"]}</b></span><span class="at">at</span>'
             f'<span>{ctx.team(L.key, h["n"])} <b>{h["s"]}</b></span>{" <span class=ot>" + ("OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT") + "</span>" if g.ot else ""}</p>'
             f'<p class="note">{R.time_tag(g.d, weekday=True, year=True)}</p>')
    top = ""
    if best:
        gs, s, r = best
        top = R.block("Top performer", f'<p class="pad">{ctx.player(L.key, L.key_for(r[NAME]), r[NAME], flag=True)}: {esc(T.stat_line(r))} '
                      f'on {esc(T.shooting(r))}, a {gs:.1f} Game Score.</p>')
    body = score + top + R.block(ctx.team(L.key, a["n"]), R.box_table(ctx, g, "a")) + R.block(ctx.team(L.key, h["n"]), R.box_table(ctx, g, "h"))
    title = f"{a['n']} {a['s']}, {h['n']} {h['s']}: {L.name} box score, {R.ddate(g.d, year=True)} | HoopsMatic"
    html = R.page(ctx, title=title, desc=f"Box score of {a['n']} at {h['n']} in the {L.name} on {R.ddate(g.d, year=True)}: {a['s']}-{h['s']}.",
                  h1=f"{esc(a['n'])} at {esc(h['n'])}", body=body, league=L.key, nav_key="schedule/", index=False)
    site.add(path, html, False)


def page_404(site):
    """Artifact-root 404.html: GitHub Pages serves it for any missing path, so it
    must make sense under /leagues/ and on Alberto's root preview. Absolute
    links, inline styles, nothing else to load."""
    return f"""<!DOCTYPE html>
{R.COPYRIGHT}
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found | HoopsMatic</title><meta name="robots" content="noindex,follow">
<link rel="icon" href="https://hoopsmatic.com/favicon.svg" type="image/svg+xml">
<style>body{{margin:0;background:#f5f5f7;color:#1d1d1f;font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:40rem;margin:0 auto;padding:3rem 1rem}}h1{{font-size:1.5rem;letter-spacing:-.02em;margin:0 0 .5rem}}
a{{color:#1d1d1f;text-underline-offset:2px}}ul{{padding-left:1.1rem}}li{{margin:.4rem 0}}li a{{display:inline-block;min-height:44px;line-height:44px}}
footer{{margin-top:2.5rem;font-size:.85rem;color:#6e6e73}}footer a{{color:#6e6e73}}</style></head>
<body><main><h1>Page not found</h1><p>This address doesn't match any page. It may be mistyped, or the page may have moved.</p>
<ul id="go"><li><a href="https://hoopsmatic.com/leagues/">EuroLeague and G League on HoopsMatic</a></li></ul>
<footer><p>Anything wrong? Email us at <a href="mailto:hoopsmatic@hoopsmatic.com">hoopsmatic@hoopsmatic.com</a></p>
<p>For any other inquiry, contact us at <a href="mailto:ads@hoopsmatic.com">ads@hoopsmatic.com</a></p></footer></main>
<script>(function(){{var p=location.pathname,m=p.match(/^(\\/[^/]+)?\\/leagues\\//),b=p.indexOf('/league-hub/')===0?'/league-hub/':'/';
var a=document.querySelector('#go a');if(location.hostname!=='hoopsmatic.com'){{a.href=b+'leagues/';}}
if(b==='/league-hub/'&&!m){{var li=document.createElement('li'),x=document.createElement('a');x.href='/league-hub/';x.textContent='League Hub preview';li.appendChild(x);document.getElementById('go').appendChild(li);}}}})();</script>
</body></html>
"""


# =================================================================== sitemap, snapshots
def content_hash(html):
    m = re.search(r"<!--content-->(.*)<!--/content-->", html, re.S)
    core = m.group(1) if m else html
    core = re.sub(r"<!--chrome-->.*?<!--/chrome-->", "", core, flags=re.S)  # search box is page chrome
    t = re.search(r"<title>(.*?)</title>", html, re.S)
    dsc = re.search(r'<meta name="description" content="(.*?)">', html, re.S)
    core = (t.group(1) if t else "") + (dsc.group(1) if dsc else "") + core
    return hashlib.sha256(core.encode()).hexdigest()[:16]


def sitemap(site, madrid_day):
    path = f"{site.hm}/data/sitemap_lastmod.json"
    old = read_json(path, {}) or {}
    new = {}
    urls = []
    for p, (html, index) in sorted(site.pages.items()):
        if not index:
            continue
        h = content_hash(html)
        prev = old.get(p)
        day = prev[1] if prev and prev[0] == h else madrid_day
        new[p] = [h, day]
        urls.append(f"<url><loc>{esc(R.SITE + p)}</loc><lastmod>{day}</lastmod></url>")
    write_json(path, new, pretty=True)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           + "\n".join(urls) + "\n</urlset>\n")
    return xml, len(urls)


def rv_snapshot(site, madrid_day):
    folder = f"{site.hm}/data/rv-snapshots"
    os.makedirs(folder, exist_ok=True)
    f = f"{folder}/{madrid_day}.json"
    if not os.path.exists(f):  # the first build of the Madrid day saves it
        rows = []
        for L in site.leagues.values():
            for p in L.players.values():
                if p.rank:
                    rows.append([p.rank["id"], L.key, p.rv, p.iv])
        write_json(f, {"players": sorted(rows, key=lambda r: (r[1], str(r[0])))})
    cutoff = (dt.date.fromisoformat(madrid_day) - dt.timedelta(days=120)).isoformat()
    for old in glob.glob(f"{folder}/*.json"):
        if os.path.basename(old)[:-5] < cutoff:
            os.remove(old)


def trade_candidates(site):
    out = []
    for L in site.leagues.values():
        for p in L.players.values():
            th = p.ext.get("tradehim")
            if th:
                out.append({"league": L.key, "slug": p.slug, "url": "https://hoopsmatic.com/leagues/" + p.url,
                            "name": p.name, "nba_player_id": str(th[0]), "team": th[1], "partner": th[2],
                            "nba_team": nba_team_from_th(th),
                            "matched_by": "nba id" if str(th[0]) == str(p.nba_id) else "name + birth date"})
    out.sort(key=lambda x: (x["league"], x["slug"]))
    write_json(f"{site.hm}/data/trade-him-candidates.json", {"players": out}, pretty=True)
    return out


def search_index(site):
    import json
    for L in site.leagues.values():
        items = [[t.name, t.url, "t"] for t in L.teams.values()]
        items += [[p.name, p.url, p.team] for p in sorted(L.players.values(), key=lambda p: -(p.gr or 0))]
        site.side_files[f"{L.path}/search.json"] = json.dumps(items, ensure_ascii=False, separators=(",", ":"))


# =================================================================== main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", required=True)
    ap.add_argument("--hm", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--today", default=None, help="Madrid date override (testing)")
    a = ap.parse_args()
    hub = read_json(f"{a.main}/hub-data.json")
    madrid_day = a.today or dt.datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()
    src = Sources(f"{a.hm}/data/sources")
    site = Site(hub, src, a.hm, madrid_day)
    R.EL_CLUBS.update(site.leagues["el"].teams.keys())  # EuroLeague names stay as they are
    site.side_files = {}
    # assets: css/js version from their own content
    css = open(f"{a.hm}/assets/leagues.css", encoding="utf-8").read()
    js = open(f"{a.hm}/assets/leagues.js", encoding="utf-8").read()
    site.asset_v = hashlib.sha256((css + js).encode()).hexdigest()[:10]
    site.flags_used = {code for L in site.leagues.values() for code in
                       ({t.flag for t in L.teams.values()} | {p.flag for p in L.players.values()}) if code} & site.flags_avail
    rv_snapshot(site, madrid_day)
    page_landing(site)
    for L in site.leagues.values():
        grk = gr_rank(L)
        page_dashboard(site, L)
        page_standings(site, L)
        page_schedule(site, L)
        page_players(site, L)
        page_real_value(site, L)
        page_nba_watch(site, L)
        for t in L.teams.values():
            page_team(site, L, t)
        for p in L.players.values():
            page_player(site, L, p, grk)
        for g in L.games:
            page_game(site, L, g)
    search_index(site)
    out = os.path.join(a.out, "leagues")
    if os.path.isdir(out):
        shutil.rmtree(out)
    for path, (html, index) in site.pages.items():
        d = os.path.join(out, path)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)
    for path, text in site.side_files.items():
        os.makedirs(os.path.dirname(os.path.join(out, path)), exist_ok=True)
        with open(os.path.join(out, path), "w", encoding="utf-8") as f:
            f.write(text)
    xml, n = sitemap(site, madrid_day)
    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(xml)
    # assets
    ad = os.path.join(out, "assets")
    os.makedirs(os.path.join(ad, "flags"), exist_ok=True)
    shutil.copy(f"{a.hm}/assets/leagues.css", ad)
    shutil.copy(f"{a.hm}/assets/leagues.js", ad)
    shutil.copytree(f"{a.hm}/assets/fonts", os.path.join(ad, "fonts"))
    for code in site.flags_used:
        shutil.copy(f"{a.hm}/assets/flags-all/{code}.svg", os.path.join(ad, "flags"))
    shutil.copy(f"{a.hm}/assets/flags-all/LICENSE", os.path.join(ad, "flags", "LICENSE"))
    with open(os.path.join(a.out, "404.html"), "w", encoding="utf-8") as f:
        f.write(page_404(site))
    cands = trade_candidates(site)
    total = len(site.pages)
    print(f"Built {total} pages ({n} in the sitemap), {len(site.flags_used)} flags, {len(cands)} Trade him candidates; Madrid day {madrid_day}")


if __name__ == "__main__":
    main()
