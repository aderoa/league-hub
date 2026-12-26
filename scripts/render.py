"""HTML for every HoopsMatic Leagues page. Pure functions over the model; every
outside value goes through esc()."""
from __future__ import annotations

import datetime as dt
from urllib.parse import quote

from common import esc
from model import (AST, BLK, FGA, FGM, FTA, FTM, GR, MIN, OREB, PF, PTS, REB, STL, TOV, TPA, TPM,
                   LEAGUE_NAME, game_score)

SITE = "https://hoopsmatic.com/leagues/"
HM = "https://hoopsmatic.com"
OG_IMAGE = "https://hoopsmatic.com/og-images/hoopsmatic.jpg"
HEADSHOT = "https://hoopsmatic.com/img/nba-headshots/players/headshots/face-tight/"
LOGOS = "https://hoopsmatic.com/market-value/logos/"  # Market Value's club and league logos: one copy, one place to take one down
BUILD_ID = "hm-leagues-2026-12"
COPYRIGHT = ("<!-- HoopsMatic Leagues — © 2026 Jorge Sierra / HoopsMatic.com — https://hoopsmatic.com\n"
             "     Original work. Unauthorized copying, reproduction, redistribution or\n"
             "     derivative use of this code, its text, or its design is prohibited.\n"
             f"     build-id: {BUILD_ID} -->")
FOOTER = ('<footer class="foot"><p>Anything wrong? Email us at <a href="mailto:hoopsmatic@hoopsmatic.com">hoopsmatic@hoopsmatic.com</a></p>'
          '<p>For any other inquiry, contact us at <a href="mailto:ads@hoopsmatic.com">ads@hoopsmatic.com</a></p>'
          '<p class="fine"><a href="https://hoopsmatic.com/terms">Terms</a></p></footer>')


# ------------------------------------------------------------------ formatting
def money(v) -> str:
    if v is None:
        return "—"
    v = float(v)
    if abs(v) >= 1e6:
        return f"${v / 1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:.0f}K"
    return f"${v:,.0f}"


def f1(v):
    return "—" if v is None else f"{v:.1f}"


def pct(m, a):
    return "—" if not a else f"{100 * m / a:.1f}"


def ddate(iso, weekday=False, year=False) -> str:
    d = dt.date.fromisoformat(iso)
    s = f"{d.strftime('%b')} {d.day}"
    if year:
        s += f", {d.year}"
    if weekday:
        s = f"{d.strftime('%A')}, {s}"
    return s


def time_tag(iso, **kw):
    return f'<time datetime="{esc(iso)}">{esc(ddate(iso, **kw))}</time>'


# ------------------------------------------------------------------ links
class Ctx:
    """One page being rendered: knows its own path, so every link is relative and
    the same files work on aderoa.github.io/league-hub/leagues/ and hoopsmatic.com/leagues/."""

    def __init__(self, path, site):
        self.path = path
        self.site = site
        self.root = "../" * path.count("/")

    def url(self, target):
        return self.root + target

    def asset(self, name):
        return self.root + "assets/" + name + "?v=" + self.site.asset_v

    def flag(self, code, cls="fl"):
        if not code or code not in self.site.flags_used:
            return ""
        return (f'<img class="{cls}" src="{esc(self.url("assets/flags/" + code + ".svg"))}" alt="" '
                f'width="20" height="15" loading="lazy">')

    def logo(self, slug, size=22, cls="lo"):
        """Logo at the start of a line; removed (not replaced) if the image fails."""
        return (f'<img class="{cls}" src="{esc(LOGOS + slug)}.webp" alt="" width="{size}" height="{size}" '
                f'loading="lazy" onerror="this.onerror=null;this.remove()">')

    def mark(self, league, t, size=22, cls="lo"):
        """A club's logo, or its country's flag when we have no logo."""
        slug = t.url.rstrip("/").rsplit("/", 1)[-1]
        return self.logo(slug, size, cls) if slug in self.site.club_logos.get(league, ()) else self.flag(t.flag)

    def team(self, league, name, flag=True, short=False, dual=False):
        """short: nickname only. dual: full name on wide screens, nickname on phones (CSS)."""
        t = self.site.leagues[league].teams.get(name)
        sn = short_team(name)
        if short:
            label = esc(sn)
        elif dual and sn != name:
            label = f'<span class="fn">{esc(name)}</span><span class="sn">{esc(sn)}</span>'
        else:
            label = esc(name)
        if not t:
            return label
        f = self.mark(league, t) if flag else ""
        return f'{f}<a href="{esc(self.url(t.url))}">{label}</a>'

    def player(self, league, key, name=None, flag=False):
        p = self.site.leagues[league].players.get(key)
        if not p:
            return esc(name or key)
        f = self.flag(p.flag) if flag else ""
        return f'{f}<a href="{esc(self.url(p.url))}">{esc(name or p.name)}</a>'

    def game(self, league, gid, text):
        return f'<a href="{esc(self.url(f"{self.site.leagues[league].path}/game/{gid}/"))}">{esc(text)}</a>'

    def segs(self, league, segs):
        """Render a sentence made of strings and link tokens."""
        out = []
        for s in segs:
            if isinstance(s, str):
                out.append(esc(s))
            elif s[0] == "p":
                out.append(self.player(league, s[1]))
            elif s[0] == "t":
                out.append(self.team(league, s[1], flag=False))
            elif s[0] == "ts":
                out.append(self.team(league, s[1], flag=False, short=True))
            elif s[0] == "g":
                out.append(self.game(league, s[1], s[2]))
        return "".join(out)


# ------------------------------------------------------------------ page shell
def page(ctx: Ctx, *, title, desc, h1, body, index=True, sub="", league=None, nav_key="", body_attrs="", crumbs=None):
    canonical = SITE + ctx.path
    robots = "index,follow" if index else "noindex,follow"
    top = section_bar(ctx, league, nav_key)
    cr = ""
    if crumbs:
        cr = '<nav class="crumbs" aria-label="Breadcrumb">' + '<span aria-hidden="true">/</span>'.join(crumbs) + "</nav>"
    head = f'<div class="hdr">{cr}<h1>{h1}</h1></div>' if h1 else (f'<div class="hdr">{cr}</div>' if cr else "")
    main = head + (f'<p class="subtitle">{sub}</p>' if sub else "") + body
    html = f"""<!DOCTYPE html>
{COPYRIGHT}
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="HoopsMatic">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:image" content="{OG_IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{OG_IMAGE}">
<meta name="theme-color" content="#f5f5f7">
<link rel="icon" href="https://hoopsmatic.com/favicon.ico" sizes="48x48">
<link rel="icon" href="https://hoopsmatic.com/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="https://hoopsmatic.com/apple-touch-icon.png">
<link rel="preload" href="{esc(ctx.root)}assets/fonts/dm-sans-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{esc(ctx.asset('leagues.css'))}">
</head>
<body{body_attrs}>
<a class="skip" href="#main">Skip to content</a>
{top}
<div class="container">
<main id="main" data-root="{esc(ctx.root)}">
<!--content-->{main}<!--/content-->
</main>
{FOOTER}
</div>
<script src="{esc(ctx.asset('leagues.js'))}" defer></script>
</body>
</html>
"""
    return html


NAV = [("", "Today"), ("standings/", "Standings"), ("schedule/", "Schedule"), ("players/", "Players"),
       ("real-value/", "Real Value"), ("nba-watch/", "NBA watch")]


def section_bar(ctx, league, nav_key):
    """The section's own bar, same as Market Value's: name, pages, search, and the
    league switch where Market Value has its currency switch. On phones the pages
    open in place under the bar (Menu), and the switch shows the league logos."""
    L = ctx.site.leagues[league] if league else None
    links = ""
    if L:
        links = "".join(f'<a href="{esc(ctx.url(L.path + "/" + k))}"{" aria-current=page" if k == nav_key else ""}>{label}</a>' for k, label in NAV)
    sw = ""
    for x in ctx.site.leagues.values():
        # same page of the other league (Standings to Standings)
        to = x.path + "/" + (nav_key if L else "")
        cur = ' aria-current="true"' if x.key == league else ""
        sw += (f'<a href="{esc(ctx.url(to))}"{cur} aria-label="{esc(x.name)}">'
               f'<span class="wide">{esc(x.name)}</span>{ctx.logo("league-" + x.path, 26, "slim")}</a>')
    label = f"Search {LEAGUE_NAME[league]} players and teams" if league else "Search EuroLeague and G League players and teams"
    tabs = (f'<nav class="tabs" aria-label="{esc(L.name)} pages"><div class="t1">{links}</div>'
            f'<button type="button" class="mb" aria-expanded="false" aria-controls="more">Menu</button></nav>') if L else '<span class="tabs"></span>'
    more = (f'<div class="moretabs" id="more" hidden><div class="wrap">{links}</div></div>'
            '<noscript><style>.moretabs[hidden]{display:block!important}.mb{display:none!important}</style></noscript>') if L else ""
    return (f'<header class="secbar"><div class="wrap"><a class="brand" href="{esc(ctx.url(""))}">Leagues</a>{tabs}'
            f'<form class="gs" role="search" action="#" data-scope="{league or "all"}"><input id="q" type="search" name="q" autocomplete="off" '
            f'spellcheck="false" maxlength="60" placeholder="Search" aria-label="{esc(label)}" enterkeyhint="go"></form>'
            f'<nav class="sw" aria-label="League">{sw}</nav></div>{more}'
            f'<div class="hits" id="hits" hidden><ul class="wrap" aria-live="polite"></ul></div></header>')


# ------------------------------------------------------------------ tables
STAT_COLS = [  # (label, set, render(row) -> (text, sortvalue))
    ("MIN", "a"), ("PTS", "a"), ("REB", "a"), ("AST", "a"),
    ("STL", "b"), ("BLK", "b"), ("TOV", "b"), ("PF", "b"), ("FG", "b"), ("FT", "b"), ("3P", "b"),
]


def box_cells(r, lead=None):
    """Box-score cells in house order: MIN PTS REB AST STL BLK TOV PF FG FT, 3P last."""
    lead = lead or {}
    vals = [
        ("MIN", f"{r[MIN]:.0f}" if isinstance(r[MIN], float) else str(r[MIN]), r[MIN]),
        ("PTS", str(r[PTS]), r[PTS]), ("REB", str(r[REB]), r[REB]), ("AST", str(r[AST]), r[AST]),
        ("STL", str(r[STL]), r[STL]), ("BLK", str(r[BLK]), r[BLK]), ("TOV", str(r[TOV]), r[TOV]),
        ("PF", str(r[PF]), r[PF]),
        ("FG", f"{r[FGM]}-{r[FGA]}", r[FGM]), ("FT", f"{r[FTM]}-{r[FTA]}", r[FTM]),
        ("3P", f"{r[TPM]}-{r[TPA]}", r[TPM]),
    ]
    out = []
    for (lab, st), (_, txt, v) in zip(STAT_COLS, vals):
        cls = "c" + st + (" top" if lead.get(lab) else "")
        out.append(f'<td class="{cls}" data-value="{v}">{esc(txt)}</td>')
    return "".join(out)


def stat_heads(prefix_cols=()):
    hs = []
    for lab, st in STAT_COLS:
        hs.append(f'<th scope="col" class="c{st}">{lab}</th>')
    return "".join(hs)


def more_button(tid):
    return (f'<button type="button" class="more" aria-controls="{tid}" aria-pressed="false" '
            f'data-more="{tid}">More stats</button>')


def box_table(ctx, g, s):
    L = ctx.site.leagues[g.league]
    side = g.side(s)
    rows = side["p"]
    tid = f"box-{s}"
    # leaders within the team, tinted
    lead = {}
    for lab, idx in (("PTS", PTS), ("REB", REB), ("AST", AST), ("STL", STL), ("BLK", BLK)):
        m = max((r[idx] for r in rows), default=0)
        if m > 0:
            lead[lab] = m
    body = []
    for r in sorted(rows, key=lambda r: -(r[MIN] or 0)):
        key = L.key_for(r[0])
        flags = {lab: (r[{"PTS": PTS, "REB": REB, "AST": AST, "STL": STL, "BLK": BLK}[lab]] == m) for lab, m in lead.items()}
        body.append(f'<tr><th scope="row" class="l">{ctx.player(g.league, key, r[0], flag=True)}</th>{box_cells(r, flags)}</tr>')
    tot = ["Team"] + [sum((r[i] or 0) for r in rows) for i in range(1, 16)] + [None, None, None]
    tcells = box_cells(tot)
    return (f'<div class="tw" data-set="a" id="{tid}"><table class="st"><caption class="sr">{esc(side["n"])} box score</caption>'
            f'<thead><tr><th scope="col" class="l">Player</th>{stat_heads()}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody><tfoot><tr><th scope="row" class="l">Team</th>{tcells}</tr></tfoot></table>'
            f'{more_button(tid)}</div>')


# ------------------------------------------------------------------ blocks
def block(title, inner, cls="", hid=None):
    hid_attr = f' id="{hid}"' if hid else ""
    return f'<section class="block {cls}"{hid_attr}><h2 class="bh">{title}</h2>{inner}</section>'


def result_line(ctx, g, link_box=True, show_date=True):
    a, h = g.a, g.h
    wa = " w" if g.winner == "a" else ""
    wh = " w" if g.winner == "h" else ""
    ot = f' <span class="ot">{"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"}</span>' if g.ot else ""
    box = f'<a class="bx" href="{esc(ctx.url(f"{ctx.site.leagues[g.league].path}/game/{g.id}/"))}">Box score</a>' if link_box else ""
    return (f'<li class="res"><span class="rt{wa}">{ctx.team(g.league, a["n"])}<b>{a["s"]}</b></span>'
            f'<span class="rt{wh}">{ctx.team(g.league, h["n"])}<b>{h["s"]}</b></span>'
            f'<span class="rm">{time_tag(g.d) if show_date else ""}{ot}{box}</span></li>')


def upcoming_line(ctx, league, n, show_date=True, tag=""):
    L = ctx.site.leagues[league]
    parts = []
    for s in ("a", "h"):
        t = L.teams.get(n[s])
        rec = f'<span class="rec">{t.stand["w"]}-{t.stand["l"]}</span>' if t and t.stand else ""
        frm = form_html(L.form(t)) if t else ""
        parts.append(f'<span class="rt">{ctx.team(league, n[s])}{rec}{frm}</span>')
    dd = f'<span class="rm">{time_tag(n["d"], weekday=True)}{tag}</span>' if show_date else (f'<span class="rm">{tag}</span>' if tag else "")
    return f'<li class="res up">{parts[0]}<span class="at">at</span>{parts[1]}{dd}</li>'


SHORT_NAMES = {"Capital City Go-Go": "Go-Go", "Capitanes de Ciudad de México": "CDMX", "Delaware Blue Coats": "Blue Coats",
               "Oklahoma City Blue": "OKC Blue", "Raptors 905": "Raptors 905", "Philadelphia 76ers": "76ers",
               "Portland Trail Blazers": "Trail Blazers", "Rio Grande Valley Vipers": "Vipers"}
EL_CLUBS = set()  # filled by the build: EuroLeague club names stay as they are (already short)


def short_team(name):
    """Nickname for G League and NBA teams ("Iowa Wolves" -> "Wolves"); EuroLeague and other clubs unchanged."""
    if not name:
        return ""
    if name in SHORT_NAMES:
        return SHORT_NAMES[name]
    if name in EL_CLUBS or " " not in name:
        return name
    return name.rsplit(" ", 1)[-1]


def show_all(tid, n, what=""):
    """Same-page "Show all" for a table whose extra rows are rendered hidden."""
    return f'<button type="button" class="more" data-showall="{tid}">Show all {n}{(" " + what) if what else ""}</button>'


def compact_result(ctx, g):
    """One line per game: winner bold, OT tag, box score link at the right."""
    L = ctx.site.leagues[g.league]
    a, h = g.a, g.h

    def side(t, s):
        txt = f'{ctx.team(g.league, t["n"], flag=False, dual=True)} {t["s"]}'
        return f"<b>{txt}</b>" if g.winner == s else txt
    ot = f' <span class="ot">{"OT" if g.ot_periods <= 1 else str(g.ot_periods) + "OT"}</span>' if g.ot else ""
    box = f'<a class="bx" href="{esc(ctx.url(f"{L.path}/game/{g.id}/"))}">Box score</a>'
    return f'<li><span class="g">{side(a, "a")}, {side(h, "h")}{ot}</span>{box}</li>'


def fixture_row(ctx, league, n, tag=""):
    """Tonight: "A 3-7 at B 4-6" on one line, last-5 form at the right on wide screens."""
    L = ctx.site.leagues[league]
    out, forms = [], []
    for s in ("a", "h"):
        t = L.teams.get(n[s])
        rec = f' <span class="rec">{t.stand["w"]}-{t.stand["l"]}</span>' if t and t.stand else ""
        out.append(f'{ctx.team(league, n[s], flag=False, dual=True)}{rec}')
        forms.append(form_html(L.form(t)) if t else "")
    return (f'<li><span class="g">{out[0]} <span class="at">at</span> {out[1]}{tag}</span>'
            f'<span class="frm">{forms[0]}<span class="at">·</span>{forms[1]}</span></li>')


def fixture_line(ctx, league, n):
    """Compact "A at B" line for the long rest-of-season list (no flags, records or form)."""
    return f'<li>{ctx.team(league, n["a"], flag=False)} <span class="at">at</span> {ctx.team(league, n["h"], flag=False)}</li>'


def form_html(form):
    if not form:
        return ""
    return ('<span class="form" aria-label="Last ' + str(len(form)) + ': ' + " ".join(form) + '">'
            + "".join(f'<i class="{"fw" if c == "W" else "fx"}" aria-hidden="true">{c}</i>' for c in form) + "</span>")


def name_block(ctx, p, L):
    """Player name block, same markup as the other HoopsMatic sections (hm-th-row + h1),
    so the Worker can add its "Trade him?" button next to the name."""
    pic = ""
    stem = p.ext.get("headshot")
    if stem:
        pic = (f'<span class="ph"><img src="{esc(HEADSHOT + stem)}.webp" alt="" width="124" height="124" '
               f'fetchpriority="high" onerror="this.onerror=null;this.parentNode.remove()"></span>')
    meta = [ctx.team(L.key, p.team)]
    if p.pos:
        meta.append(esc(pos_name(p.pos)))
    if p.age:
        meta.append(f"{int(p.age)} years old")
    if p.nat:
        meta.append(ctx.flag(p.flag) + esc(p.nat))
    return (f'<div class="pname">{pic}<div class="pn"><div class="hm-th-row"><h1>{esc(p.name)}</h1></div>'
            f'<p class="pmeta">{"".join(f"<span>{m}</span>" for m in meta if m)}</p></div></div>')


def pos_name(pos):
    return {"PG": "Point guard", "SG": "Shooting guard", "SF": "Small forward", "PF": "Power forward",
            "C": "Center", "FC": "Forward-center", "Sf": "Small forward"}.get(pos, pos)


# ------------------------------------------------------------------ team pages and dashboards (2026-12 redesign)
def ordinal(n):
    n = int(n)
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def form_dots(form, label="Last"):
    """W/L as small dots (green win, red loss), oldest first. One accessible label for the row."""
    if not form:
        return ""
    words = " ".join("W" if c == "W" else "L" for c in form)
    return (f'<span class="dots" role="img" aria-label="{esc(label)} {len(form)}: {esc(words)}">'
            + "".join(f'<i class="{"dw" if c == "W" else "dl"}"></i>' for c in form) + "</span>")


def face_img(stem, size=48, cls="face", priority=False):
    """Headshot on light grey; removed (not replaced) if the image fails."""
    if not stem:
        return ""
    fp = ' fetchpriority="high"' if priority else ' loading="lazy"'
    return (f'<img class="{cls}" src="{esc(HEADSHOT + stem)}.webp" alt="" width="{size}" height="{size}"{fp} '
            f'onerror="this.onerror=null;this.remove()">')


def money_short(v):
    """$2.2M / $860K: for tiles and tight rows."""
    if v is None:
        return "—"
    v = float(v)
    if abs(v) >= 1e6:
        return f"${v / 1e6:.1f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:.0f}K"
    return f"${v:,.0f}"
