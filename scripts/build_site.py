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
from common import esc, norm_name, read_json, slugify, write_json  # noqa: E402
from model import (AST, BLK, FGA, FGM, FTA, FTM, MIN, NAME, PF, PTS, REB, STL, TOV, TPA, TPM,  # noqa: E402
                   League, Sources, game_gr, game_score, match_players)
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
    return d, games, best_row((g, s, r) for g in games for s in "ah" for r in g.side(s)["p"])


def best_row(items):
    """(value, *item) for the best performance by this game's Global Rating, or
    None. A night not rated yet still gets its best game (by Game Score, which
    is never shown) with value None, so no number appears until the rating."""
    items = list(items)
    rated = [(game_gr(it[-1]),) + tuple(it) for it in items if game_gr(it[-1]) is not None]
    if rated:
        return max(rated, key=lambda x: x[0])
    if items:
        return (None,) + tuple(max(items, key=lambda it: game_score(it[-1])))
    return None


def gr_tag(v, abbr=True):
    """ "GR 27.4" for a rated game, "" before it is rated."""
    if v is None:
        return ""
    return (f'<abbr title="Global Rating">GR</abbr> {v:.1f}' if abbr else f"GR {v:.1f}")


# Global Rating floors for the night's notes (about the top 5% and 20% of games)
BIG_GAME_GR = 22
DEBUT_GR = 14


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
                if game_gr(r) is not None:
                    rows.append((game_gr(r), g, s, r))
    rows.sort(key=lambda x: -x[0])
    for gs, g, s, r in rows[1:4]:
        k = L.key_for(r[NAME])
        if gs >= BIG_GAME_GR and k not in used:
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
                elif not prev and len(L.games) > 40 and (game_gr(r) or 0) >= DEBUT_GR:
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
        + (f'<span class="gs">{gr_tag(gs)}</span>' if gs is not None else "") + '</h3>'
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
    label = "FIBA value" if L.key == "el" else "NBA value"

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


def standings_table(ctx, L, group, limit=None, tid="st", compact=False, bar=False):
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
    # Every row the same height: no label under a team name. A run of places
    # (Playoffs, Play-In, Out) opens with its own full-width label row, as on
    # Alberto's hub; per-team marks (region leader, wild card) and the compact
    # dashboard table get a legend line under the table instead.
    seen = {}
    best_pct = max((r["pct"] for r in rows), default=0)
    cur = None
    for i, r in enumerate(rows, 1):
        zk, zl = zone(i, r)
        if zones and not compact:
            z = next(((k, lab) for upto, lab, k in zones if i <= upto), None)
            if z and z != cur:
                cur = z
                body.append(f'<tr class="zl z-{z[0]}"><th colspan="11" scope="colgroup">{esc(z[1])}</th></tr>')
        elif zl and zk != "out":
            seen.setdefault(zk, zl)
        zl = ""
        diff = r["pf"] - r["pa"]
        t = L.teams.get(r["team"])
        frm = R.form_html(L.form(t)) if t else ""
        if bar:  # thin win% bar behind the number (dashboard)
            pct_td = (f'<td class="pctb" data-value="{r["pct"]}"><span class="wbar" aria-hidden="true">'
                      f'<i style="width:{100 * r["pct"]:.1f}%"></i></span>{r["pct"]:.3f}</td>')
        else:
            pct_td = f'<td data-value="{r["pct"]}"{" class=top" if r["pct"] == best_pct and r["gp"] else ""}>{r["pct"]:.3f}</td>'
        body.append(
            f'<tr class="z-{zk}"><td class="n">{i}</td><th scope="row" class="l">{ctx.team(L.key, r["team"])}'
            + (f'<small>{esc(zl)}</small>' if zl and zk != "out" else "") + "</th>"
            f'<td data-value="{r["w"]}">{r["w"]}</td><td data-value="{r["l"]}">{r["l"]}</td>'
            + pct_td +
            f'<td class="cb" data-value="{r["pf"]}">{r["pf"]}</td><td class="cb" data-value="{r["pa"]}">{r["pa"]}</td>'
            f'<td class="cb {"up" if diff > 0 else "down" if diff < 0 else ""}" data-value="{diff}">{"+" if diff > 0 else ""}{diff}</td>'
            f'<td class="cb">{esc(r["home"])}</td><td class="cb">{esc(r["away"])}</td><td class="cb">{frm}</td></tr>')
    html = (f'<div class="tw" data-set="a" id="{tid}"><table class="st std"><caption class="sr">{esc(group["title"])}</caption><thead><tr>'
            '<th scope="col" class="n">#</th><th scope="col" class="l">Team</th><th scope="col">W</th><th scope="col">L</th><th scope="col">PCT</th>'
            '<th scope="col" class="cb">PF</th><th scope="col" class="cb">PA</th><th scope="col" class="cb">+/-</th>'
            '<th scope="col" class="cb">Home</th><th scope="col" class="cb">Away</th><th scope="col" class="cb">Last 5</th>'
            f'</tr></thead><tbody>{"".join(body)}</tbody></table>{R.more_button(tid)}</div>')
    if seen:
        html += '<p class="legend">' + " ".join(f'<span class="lg z-{k}">{esc(v)}</span>' for k, v in seen.items()) + "</p>"
    return html


def leaders_table(ctx, L, n=10):
    ps = rank_list(L, "gr")[:n]
    rows = "".join(f'<li><span class="ln-r">{i}</span><span class="ln-n">{ctx.player(L.key, p.key, flag=True)}'
                   f'<small>{ctx.team(L.key, p.team, flag=False)}</small></span><b>{p.gr:.2f}</b></li>'
                   for i, p in enumerate(ps, 1))
    return f'<ol class="ldr">{rows}</ol>'


# =================================================================== NBA watch
FA_AGE = 28  # NBA free-agent watch: younger than this


def nba_watch_lists(L, site):
    ps = [p for p in L.players.values() if p.rank]
    # DRAFT PROSPECTS apart (Alberto, Dec 2026): "Draft" in his viewer -- typed,
    # or by age as the viewer decides it -- published as "dr" in hub-data.json.
    draft = sorted([p for p in ps if p.draft and not p.ext.get("nba_deal")], key=lambda p: -(p.rv or 0))
    if L.key == "gl":
        free = sorted([p for p in ps if not p.ext.get("nba_deal") and not p.draft], key=lambda p: -(p.gr or 0))
        deal = sorted([p for p in ps if p.ext.get("nba_deal")], key=lambda p: -(p.gr or 0))
        return [("Draft prospects", "Draft-eligible players, by NBA Real Value.", draft[:30], "draft"),
                ("Call-up watch", "Past draft age and not on an NBA contract: the best by Global Rating.", free[:30], "free"),
                ("Assigned from the NBA", "Players on NBA contracts, with their call-ups and assignments.", deal, "deal")]
    fa = sorted([p for p in ps if not p.draft and p.nba_exp == 0 and not p.ext.get("nba_stops") and (p.age or 99) < FA_AGE],
                key=lambda p: -(p.rv or 0))
    former = sorted([p for p in ps if p.nba_exp > 0 or p.ext.get("nba_stops")], key=lambda p: -(p.iv or 0))
    return [("Draft prospects", "Draft-eligible players, by NBA Real Value.", draft[:30], "draft"),
            ("NBA free-agent watch", f"Past draft age, under {FA_AGE}, never in the NBA: who an NBA team could sign, by NBA Real Value.",
             fa[:30], "young"),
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


# =================================================================== dashboard (2026-12 redesign)
def hero_block(ctx, L):
    """Best game of the latest night: headshot cut-out on light grey, big name, big figures, score line."""
    d, games, best = last_night(L)
    if not best:
        return ""
    gs, g, s, r = best
    key = L.key_for(r[NAME])
    p = L.players.get(key)
    stem = p.ext.get("headshot") if p else None
    pic = f'<div class="hero-pic">{R.face_img(stem, 160, "hero-img", priority=True)}</div>' if stem else ""
    figs = [(str(r[PTS]), "PTS"), (str(r[REB]), "REB"), (str(r[AST]), "AST"), (f"{r[FGM]}-{r[FGA]}", "FG")]
    figs_html = "".join(f'<div><dt>{lab}</dt><dd>{esc(v)}</dd></div>' for v, lab in figs)

    def side(x, sx):
        txt = f'{ctx.team(L.key, x["n"], dual=True)} <span class="hs">{x["s"]}</span>'
        return f"<b>{txt}</b>" if g.winner == sx else f"<span>{txt}</span>"
    ot = f' <span class="ot">{"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"}</span>' if g.ot else ""
    return (f'<article class="hero{" nopic" if not pic else ""}">{pic}<div class="hero-b">'
            f'<h3 class="hero-name">{ctx.player(L.key, key, r[NAME])} <span class="pill">Best game{" · " + gr_tag(gs, False) if gs is not None else ""}</span></h3>'
            f'<dl class="figs">{figs_html}</dl>'
            f'<p class="hero-score">{side(g.a, "a")} <span class="at">at</span> {side(g.h, "h")}{ot}</p>'
            f'<p class="hero-act"><a href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}">Box score</a></p>'
            f'</div></article>')


def night_strip(ctx, L):
    """Every game of the latest night as a compact score chip; chips wrap, never scroll sideways."""
    d, games, best = last_night(L)
    if not games:
        return ""
    chips = []
    for g in [x for x in L.games if x.d == d]:  # every game of the night, feed errors included
        rows = []
        ot = f'<span class="ot">{"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"}</span>' if g.ot else ""
        for sx in "ah":
            x = g.side(sx)
            wcls = " w" if g.winner == sx else ""
            rows.append(f'<span class="ct{wcls}">{ctx.team(L.key, x["n"], flag=False, dual=True)}{ot if sx == "a" else ""}'
                        f'<a class="cs" href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}" aria-label="{x["s"]}, box score">{x["s"]}</a></span>')
        chips.append(f'<li>{"".join(rows)}</li>')
    return f'<ul class="chips" aria-label="{esc(night_label(d, ctx.site.hub["today"]))}: every game">{"".join(chips)}</ul>'


def season_tiles(ctx, L):
    """PTS, REB, AST, 3PM per-game leaders (3PM last), min games from the data."""
    mg = ctx.site.min_games
    ps = [p for p in L.players.values() if p.rank and (p.rank.get("gp") or 0) >= mg]
    if not ps:
        return ""
    # rank t: [min, pts, reb, oreb, ast, stl, blk, tov, pf, fgm, fga, ftm, fta, fg3m, fg3a]
    out = []
    g = max(ps, key=lambda x: x.gr if x.gr is not None else -99)
    if g.gr is not None:
        out.append(f'<article class="stile">{R.face_img(g.ext.get("headshot"), 52)}<div class="st-b"><b>{g.gr:.2f}</b><span class="st-l">Global Rating</span>'
                   f'<span class="st-n">{ctx.player(L.key, g.key)}</span>'
                   f'<span class="st-t">{ctx.team(L.key, g.team, flag=False, dual=True)}</span></div></article>')
    for lab, idx in (("Points", 1), ("Rebounds", 2), ("Assists", 4), ("3-pointers made", 13)):
        p = max(ps, key=lambda x: (x.rank["t"][idx] / x.rank["gp"], x.gr or 0))
        v = p.rank["t"][idx] / p.rank["gp"]
        face = R.face_img(p.ext.get("headshot"), 52)
        out.append(f'<article class="stile">{face}<div class="st-b"><b>{v:.1f}</b><span class="st-l">{lab} per game</span>'
                   f'<span class="st-n">{ctx.player(L.key, p.key)}</span>'
                   f'<span class="st-t">{ctx.team(L.key, p.team, flag=False, dual=True)}</span></div></article>')
    return R.block(f"Season leaders <small>min. {mg} games</small>", '<div class="stiles">' + "".join(out) + "</div>")


def game_of_night(L, games):
    rows = [t for t in L.teams.values() if t.stand and t.stand.get("gp")]
    order = sorted(rows, key=lambda t: (-t.stand["pct"], -(t.stand["pf"] - t.stand["pa"])))
    top4 = {t.name for t in order[:4]}
    top8 = {t.name for t in order[:8]}
    pct = {t.name: t.stand["pct"] for t in rows}
    best = None
    for n in games:
        if n["a"] in top4 and n["h"] in top4:
            sc = (0, pct[n["a"]] + pct[n["h"]])
            if best is None or sc > best[0]:
                best = (sc, n["id"])
    if best:
        return best[1]
    for n in games:
        if n["a"] in top8 and n["h"] in top8:
            sc = (-abs(pct[n["a"]] - pct[n["h"]]), pct[n["a"]] + pct[n["h"]])
            if best is None or sc > best[0]:
                best = (sc, n["id"])
    return best[1] if best else None


def tonight_cards(ctx, L):
    if not L.next:
        return ""
    d = L.next[0]["d"]
    games = [n for n in L.next if n["d"] == d]
    today = ctx.site.hub["today"]
    label = "Tonight" if d == today else ("Tomorrow" if d == (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat() else R.ddate(d, weekday=True))
    gotn = game_of_night(L, games)
    items = []
    for n in games:
        lines = []
        for sx, pre in (("a", ""), ("h", '<span class="at">at</span> ')):
            t = L.teams.get(n[sx])
            rec = f'<span class="rec">{t.stand["w"]}-{t.stand["l"]}</span>' if t and t.stand else ""
            dots = R.form_dots(L.form(t)) if t else ""
            lines.append(f'<span class="mt">{pre}{ctx.team(L.key, n[sx], flag=False)}{rec}{dots}</span>')
        pill = '<span class="pill">Game of the night</span>' if n["id"] == gotn else ""
        items.append(f'<li{" class=gotn" if pill else ""}>{"".join(lines)}{pill}</li>')
    if gotn:  # the game of the night goes first
        items.sort(key=lambda x: 0 if x.startswith("<li class=gotn") else 1)
    return R.block(f"{esc(label)}: {len(games)} game{'s' if len(games) != 1 else ''}", f'<ul class="mus">{"".join(items)}</ul>')


def watch_teaser(ctx, L, site):
    lists = [x for x in nba_watch_lists(L, site) if x[2]]
    if not lists:
        return ""
    title, _, ps, kind = next((x for x in lists if x[3] == "free"), lists[0])
    lead = last_night(L)[2]
    skip = {L.key_for(lead[3][NAME])} if lead else set()
    pick = [p for p in ps if p.key not in skip][:5]
    if not pick:
        return ""
    rows = []
    for p in pick:
        face = R.face_img(p.ext.get("headshot"), 36) or f'<span class="nof">{ctx.flag(p.flag)}</span>'
        cls = ""
        sub = f"GR {(p.gr or 0):.2f}" if kind == "free" else f"{int(p.age or 0)} years old · GR {(p.gr or 0):.2f}"
        rows.append(f'<li>{face}<span class="wt-n">{ctx.player(L.key, p.key)}<small>{ctx.team(L.key, p.team, flag=False, dual=True)} · {esc(sub)}</small></span>'
                    f'<span class="wt-v{cls}">{R.money_short(p.rv)}</span></li>')
    return R.block(f"NBA watch: {esc(title[0].lower() + title[1:])}",
                   f'<ul class="wtl">{"".join(rows)}</ul>'
                   f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/nba-watch/"))}">NBA watch</a></p>')


def page_dashboard(site, L):
    ctx = R.Ctx(L.path + "/", site)
    d, games, best = last_night(L)
    parts = []
    left = ""
    if best:
        # overtime notes repeat what the score chips already show
        notes = [n for n in notes_for_night(L, d, games, best) if not (n and n[-1] == ")" and isinstance(n[-2], tuple) and n[-2][0] == "g" and isinstance(n[0], tuple) and n[0][0] == "ts")][:3]
        notes_html = "".join(f"<li>{ctx.segs(L.key, n)}</li>" for n in notes)
        left = R.block(esc(night_label(d, site.hub["today"])), hero_block(ctx, L) + night_strip(ctx, L)
                       + (f'<ul class="ln-notes">{notes_html}</ul>' if notes_html else ""), cls="lnb", hid="lead")
    right = tonight_cards(ctx, L)
    parts.append(f'<div class="dtop">{left}{right}</div>')
    parts.append(season_tiles(ctx, L))
    parts.append(movers_block(ctx, L))
    g0 = L.cur_groups()
    stand_html = ""
    if g0:
        merged = {"title": "Standings", "rows": sorted([r for g in g0 for r in g["rows"]], key=lambda r: (-r["pct"], -(r["pf"] - r["pa"]))),
                  "zones": g0[0].get("zones") if len(g0) == 1 else []}
        stand_html = standings_table(ctx, L, merged, limit=10, tid="st10", compact=True, bar=True)
    parts.append('<div class="two">'
                 + R.block("Standings, top 10", stand_html + f'<p class="more-links"><a href="{esc(ctx.url(L.path + "/standings/"))}">Full standings</a>'
                           f'<a href="{esc(ctx.url(L.path + "/schedule/"))}">Schedule and all results</a></p>')
                 + watch_teaser(ctx, L, site) + "</div>")
    season = site.hub["season"]
    lead_name = best[3][NAME] if best else ""
    html = R.page(ctx, title=f"{L.name} today: best game, standings and leaders {season} | HoopsMatic",
                  desc=f"{L.name} {season} daily dashboard: {lead_name + ' had the best game of the latest night, ' if lead_name else ''}plus every score, season leaders, standings and NBA watch.",
                  h1=f"{esc(L.name)} today", body="".join(p for p in parts if p), league=L.key, nav_key="", body_attrs=' class="dash"')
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
                 '<th scope="col" class="ca" data-type="number">FIBA value</th><th scope="col" class="ca" data-type="number">NBA value</th>']
    else:
        heads = ['<th scope="col" class="n">#</th><th scope="col" class="l">Player</th>',
                 '<th scope="col" class="ca" data-type="number">FIBA value</th><th scope="col" class="ca" data-type="number">NBA value</th>']
    heads.append('<th scope="col" class="cb" data-type="number">GR</th><th scope="col" class="cb" data-type="number">Age</th>'
                 '<th scope="col" class="cb">Pos</th><th scope="col" class="cb" data-type="number">NBA seasons</th>')
    tid = "rv"
    table = (f'<div class="tw" data-set="a" id="{tid}"><table class="st sortable"><caption class="sr">{esc(L.name)} Real Value</caption>'
             f'<thead><tr>{"".join(heads)}</tr></thead><tbody>{"".join(rows)}</tbody></table>{R.more_button(tid)}</div>')
    if L.key == "el":
        sub = ("Sorted by International Real Value: what a FIBA club should pay, the number that fits a European club. "
               "NBA Real Value is what an NBA team would pay for the same production.")
    else:
        sub = ("Sorted by NBA Real Value: what an NBA team would pay for this production. "
               "International Real Value is what a FIBA club would pay.")
    body = table + '<p class="note">Open a player for the full breakdown, step by step.</p>'
    season = site.hub["season"]
    html = R.page(ctx, title=f"{L.name} Real Value {season}: what every player is worth | HoopsMatic",
                  desc=f"{L.name} {season} players priced in dollars: NBA Real Value and International Real Value, with Global Rating, age and NBA seasons.",
                  h1=f"{esc(L.name)} Real Value", body=body, sub=esc(sub), league=L.key, nav_key="real-value/")
    if L.key == "gl":
        # NBA Real Value is the default sort: mark it and swap the two value columns
        html = html.replace('<th scope="col" class="ca" data-type="number">FIBA value</th><th scope="col" class="ca" data-type="number">NBA value</th>',
                            '<th scope="col" class="ca" data-type="number">FIBA value</th><th scope="col" class="ca" data-type="number" aria-sort="descending">NBA value</th>')
    else:
        html = html.replace('<th scope="col" class="ca" data-type="number">FIBA value</th>',
                            '<th scope="col" class="ca" data-type="number" aria-sort="descending">FIBA value</th>', 1)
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


def former_nba_teams(p):
    """NBA teams a player has been with, as nicknames, oldest first: the Career Map's NBA
    stops; when it has none (a player it doesn't list), his salary history's teams."""
    teams = []
    for y, t in p.ext.get("nba_stops") or []:
        st = R.short_team(t)
        if st not in teams:
            teams.append(st)
    if not teams:
        for season, abbrs, sal in (p.ext.get("salary") or {}).get("rows", []):
            for a in str(abbrs or "").split(","):
                t = era_team(a.strip(), season) if a.strip() else None
                st = R.short_team(t) if t else ""
                if st and st not in teams:
                    teams.append(st)
    return teams


def watch_table(ctx, L, kind, ps, tid, limit=15):
    """NBA watch list as a table: # and Player first, the list's own columns after.
    Rows past `limit` are rendered hidden behind a same-page "Show all"."""
    # phones show the "a" columns; "b" columns sit behind "More stats"
    heads = {"free": [("GR", "a"), ("NBA seasons", "a"), ("Last call-up", "b")],
             "deal": [("GR", "b"), ("NBA team", "b"), ("Deal", "b"), ("Paid", "a"), ("Worth", "a")],
             "young": [("Age", "a"), ("GR", "b"), ("FIBA value", "a"), ("NBA value", "b")],
             "draft": [("Age", "a"), ("GR", "b"), ("FIBA value", "a"), ("NBA value", "b")],
             "former": [("GR", "a"), ("No. of teams", "a"), ("NBA teams", "b"), ("NBA seasons", "a")]}[kind]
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
        elif kind in ("young", "draft"):
            vals = [str(int(p.age or 0)), gr, R.money(p.iv), R.money(p.rv)]
        else:
            teams = former_nba_teams(p)
            vals = [gr, str(len(teams)) if teams else "–", esc(", ".join(teams)), str(p.nba_exp or 0)]
        for (lab, st), v in zip(heads, vals):
            v, cls = (v if isinstance(v, tuple) else (v, ""))
            wrap = " w" if lab in ("NBA teams", "Last call-up") else ""
            cells.append(f'<td class="c{st}{cls}{wrap}">{v}</td>')
        hid = " hidden" if i > limit else ""
        rows.append(f'<tr{hid}><td class="rk">{i}</td><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}'
                    f'<small>{ctx.team(L.key, p.team, flag=False)}</small></th>{"".join(cells)}</tr>')
    if not rows:
        return ""
    # a wrapping text column (team list, call-up) is left-aligned: its header too
    hs = '<th scope="col" class="rk">#</th><th scope="col" class="l">Player</th>' + "".join(
        f'<th scope="col" class="c{st}{" w" if lab in ("NBA teams", "Last call-up") else ""}">{esc(lab)}</th>' for lab, st in heads)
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


CITY_SLUG = {"Atlanta Hawks": "atlanta", "Boston Celtics": "boston", "Brooklyn Nets": "brooklyn", "Charlotte Hornets": "charlotte",
             "Chicago Bulls": "chicago", "Cleveland Cavaliers": "cleveland", "Dallas Mavericks": "dallas", "Denver Nuggets": "denver",
             "Detroit Pistons": "detroit", "Golden State Warriors": "golden-state", "Houston Rockets": "houston",
             "Indiana Pacers": "indiana", "LA Clippers": "la-clippers", "Los Angeles Clippers": "la-clippers",
             "Los Angeles Lakers": "la-lakers", "Memphis Grizzlies": "memphis", "Miami Heat": "miami", "Milwaukee Bucks": "milwaukee",
             "Minnesota Timberwolves": "minnesota", "New Orleans Pelicans": "new-orleans", "New York Knicks": "new-york",
             "Oklahoma City Thunder": "oklahoma-city", "Orlando Magic": "orlando", "Philadelphia 76ers": "philadelphia",
             "Phoenix Suns": "phoenix", "Portland Trail Blazers": "portland", "Sacramento Kings": "sacramento",
             "San Antonio Spurs": "san-antonio", "Toronto Raptors": "toronto", "Utah Jazz": "utah", "Washington Wizards": "washington"}
SEASON_START = "2026-10-01"


def team_rows(L, t):
    """Alberto's rows for this team (per-team totals), each with its Player."""
    out = []
    for row in L.raw["teams"][t.name]["players"]:
        p = L.players.get(L.key_for(row["name"]))
        if p:
            out.append((p, row))
    return out


def team_value(L, t):
    """NBA value of the roster: players still on this team only (as on Alberto's standings)."""
    cur = {str(r.get("id")): r.get("team") for r in L.raw["rank"]}
    s, anyv = 0.0, False
    for row in L.raw["teams"][t.name]["players"]:
        if row.get("rv") is None:
            continue
        if cur.get(str(row.get("id"))) not in (None, t.name):
            continue
        s += row["rv"]
        anyv = True
    return s if anyv else None


def team_pg(t):
    gp = len(t.games)
    if not gp:
        return None
    pf = sum(g.side(sd)["s"] for g, sd in t.games)
    pa = sum(g.side("h" if sd == "a" else "a")["s"] for g, sd in t.games)
    return pf / gp, pa / gp


def team_tiles(ctx, L, t):
    gp = len(t.games)
    res = ["W" if g.winner == sd else "L" for g, sd in t.games]
    w = res.count("W")
    s = t.stand or {}
    pg = team_pg(t)
    tiles = []
    place = ""
    if t.place and s:
        grp = (t.group or {}).get("title", "")
        sub = grp.split(" · ")[-1] if " · " in grp else ""
        place = R.ordinal(t.place) + (f" in {sub}" if sub else "")
    tiles.append(("Record" + (f" · {place}" if place else ""), f"{w}-{gp - w}", ""))
    if pg:
        net = pg[0] - pg[1]
        tiles.append(("Net per game", f"{'+' if net > 0 else '−' if net < 0 else ''}{abs(net):.1f}", " up" if net > 0 else " down" if net < 0 else ""))
        others = [team_pg(x) for x in L.teams.values()]
        others = [o for o in others if o]
        rf = 1 + sum(1 for o in others if o[0] > pg[0] + 1e-9)
        ra = 1 + sum(1 for o in others if o[1] < pg[1] - 1e-9)
        tiles.append((f"Points for · {R.ordinal(rf)}", f"{pg[0]:.1f}", ""))
        tiles.append((f"Points against · {R.ordinal(ra)}", f"{pg[1]:.1f}", ""))
    if s.get("home") or s.get("away"):
        tiles.append(("Home · away", f"{esc(s.get('home', '—'))} · {esc(s.get('away', '—'))}", ""))
    else:
        hw = sum(1 for (g, sd), r in zip(t.games, res) if sd == "h" and r == "W")
        hg = sum(1 for g, sd in t.games if sd == "h")
        aw = w - hw
        tiles.append(("Home · away", f"{hw}-{hg - hw} · {aw}-{gp - hg - aw}", ""))
    if res:
        k = 1
        while k < len(res) and res[-k - 1] == res[-1]:
            k += 1
        tiles.append(("Streak · last 10", f"{res[-1]}{k}{R.form_dots(''.join(res[-10:]))}", " up" if res[-1] == "W" else " down"))
    return '<div class="tiles">' + "".join(
        f'<div class="tile{cls}"><b>{v}</b><span>{esc(lab)}</span></div>' for lab, v, cls in tiles) + "</div>"


def margin_chart(ctx, L, t):
    """One bar per game in date order: up = win margin, down = loss margin. Each bar links to its box score."""
    if not t.games:
        return ""
    H, MID, SLOT = 120, 60, 10
    rows = []
    for g, sd in t.games:
        oth = "h" if sd == "a" else "a"
        m = g.side(sd)["s"] - g.side(oth)["s"]
        rows.append((g, sd, oth, m))
    top = max(10, max(abs(r[3]) for r in rows))
    n = max(len(rows), 16)
    W = n * SLOT
    bars = []
    for i, (g, sd, oth, m) in enumerate(rows):
        h = max(2.0, abs(m) / top * (MID - 4))
        y = MID - h if m > 0 else MID
        opp = g.side(oth)["n"]
        lab = (f"{R.ddate(g.d)}: {'W' if m > 0 else 'L'} {g.side(sd)['s']}-{g.side(oth)['s']} "
               f"{'vs' if sd == 'h' else 'at'} {opp}. Box score")
        href = ctx.url(f"{L.path}/game/{g.id}/")
        bars.append(f'<a href="{esc(href)}" aria-label="{esc(lab)}"><rect class="hit" x="{i * SLOT}" y="0" width="{SLOT}" height="{H}"/>'
                    f'<rect class="{"bw" if m > 0 else "bl"}" x="{i * SLOT + 1.5}" y="{y:.1f}" width="{SLOT - 3}" height="{h:.1f}" rx="1"/></a>')
    svg = (f'<svg class="mc-svg" viewBox="0 0 {W} {H}" preserveAspectRatio="none" width="100%" height="{H}" role="group" '
           f'aria-label="{esc(t.name)} margin in every game, oldest first">'
           f'<rect class="zero" x="0" y="{MID - .5}" width="{W}" height="1"/>{"".join(bars)}</svg>')
    best = max(rows, key=lambda r: r[3])
    worst = min(rows, key=lambda r: r[3])
    cap = []
    if best[3] > 0:
        cap.append(f'Biggest win <b class="up">+{best[3]}</b> {"vs" if best[1] == "h" else "at"} {ctx.team(L.key, best[0].side(best[2])["n"], flag=False)}')
    if worst[3] < 0:
        cap.append(f'worst loss <b class="down">−{-worst[3]}</b> {"vs" if worst[1] == "h" else "at"} {ctx.team(L.key, worst[0].side(worst[2])["n"], flag=False)}')
    if cap:
        cap[0] = cap[0][0].upper() + cap[0][1:]
    scale = f'<span class="mc-y" aria-hidden="true"><i>+{top}</i><i>0</i><i>−{top}</i></span>'
    return (f'<div class="mc"><div class="mc-plot">{scale}{svg}</div>'
            f'<p class="mc-cap">{", ".join(cap)}{"." if cap else ""} Tap a bar for the box score.</p></div>')


def team_leaders(ctx, L, t):
    rows = [(p, r) for p, r in team_rows(L, t) if r.get("gp")]
    if not rows:
        return ""
    floor = min(3, max(r["gp"] for _, r in rows))
    elig = [(p, r) for p, r in rows if r["gp"] >= floor]
    tiles = []
    for lab, idx in (("Points per game", 1), ("Rebounds per game", 2), ("Assists per game", 4)):
        p, r = max(elig, key=lambda x: (x[1]["t"][idx] / x[1]["gp"], x[1]["gp"]))
        tiles.append((p, f"{r['t'][idx] / r['gp']:.1f}", lab))
    gr = [(p, r) for p, r in rows if r.get("gr") is not None]
    if gr:
        p, r = max(gr, key=lambda x: x[1]["gr"])
        tiles.append((p, f"{r['gr']:.2f}", "Best Global Rating"))
    out = []
    for p, v, lab in tiles:
        face = R.face_img(p.ext.get("headshot"), 44)
        out.append(f'<div class="ltile">{face}<div class="lt-b"><b>{v}</b><span class="lt-l">{esc(lab)}</span>'
                   f'<span class="lt-n">{ctx.player(L.key, p.key)}</span></div></div>')
    return '<div class="ltiles">' + "".join(out) + "</div>"


def roster_table(ctx, L, t):
    rows = sorted(team_rows(L, t), key=lambda x: (-(x[1].get("gr") if x[1].get("gr") is not None else -1), -(x[1].get("gp") or 0)))
    vals = []
    for p, r in rows:
        gp = r.get("gp") or 0
        tt = r.get("t") or [0] * 15
        per = [tt[0] / gp, tt[1] / gp, tt[2] / gp, tt[4] / gp] if gp else [None] * 4
        vals.append((p, r, gp, per))
    # leaders per column (tint)
    cols = {"GP": [v[2] for v in vals], "MIN": [v[3][0] or 0 for v in vals], "PTS": [v[3][1] or 0 for v in vals],
            "REB": [v[3][2] or 0 for v in vals], "AST": [v[3][3] or 0 for v in vals],
            "GR": [v[1].get("gr") or 0 for v in vals], "NBA": [v[1].get("rv") or 0 for v in vals], "FIBA": [v[1].get("iv") or 0 for v in vals]}
    best = {k: max(c, default=0) for k, c in cols.items()}

    def td(k, val, txt, cls):
        top = " top" if best[k] and val == best[k] else ""
        return f'<td class="{cls}{top}" data-value="{val}">{txt}</td>'
    body = []
    for i, (p, r, gp, per) in enumerate(vals, 1):
        now = f" · now {ctx.team(L.key, p.team, flag=False)}" if p.team != t.name else ""
        gr = r.get("gr")
        body.append(
            f'<tr><td class="rk cb">{i}</td><th scope="row" class="l">{ctx.player(L.key, p.key, flag=True)}<small>{esc(R.pos_name(p.pos) if p.pos else "")}{now}</small></th>'
            + td("GP", gp, gp, "cb")
            + td("MIN", per[0] or 0, R.f1(per[0]), "cb") + td("PTS", per[1] or 0, R.f1(per[1]), "ca")
            + td("REB", per[2] or 0, R.f1(per[2]), "ca") + td("AST", per[3] or 0, R.f1(per[3]), "ca")
            + td("GR", gr or 0, "—" if gr is None else f"{gr:.2f}", "ca")
            + td("NBA", r.get("rv") or 0, R.money(r.get("rv")), "cb") + td("FIBA", r.get("iv") or 0, R.money(r.get("iv")), "cb")
            + "</tr>")
    tid = "roster"
    heads = ('<th scope="col" class="rk cb">#</th><th scope="col" class="l">Player</th>'
             '<th scope="col" class="cb" data-type="number">GP</th><th scope="col" class="cb" data-type="number">MIN</th>'
             '<th scope="col" class="ca" data-type="number">PTS</th><th scope="col" class="ca" data-type="number">REB</th>'
             '<th scope="col" class="ca" data-type="number">AST</th><th scope="col" class="ca" data-type="number" aria-sort="descending">GR</th>'
             '<th scope="col" class="cb" data-type="number">NBA value</th><th scope="col" class="cb" data-type="number">FIBA value</th>')
    return (f'<div class="tw" data-set="a" id="{tid}"><table class="st sortable roster"><caption class="sr">{esc(t.name)} roster, per game</caption>'
            f'<thead><tr>{heads}</tr></thead><tbody>{"".join(body)}</tbody></table>{R.more_button(tid)}</div>')


def team_games(ctx, L, t):
    res = []
    for g, sd in reversed(t.games):
        oth = "h" if sd == "a" else "a"
        win = g.winner == sd
        ot = f' <span class="ot">{"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"}</span>' if g.ot else ""
        res.append(f'{R.time_tag(g.d)} · <a class="wl {"w" if win else "l"}" href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}" '
                   f'aria-label="{"Win" if win else "Loss"} {g.side(sd)["s"]}-{g.side(oth)["s"]}, box score">{"W" if win else "L"} {g.side(sd)["s"]}-{g.side(oth)["s"]}</a>'
                   f'{ot} {"vs" if sd == "h" else "at"} {ctx.team(L.key, g.side(oth)["n"], flag=False)}')
    ups = []
    for n in t.next:
        home = n["h"] == t.name
        opp = n["a"] if home else n["h"]
        o = L.teams.get(opp)
        rec = f' <span class="rec">{o.stand["w"]}-{o.stand["l"]}</span>' if o and o.stand else ""
        ups.append(f'{R.time_tag(n["d"])} · {"vs" if home else "at"} {ctx.team(L.key, opp, flag=False)}{rec}')

    def lst(items, tid, n, what):
        if not items:
            return '<p class="note">None.</p>'
        lis = "".join(f'<li{" hidden" if i >= n else ""}>{x}</li>' for i, x in enumerate(items))
        more = f'<div class="tbtns">{R.show_all(tid, len(items), what)}</div>' if len(items) > n else ""
        return f'<div class="glist" id="{tid}"><ul class="gl8">{lis}</ul>{more}</div>'
    left = R.block(f"Results ({len(res)})", lst(res, "res", 8, "results"))
    right = R.block(f"Schedule ({len(ups)})", lst(ups, "sch", 5, "games")) if ups else R.block("Schedule", '<p class="note">No games left in the data.</p>')
    return f'<div class="two">{left}{right}</div>'


def roster_numbers(ctx, site, L, t):
    cur = [p for p in t.players if p.team == t.name]
    items = []
    v = team_value(L, t)
    items.append(("NBA value of the roster", R.money(v) if v is not None else "—"))
    former = [p for p in cur if p.nba_exp > 0 or p.ext.get("nba_stops")]
    items.append(("Former NBA players", str(len(former))))
    nats = {}
    for p in cur:
        if p.flag:
            nats.setdefault(p.flag, [p.nat or p.flag, 0])[1] += 1
    flags = "".join(f'<span class="nat" role="img" aria-label="{esc(n)}: {c}">{ctx.flag(code)}{c}</span>'
                    for code, (n, c) in sorted(nats.items(), key=lambda x: (-x[1][1], x[1][0])))
    items.append(("Nationalities", f'<span class="nats">{flags}</span>'))
    ages = [p.age for p in cur if p.age]
    if ages:
        items.append(("Average age", f"{sum(ages) / len(ages):.1f}"))
    if L.key == "gl":
        parent = (site.src.careermap.get("affiliates") or {}).get(t.name)
        if parent:
            nslug = slugify(parent)
            if nslug in (site.src.gleague.get("nba_teams") or {}):
                # Worker contract: a main#main link to /g-league/nba-teams/ with the parent club's name as its text
                items.append(("NBA parent club", f'<a href="{esc(R.HM)}/g-league/nba-teams/{esc(nslug)}/">{esc(parent)}</a>'))
            else:
                items.append(("NBA parent club", esc(parent)))
        deals = {"Two-way": 0, "Standard": 0, "10-day": 0}
        for p in cur:
            if p.ext.get("nba_deal"):
                st = DEAL_SHORT.get(((p.ext.get("contract") or {}).get("st") or "").upper(), "Standard")
                deals[st] += 1
        nd = sum(deals.values())
        parts = [f"{c} {k.lower()}" for k, c in deals.items() if c]
        items.append(("On NBA deals", f"{nd}" + (f" ({', '.join(parts)})" if parts else "")))
        cus = []
        for p in t.players:
            for c in (p.ext.get("gleague") or {}).get("cu", []):
                if c[0] >= SEASON_START:
                    cus.append((c[0], p, c[2]))
        cus.sort(key=lambda x: x[0], reverse=True)
        if cus:  # the line only appears once the team has a call-up this season
            txt = "; ".join(f"{ctx.player(L.key, p.key)} ({esc(R.ddate(d))}, {esc(R.short_team(nt))})" for d, p, nt in cus)
            items.append(("Call-ups this season", f"{len(cus)}: {txt}"))
    dl = "".join(f'<div><dt>{esc(k)}</dt><dd>{v}</dd></div>' for k, v in items)
    return R.block("Roster in numbers", f'<dl class="rin">{dl}</dl>')


def team_elsewhere(ctx, site, L, t):
    lines = []

    def line(label, html):
        lines.append(f'<li><span class="k">{esc(label)}</span><span class="v">{html}</span></li>')
    club = (site.src.careermap.get("clubs") or {}).get(t.name)
    if club:
        line("Career Map", f'<a href="{esc(R.HM)}/nba-career-map/teams.html?club={esc(quote_q(club))}">Every NBA player who passed through {esc(t.name)}</a>')
    if L.key == "gl":
        glt = (site.src.gleague.get("teams") or {}).get(t.name)
        if glt:
            line("G League", f'<a href="{esc(R.HM)}/g-league/{esc(glt)}">{esc(t.name)} assignments and call-ups</a>')
        parent = (site.src.careermap.get("affiliates") or {}).get(t.name)
        cs = CITY_SLUG.get(parent or "")
        if cs:
            line("Roster Manager", f'<a href="{esc(R.HM)}/roster/{esc(cs)}">{esc(parent)} roster</a>')
    return R.block("Elsewhere on HoopsMatic", f'<ul class="else">{"".join(lines)}</ul>') if lines else ""


def page_team(site, L, t):
    ctx = R.Ctx(t.url, site)
    gp = len(t.games)
    w = sum(1 for g, sd in t.games if g.winner == sd)
    pg = team_pg(t) or (0, 0)
    top = ""
    mc = margin_chart(ctx, L, t)
    ld = team_leaders(ctx, L, t)
    if mc or ld:
        top = ('<div class="tm-top">' + (R.block("Game by game", mc, cls="mcb") if mc else "")
               + (R.block("Team leaders", ld, cls="ldb") if ld else "") + "</div>")
    body = (team_tiles(ctx, L, t) + top
            + R.block("Roster", roster_table(ctx, L, t))
            + team_games(ctx, L, t)
            + '<div class="two">' + roster_numbers(ctx, site, L, t) + team_elsewhere(ctx, site, L, t) + "</div>")
    season = site.hub["season"]
    h1 = f'{ctx.flag(t.flag, "flb")}{esc(t.name)}'
    html = R.page(ctx, title=f"{t.name} {season} {L.name} record, roster and results | HoopsMatic",
                  desc=f"{t.name} in the {L.name} {season}: {w}-{gp - w}, {pg[0]:.1f} points per game, roster with Global Rating, NBA value and FIBA value, every result and the games still to play.",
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
    st = [f"International Real Value is what a FIBA club should pay him: {R.money(p.iv)}.",
          f"It starts from the same production priced in the European market ({R.money(gross)} for a full role) "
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
        sents.append(f"FIBA value prices the same play for a FIBA club at about {elmin:.0f} EuroLeague minutes{pr}: {R.money(p.iv)}.")
    out.append("".join(f"<p>{esc(x)}</p>" for x in sents[:3]))
    return f'<details class="calc"><summary>How it\'s calculated</summary>{"".join(out)}</details>'


# =================================================================== player Career and Salary modules
CITY_FULL = {"Atlanta": "Atlanta Hawks", "Boston": "Boston Celtics", "Brooklyn": "Brooklyn Nets", "Charlotte": "Charlotte Hornets",
             "Chicago": "Chicago Bulls", "Cleveland": "Cleveland Cavaliers", "Dallas": "Dallas Mavericks", "Denver": "Denver Nuggets",
             "Detroit": "Detroit Pistons", "Golden State": "Golden State Warriors", "Houston": "Houston Rockets", "Indiana": "Indiana Pacers",
             "LA Clippers": "LA Clippers", "L.A. Clippers": "LA Clippers", "LA Lakers": "Los Angeles Lakers", "L.A. Lakers": "Los Angeles Lakers",
             "Memphis": "Memphis Grizzlies", "Miami": "Miami Heat", "Milwaukee": "Milwaukee Bucks", "Minnesota": "Minnesota Timberwolves",
             "New Orleans": "New Orleans Pelicans", "New York": "New York Knicks", "Oklahoma City": "Oklahoma City Thunder",
             "Orlando": "Orlando Magic", "Philadelphia": "Philadelphia 76ers", "Phoenix": "Phoenix Suns", "Portland": "Portland Trail Blazers",
             "Sacramento": "Sacramento Kings", "San Antonio": "San Antonio Spurs", "Toronto": "Toronto Raptors", "Utah": "Utah Jazz",
             "Washington": "Washington Wizards"}
ABBR = {"ATL": "Atlanta Hawks", "BKN": "Brooklyn Nets", "BOS": "Boston Celtics", "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls",
        "CLE": "Cleveland Cavaliers", "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
        "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers", "LAC": "LA Clippers",
        "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies", "MIA": "Miami Heat", "MIL": "Milwaukee Bucks",
        "MIN": "Minnesota Timberwolves", "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
        "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns", "POR": "Portland Trail Blazers",
        "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs", "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards"}
CUR_SEASON = "2026-27"
_resolve_stats = {"linked": 0, "plain": 0, "plain_names": set()}


def era_team(abbr, season):
    """Salary-sheet abbreviation + season ("2007-08") -> the team's name in that season."""
    y = int(season[:4])
    if abbr == "OKC" and y < 2008:
        return "Seattle SuperSonics"
    if abbr == "BKN" and y < 2012:
        return "New Jersey Nets"
    if abbr == "NOP" and y < 2013:
        return "New Orleans Hornets"
    if abbr == "CHA" and 2004 <= y < 2014:
        return "Charlotte Bobcats"
    if abbr == "MEM" and y < 2001:
        return "Vancouver Grizzlies"
    if abbr == "WAS" and y < 1997:
        return "Washington Bullets"
    return ABBR.get(abbr, abbr)


def nba_team_link(name):
    return f'<a href="{esc(R.HM)}/nba-career-map/teams.html?team={esc(quote_q(name))}">{esc(name)}</a>'


def club_link(ctx, site, name):
    """League Hub team page, else the Career Map club page, else the Career Map NBA team page; plain text if none."""
    cm = site.src.careermap
    by_cm = getattr(site, "_cm_to_team", None)
    if by_cm is None:
        by_cm = {}
        for L in site.leagues.values():
            for t in L.teams.values():
                by_cm[t.name] = t
        for el_name, cm_name in (cm.get("clubs") or {}).items():
            t = site.leagues["el"].teams.get(el_name)
            if t:
                by_cm.setdefault(cm_name, t)
        site._cm_to_team = by_cm
    t = by_cm.get(name)
    if t:
        _resolve_stats["linked"] += 1
        return f'<a href="{esc(ctx.url(t.url))}">{esc(name)}</a>'
    if name in site.src.nba_names:
        _resolve_stats["linked"] += 1
        return nba_team_link(name)
    if name in set(cm.get("cm_clubs") or []):
        _resolve_stats["linked"] += 1
        return f'<a href="{esc(R.HM)}/nba-career-map/teams.html?club={esc(quote_q(name))}">{esc(name)}</a>'
    _resolve_stats["plain"] += 1
    _resolve_stats["plain_names"].add(name)
    return esc(name)


def _season(y):
    return f"{y}-{(y + 1) % 100:02d}"


def _career_part(part):
    """One Career Map span -> seasons. A stint X-Y runs from season X-(X+1) to season (Y-1)-Y."""
    part = part.strip()
    m = re.fullmatch(r"(\d{4})\s*[–-]\s*(\d{4}|\d{2}|present|presesnt|now)", part, re.I)
    if not m:
        return part  # a single year ("2025") is ambiguous: keep the year
    a, b = int(m.group(1)), m.group(2).lower()
    if not b.isdigit():
        return f"{_season(a)} to now"
    end = int(b) if len(b) == 4 else (a // 100) * 100 + int(b)
    if end < a:
        end += 100
    if end <= a:
        return str(a)  # "2023-2023": ambiguous, keep the year
    if len(b) == 2 and end == a + 1:
        return _season(a)  # already a season ("2024-25")
    first, last = _season(a), _season(end - 1)
    return first if first == last else f"{first} to {last}"


def career_years(y):
    y = (y or "").strip()
    if not y:
        return ""
    return ", ".join(_career_part(x) for x in re.split(r"[,;]", y) if x.strip())


_AFF = {}
_span_stats = {"contain": [], "offseason": [], "absorbed": 0, "bare": 0, "bare_fixed": 0, "merged": 0, "dated": 0, "merge_mixed": []}


def _date_season(d):
    """A date before July 1 of year Y falls in season (Y-1)-Y; July 1 or later in Y-(Y+1)."""
    y, m = int(d[:4]), int(d[5:7])
    return y if m >= 7 else y - 1


# first game of each league's season, by the year it starts in: {2026: {"nba": "2026-10-20", "gl": ...}}.
# NBA: the first regular-season game in nba-editorial-bots' schedule file, saved daily as
# data/sources/nbaschedule.json. G League: the first game in hub-data.json. Filled at build time;
# a season with no date falls back to October 15.
SEASON_OPENERS = {}
_KIND = {}  # club name -> "nba" | "gl"


def _end_season(d, team=""):
    """A stint that ends before its league's first game of the season starting in year Y last played
    season (Y-1)-Y (he left in the offseason); on or after that date it reached Y-(Y+1).
    NBA and G League clubs use their league's own opener; every other club uses October 15."""
    y = int(d[:4])
    cut = SEASON_OPENERS.get(y, {}).get(_KIND.get(team, ""), f"{y}-10-15")
    return y if d >= cut else y - 1


def _stop_span(years, sd, ed, who="", team=""):
    """Career Map years (+ ledger start/end dates) -> {s, e ('now' allowed), year, raw}. s/e are season start years."""
    y = (years or "").strip()
    sp = {"s": None, "e": None, "year": None, "raw": None}
    if re.search(r"[,;]", y):
        sp["raw"] = y
        return sp
    m = re.fullmatch(r"(\d{4})\s*[–-]\s*(\d{4}|\d{2}|present|presesnt|now)", y, re.I)
    if m:
        a, b = int(m.group(1)), m.group(2).lower()
        if not b.isdigit():
            sp["s"], sp["e"] = a, "now"
        else:
            end = int(b) if len(b) == 4 else (a // 100) * 100 + int(b)
            if end < a:
                end += 100
            if len(b) == 2 and end == a + 1:
                sp["s"] = sp["e"] = a
            elif end > a:
                sp["s"], sp["e"] = a, end - 1
            else:
                sp["year"] = a
    elif re.fullmatch(r"\d{4}", y):
        sp["year"] = int(y)
    elif y:
        sp["raw"] = y
    if sd:
        sp["s"] = _date_season(sd)
    if ed and sp["e"] != "now":
        sp["e"] = _end_season(ed, team)
    if sp["year"] is not None:
        Y = sp["year"]
        _span_stats["bare"] += 1
        # a stint inside calendar year Y: a start on/after July 1 Y puts all of it in Y-(Y+1);
        # an end before July 1 Y puts all of it in (Y-1)-Y. Anything else stays the bare year.
        if sp["e"] is not None and sp["s"] is None:
            sp["e"] = None
        if sp["s"] == Y and sp["e"] is None:
            sp["e"] = Y
        if ed and ed < f"{Y}-07-01" and sp["s"] is None:  # left before July 1 of Y: all of it in (Y-1)-Y
            sp["s"] = sp["e"] = Y - 1
        if sp["s"] is not None and sp["e"] is not None:
            sp["year"] = None
            _span_stats["bare_fixed"] += 1
        else:
            sp["s"] = sp["e"] = None
    if sd or ed:
        _span_stats["dated"] += 1
    if sp["s"] is not None and sp["e"] not in (None, "now") and sp["e"] < sp["s"]:
        if sd and ed:  # joined and left in the same offseason: no season played, keep the calendar year
            sp.update(s=None, e=None, year=int(ed[:4]))
            _span_stats["offseason"].append(f"{who}: {sd}..{ed}")
        else:
            sp["e"] = sp["s"]
    return sp


def _span_text(sp):
    if sp["raw"] is not None:
        return career_years(sp["raw"])
    if sp["year"] is not None:
        y1, y2 = sp["year"], sp.get("year2") or sp["year"]
        return str(y1) if y1 == y2 else f"{y1} to {y2}"
    if sp["s"] is None:
        return ""
    if sp["e"] == "now":
        return f"{_season(sp['s'])} to now"
    a, b = _season(sp["s"]), _season(sp["e"] if sp["e"] is not None else sp["s"])
    return a if a == b else f"{a} to {b}"


def _covers(a, b):
    """True when stint a's seasons include both seasons bare year b could mean ((Y-1)-Y and Y-(Y+1))."""
    if a["s"] is None or b["year"] is None or a["raw"] is not None or b["raw"] is not None:
        return False
    Y = b["year"]
    return a["s"] <= Y - 1 and (a["e"] == "now" or (a["e"] is not None and a["e"] >= Y))


def _club_key(name):
    n = norm_name(name)
    return "los angeles " + n[3:] if n.startswith("la ") else n


def _seasons(sp):
    """(first, last) season start years a row covers for sure; a bare year Y is (Y, Y-1) style: see caller."""
    if sp.get("raw2") or sp["raw"] is not None:
        return None
    if sp["s"] is not None:
        return sp["s"], (int(CUR_SEASON[:4]) if sp["e"] == "now" else (sp["e"] if sp["e"] is not None else sp["s"]))
    return None


def _containment_check(out, who):
    """Flag a row whose span strictly contains a different club's stint (an NBA team and its own
    G League affiliate may overlap). A bare year Y counts as inside when both seasons it could mean are."""
    aff = {_club_key(k): _club_key(v) for k, v in (_AFF or {}).items()}
    for sa, ta, _ in out:
        A = _seasons(sa)
        if not A or sa.get("loan"):
            continue
        for sb, tb, _ in out:
            if sb.get("loan"):  # the Career Map marks loans; they sit inside the parent club's stint by design
                continue
            if tb == ta or aff.get(_club_key(tb)) == _club_key(ta) or aff.get(_club_key(ta)) == _club_key(tb):
                continue
            B = _seasons(sb)
            if B:
                lo, hi = B
            elif sb["year"] is not None and not sb.get("raw2") and sb["raw"] is None:
                lo, hi = sb["year"] - 1, sb.get("year2") or sb["year"]
            else:
                continue
            if A[0] < lo and hi < A[1]:
                _span_stats["contain"].append(f"{who}: {ta} {_span_text(sa)} contains {tb} {_span_text(sb)}")


def _calendar_range(years):
    """Calendar years a Career Map span covers: '2014–2016' -> (2014, 2016), '2024–25' -> (2024, 2025),
    '2026–present' -> (2026, 9999), '2025' -> (2025, 2025). Unreadable -> nothing matches."""
    ys = [int(x) for x in re.findall(r"\d{4}", years or "")]
    if not ys:
        return 1, 0
    m = re.search(r"(\d{4})\s*[–-]\s*(\d{2})(?!\d)", years or "")
    hi = max(ys + ([ys[0] // 100 * 100 + int(m.group(2))] if m else []))
    if re.search(r"present|presesnt|now", years or "", re.I):
        hi = 9999
    return min(ys), hi


def career_spans(stops, ledger, who=""):
    """Chronological [(text, team, country)]: ledger dates applied, back-to-back stops at one club merged."""
    used = set()

    used_end, used_start = set(), set()  # a move ends the "from" stint and starts the "to" stint: one use each

    def take(pred, used):
        for k in range(len(ledger) - 1, -1, -1):  # newest move first
            t = ledger[k]
            if k not in used and pred(t):
                used.add(k)
                return t[0]
        return None
    # dated moves go to the NEWEST stint at that club whose own years contain the date,
    # so a 2026 move never lands on an earlier stint at the same club
    dates = {}
    for i in range(len(stops) - 1, -1, -1):
        years, team = stops[i][0], stops[i][1]
        if not team:
            continue
        nt = norm_name(team)
        lo, hi = _calendar_range(years)
        current = hi == 9999  # a stint the Career Map lists as current has no end date
        ed = None if current else take(lambda t: norm_name(t[1]) == nt and lo <= int(t[0][:4]) <= hi, used_end)
        sd = take(lambda t: norm_name(t[2]) == nt and lo <= int(t[0][:4]) <= hi and (ed is None or t[0] <= ed), used_start)
        dates[i] = (sd, ed)
    out = []
    for i, st in enumerate(stops):
        years, team, country = st[:3]
        if not team:
            continue
        sd, ed = dates.get(i, (None, None))
        sp = _stop_span(years, sd, ed, f"{who} {team}", team)
        sp["loan"] = len(st) > 3 and bool(st[3])
        if out and out[-1][1] == team:
            pv = out[-1][0]
            _span_stats["merged"] += 1
            if pv["s"] is not None and sp["s"] is not None:
                pv["s"] = min(pv["s"], sp["s"])
                pv["e"] = "now" if "now" in (pv["e"], sp["e"]) else max(pv["e"], sp["e"])
            elif _covers(pv, sp) or _covers(sp, pv):
                if pv["year"] is not None:  # the bare year sits inside the other stint either way
                    pv.update(s=sp["s"], e=sp["e"], year=None)
                _span_stats["absorbed"] += 1
            elif pv["year"] is not None and sp["year"] is not None:
                pv["year2"] = sp["year"]
            else:  # mixed formats: keep both texts, oldest first
                _span_stats["merge_mixed"].append(f"{who}: {team}")
                pv["raw2"] = (pv.get("raw2") or [_span_text(pv)]) + [_span_text(sp)]
            continue
        out.append([sp, team, country])
    _containment_check(out, who)
    res = []
    for sp, team, country in out:
        res.append((", ".join(sp["raw2"]) if sp.get("raw2") else _span_text(sp), team, country))
    return res


def career_module(ctx, site, p):
    cm = p.ext.get("careermap")
    stops = (cm or {}).get("stops") or []
    if not stops:
        return ""
    iso = site.src.careermap.get("country_iso") or {}
    rows = []
    global _AFF
    _AFF = site.src.careermap.get("affiliates") or {}
    if not _KIND:
        for season, d in (site.src.nbaschedule.get("openers") or {}).items():
            SEASON_OPENERS.setdefault(int(season[:4]), {})["nba"] = d
        for n in site.src.careermap.get("nba_names") or []:
            _KIND[n] = "nba"
        gl = site.leagues.get("gl")
        for n in list(_AFF) + ([t.name for t in gl.teams.values()] if gl else []):
            _KIND.setdefault(n, "gl")
        if gl and gl.games:
            first = min(g.d for g in gl.games)
            SEASON_OPENERS.setdefault(int(first[:4]) if first[5:7] >= "07" else int(first[:4]) - 1, {})["gl"] = first
    led = (site.src.careermap.get("ledger") or {}).get(norm_name(cm.get("n") or p.name)) or []
    for i, (years, team, country) in enumerate(reversed(career_spans(stops, led, p.name))):
        code = iso.get(country or "")
        flag = ""
        if code and code in site.flags_avail:
            site.flags_used.add(code)
            flag = ctx.flag(code)
        yrs = f'<span class="cy">{esc(years)}</span>'
        rows.append(f'<li>{yrs}<span class="cc">{flag}{club_link(ctx, site, team)}</span></li>')
    link = f'<p class="mod-l"><a href="{esc(R.HM)}/nba-career-map/player/{esc(cm_slug(cm["n"]))}.html">Full career map</a></p>'
    return R.block("Career", f'<div class="mod" id="career"><ol class="tl">{"".join(rows)}</ol>{link}</div>')


DEAL_LINE = {"TWO-WAY": "Two-way", "GUARANTEED": "Standard contract", "PARTIAL G": "Partially guaranteed contract",
             "NOT G": "Non-guaranteed contract", "10-DAY": "10-day contract"}


def salary_module(ctx, site, p):
    s_ = p.ext.get("salary") or {}
    rows = [r for r in s_.get("rows") or [] if r[0] and r[2]]
    if not rows:
        return ""
    past = [r for r in rows if r[0] <= CUR_SEASON]
    total = sum(r[2] for r in past)
    pr = past or rows[:1]
    span = pr[0][0] if pr[0][0] == pr[-1][0] else f"{pr[0][0]} to {pr[-1][0]}"
    top = max(r[2] for r in rows)
    body = []
    for season, teams, sal in reversed(rows):
        names = [era_team(a.strip(), season) for a in (teams or "").split(",") if a.strip()]
        tl = " / ".join(nba_team_link(n) for n in names)
        fut = season > CUR_SEASON
        body.append(f'<tr{" class=fut" if fut else ""}><th scope="row" class="l sy">{esc(season)}{"<small>future</small>" if fut else ""}</th>'
                    f'<td class="l stm">{tl}</td><td class="sal"><span class="sbar" aria-hidden="true"><i style="width:{100 * sal / top:.1f}%"></i></span>{R.money(sal)}</td></tr>')
    c = p.ext.get("contract") or {}
    deal = ""
    st = (c.get("st") or "").upper()
    team = CITY_FULL.get(c.get("team") or "", c.get("team") or "")
    if st in DEAL_LINE and team:
        if st == "TWO-WAY":
            deal = f"Two-way with the {nba_team_link(team)}"
        else:
            deal = f"{DEAL_LINE[st]} with the {nba_team_link(team)}" + (f", {R.money(c['sal'])}" if c.get("sal") else "")
    head = (f'<div class="sal-top"><b>{R.money(total)}</b><span>career NBA earnings, {span}</span></div>'
            + (f'<p class="deal">{CUR_SEASON}: {deal}</p>' if deal else ""))
    links = []
    if s_.get("slug"):
        links.append(f'<a href="{esc(R.HM)}/salary-season-finder/player/{esc(s_["slug"])}/">Full salary history</a>')
    if c.get("name"):
        links.append(f'<a href="{esc(R.HM)}/contracts#{esc(quote_q(c["name"]))}">Contract</a>')
    table = (f'<table class="st saltab"><caption class="sr">{esc(p.name)} NBA salary by season</caption><thead><tr><th scope="col" class="l">Season</th>'
             f'<th scope="col" class="l">Team</th><th scope="col">Salary</th></tr></thead><tbody>{"".join(body)}</tbody></table>')
    return R.block("NBA salary", f'<div class="mod">{head}{table}' + (f'<p class="mod-l">{"".join(links)}</p>' if links else "") + "</div>")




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
        vals.append(f'<div><b>{R.money(p.rv)}</b><span>NBA value · what an NBA team would pay</span></div>')
    if p.iv is not None:
        vals.append(f'<div><b>{R.money(p.iv)}</b><span>FIBA value · what a FIBA club would pay</span></div>')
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
    bst = best_row(p.games)
    if bst and bst[0] is not None:
        v, g, sd, r = bst
        opp = g.side("h" if sd == "a" else "a")["n"]
        season_html += (f'<p class="line">Best game: <b>{v:.1f}</b> Global Rating, {esc(T.short_stats(r))} '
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
    # ---- Career and Salary modules (side by side on wide screens)
    car_m, sal_m = career_module(ctx, site, p), salary_module(ctx, site, p)
    # ---- Elsewhere on HoopsMatic: call-ups, combine, compare; one line each, skipped without data
    lines = []

    def line(label, text, links):
        lk = " · ".join(links)
        lines.append(f'<li><span class="k">{esc(label)}</span><span class="v">{text}{(" · " + lk) if text and lk else lk}</span></li>')
    gl = ext.get("gleague")
    if gl and (gl.get("cu") or gl.get("asg")):
        allm = f'<a href="{esc(R.HM)}/g-league/{esc(gl["url"])}">All moves</a>'
        if gl.get("cu"):
            c = gl["cu"][0]
            line("Call-ups", esc(f"{len(gl['cu'])} (latest {R.ddate(c[0], year=True)}, {R.short_team(c[2])}, {c[1].lower()})"), [allm])
        else:
            a_ = gl["asg"][0]
            line("Assignments", esc(f"{len(gl['asg'])} (latest {R.ddate(a_[0], year=True)}, {R.short_team(a_[2])})"), [allm])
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
    else_m = R.block("Elsewhere on HoopsMatic", f'<ul class="else">{"".join(lines)}</ul>') if lines else ""
    # Career on the left; NBA salary then Elsewhere stacked on the right (phones: one column, same order)
    right = sal_m + else_m
    if car_m and right:
        parts.append(f'<div class="two cs2">{car_m}<div class="cs2r">{right}</div></div>')
    elif car_m or right:
        parts.append(car_m + right)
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
    best = best_row((s, r) for s in "ah" for r in g.side(s)["p"])
    a, h = g.a, g.h
    score = (f'<p class="score"><span>{ctx.team(L.key, a["n"])} <b>{a["s"]}</b></span><span class="at">at</span>'
             f'<span>{ctx.team(L.key, h["n"])} <b>{h["s"]}</b></span>{" <span class=ot>" + ("OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT") + "</span>" if g.ot else ""}</p>'
             f'<p class="note">{R.time_tag(g.d, weekday=True, year=True)}</p>')
    top = ""
    if best:
        gs, s, r = best
        top = R.block("Top performer", f'<p class="pad">{ctx.player(L.key, L.key_for(r[NAME]), r[NAME], flag=True)}: {esc(T.stat_line(r))} '
                      f'on {esc(T.shooting(r))}' + (f', a {gs:.1f} Global Rating.' if gs is not None else ".") + '</p>')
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
    print(f"Career check: {len(_span_stats['contain'])} rows contain another club's stint")
    for x in _span_stats["contain"]:
        print("  CONTAINS", x)
    print(f"Career stops: {_span_stats['bare']} bare years, {_span_stats['bare_fixed']} fixed by ledger dates, "
          f"{_span_stats['dated']} stops with a ledger date, {_span_stats['merged']} merged ({_span_stats['absorbed']} bare years absorbed); mixed merges: {_span_stats['merge_mixed']}; offseason-only: {_span_stats['offseason']}")
    print(f"Career clubs on player pages: {_resolve_stats['linked']} linked, {_resolve_stats['plain']} plain "
          f"({len(_resolve_stats['plain_names'])} names: {', '.join(sorted(_resolve_stats['plain_names'])[:40])})")
    print(f"Built {total} pages ({n} in the sitemap), {len(site.flags_used)} flags, {len(cands)} Trade him candidates; Madrid day {madrid_day}")


if __name__ == "__main__":
    main()
