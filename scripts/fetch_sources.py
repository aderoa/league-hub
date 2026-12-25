"""Daily fetch of outside HoopsMatic data for the Leagues section.

Runs once a day (scheduled workflow). Each source is fetched, reduced to the
fields the pages use (only players who appear in hub-data.json, plus the
All-Star pool for Compare), and written to data/sources/<name>.json only when
its content changed. The per-push builds read these files and never call
hoopsmatic.com. A source that fails keeps yesterday's file and says so in the
log (::warning::).

Usage: python3 scripts/fetch_sources.py --hub path/to/hub-data.json --out data/sources
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.request

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import norm_name, parse_us_date, read_json, slugify, write_json  # noqa: E402

UA = "HoopsMatic-Leagues-build/1.0"
HM = "https://hoopsmatic.com"
RAW = "https://raw.githubusercontent.com/jsierrahoopshype"
PAUSE = 1.0  # seconds between G League page requests
# League Hub club name -> Career Map club name, where a name match would pick another club
CLUB_OVERRIDES = {"Paris": "Paris Basketball", "Monaco": "AS Monaco", "Dubai": "Dubai Basketball"}
# Career Map name -> the League Hub's name for the same player, where the two differ.
# A "Name (1990)" entry (two players with one name) is also offered as "Name"; the
# birth date check in model.py then picks the right one.
CM_ALIASES = {"Patrick Mills": "Patty Mills", "Juan Hernangomez": "Juancho Hernangómez",
              "Marcelo Huertas": "Marcelinho Huertas", "Ishmail Wainright": "Ish Wainright"}


def cm_alias(name: str) -> str | None:
    if name in CM_ALIASES:
        return CM_ALIASES[name]
    m = re.fullmatch(r"(.+?)\s*\(\d{4}\)", name or "")
    return m.group(1) if m else None


def get(url: str, timeout=60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    # Cloudflare challenge pages come back as HTML where we expect data
    if b"cf-challenge" in body[:4000] or b"Just a moment..." in body[:4000]:
        raise RuntimeError("challenged by Cloudflare")
    return body


def get_json(url: str):
    return json.loads(get(url))


# ---------------------------------------------------------------- hub players
class Hub:
    def __init__(self, path):
        d = read_json(path)
        self.norms: set[str] = set()
        self.gl_norms: set[str] = set()
        self.gl_ids: set[str] = set()
        self.el_teams: list[str] = []
        self.gl_teams: list[str] = []
        for L in d["leagues"]:
            rows = list(L["rank"]) + [p for t in L["teams"].values() for p in t["players"]]
            for p in rows:
                n = norm_name(p["name"])
                self.norms.add(n)
                if L["key"] == "gl":
                    self.gl_norms.add(n)
            if L["key"] == "gl":
                self.gl_teams = sorted(L["teams"])
                for t in L["teams"].values():
                    for p in t["players"]:
                        if str(p.get("id", "")).isdigit():
                            self.gl_ids.add(str(p["id"]))
            else:
                self.el_teams = sorted(L["teams"])


# ---------------------------------------------------------------- sources
def src_careermap(hub: Hub):
    careers = get_json(f"{RAW}/nba-career-map/main/data/players/nba_players_careers.json")
    bio = get_json(f"{RAW}/nba-career-map/main/data/players/player_bio.json")
    idx = get_json(f"{RAW}/nba-career-map/main/data/nba_team_index.json")
    nba_names = set(idx.get("eras", {}).keys())
    players = []
    club_count: dict[str, int] = {}
    for r in careers:
        stops = r.get("career_history") or []
        for s in stops:
            t = s.get("team")
            if t and t not in nba_names:
                club_count[t] = club_count.get(t, 0) + 1
        alias = cm_alias(r.get("player") or "")
        if norm_name(r.get("player")) not in hub.norms and not (alias and norm_name(alias) in hub.norms):
            continue
        b = bio.get(r["player"], {}) if isinstance(bio, dict) else {}
        players.append({
            "n": r["player"],
            **({"a": alias} if alias else {}),  # the League Hub's name, when it differs
            "bd": parse_us_date(b.get("birth_date") or r.get("birth_date") or ""),
            # a 4th element 1 marks a stint the Career Map flags as a loan
            "stops": [[s.get("years", ""), s.get("team", ""), s.get("country", "")] + ([1] if s.get("loan") else [])
                      for s in stops],
        })
    # EuroLeague club -> the Career Map's own club name (for teams.html?club=)
    clubs = {}
    for team in hub.el_teams:
        if CLUB_OVERRIDES.get(team) in club_count:
            clubs[team] = CLUB_OVERRIDES[team]
            continue
        nt = norm_name(team)
        best = None
        for c, k in club_count.items():
            nc = norm_name(c)
            if nc == nt or (len(nc) > 4 and (nc in nt or nt in nc)) or nt.split()[0] == nc.split()[0] == nc:
                if best is None or k > club_count[best]:
                    best = c
        if best:
            clubs[team] = best
    players.sort(key=lambda x: x["n"])
    # Career Map club pages (teams.html?club=) that exist for the clubs in our players' stops:
    # its club index plus every club that is some player's current team (the page builds both)
    ours = {s[1] for p in players for s in p["stops"] if s[1] and s[1] not in nba_names}
    linkable = {r.get("current_team") for r in careers if r.get("current_team")}
    try:
        linkable |= set((get_json(f"{HM}/nba-career-map/data/club_pages.json").get("clubs") or {}).keys())
    except Exception as ex:  # keep going without club links
        print(f"::warning::club_pages: {ex}")
    cm_clubs = sorted(c for c in ours if c in linkable)
    # country name (as the Career Map stores it) -> flag code, from the Career Map's own flag helper
    iso = {}
    try:
        js = get(f"{HM}/nba-career-map/flags.js").decode("utf-8", "replace")
        iso = {k: v for k, v in re.findall(r'"([^"]+)":"([a-z]{2}(?:-[a-z]+)?)"', js)}
    except Exception as ex:
        print(f"::warning::flags.js: {ex}")
    countries = {s[2] for p in players for s in p["stops"] if s[2]}
    # the Career Map's transactions ledger (dated moves since July 11, 2026) for our players:
    # norm name -> [[date, from_team, to_team]], oldest first
    ledger: dict[str, list] = {}
    try:
        tx = get_json(f"{RAW}/nba-career-map/main/data/logs/transactions.json").get("transactions") or []
        for t in tx:
            k = norm_name(t.get("player"))
            if k in hub.norms and t.get("date"):
                ledger.setdefault(k, []).append([t["date"], t.get("from_team") or "", t.get("to_team") or ""])
        for v in ledger.values():
            v.sort()
    except Exception as ex:  # keep going without dates
        print(f"::warning::transactions: {ex}")
    return {"players": players, "ledger": dict(sorted(ledger.items())), "nba_names": sorted(nba_names), "eras": idx.get("eras", {}),
            "affiliates": idx.get("affiliates", {}), "clubs": clubs, "cm_clubs": cm_clubs,
            "country_iso": {c: iso[c] for c in sorted(countries) if c in iso}}


def parse_gl_player(html_text: str) -> dict:
    """Reduce a G League section player page to id, assignments and call-ups."""
    out = {"id": None, "asg": [], "cu": []}
    m = re.search(r"/headshots/[a-z-]+/(\d+)-[a-z0-9-]+\.webp", html_text)
    if m:
        out["id"] = m.group(1)
    sec = re.search(r"<h2>Assignments \(\d+\)</h2>(.*?)</table>", html_text, re.S)
    if sec:
        for row in re.findall(r"<tr>(.*?)</tr>", sec.group(1), re.S):
            nba = re.search(r'href="\.\./\.\./nba-teams/[^"]+/">(?:<img[^>]*>)?([^<]+)</a>', row)
            d = re.search(r'class="d" data-v="(\d{4}-\d{2}-\d{2})"', row)
            rec = re.search(r"<span class=sub>to ([A-Z][a-z]{2} \d{1,2}, \d{4})</span>", row)
            if nba and d:
                out["asg"].append([d.group(1), _us_long(rec.group(1)) if rec else None, nba.group(1).strip()])
    cu = re.search(r"<h2>Call-ups \(\d+\)</h2>(.*?)</section>", html_text, re.S)
    if cu:
        for card in re.findall(r'<div class="ccard">(.*?)</div></div>', cu.group(1), re.S):
            dt_ = re.search(r'<span class="sub">([A-Z][a-z]{2} \d{1,2}, \d{4}) · ([^<]+)</span>', card)
            nba = re.search(r'to <a class="tm-l" href="\.\./\.\./nba-teams/[^"]+/">(?:<img[^>]*>)?([^<]+)</a>', card)
            if dt_ and nba:
                out["cu"].append([_us_long(dt_.group(1)), dt_.group(2).strip(), nba.group(1).strip()])
    out["asg"].sort(key=lambda x: x[0], reverse=True)
    out["cu"].sort(key=lambda x: x[0] or "", reverse=True)
    return out


MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def _us_long(s: str) -> str | None:
    m = re.fullmatch(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", s.strip())
    if not m or m.group(1) not in MONTHS:
        return None
    return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}"


def src_gleague(hub: Hub, prev: dict | None):
    prev = prev or {}
    js = get(f"{HM}/g-league/assets/search-index.js").decode("utf-8")
    arr = json.loads(js[js.index("["): js.rindex("]") + 1])
    sm = get(f"{HM}/g-league/sitemap.xml").decode("utf-8")
    lastmod, paths = {}, set()
    for block in re.findall(r"<url>(.*?)</url>", sm, re.S):
        loc = re.search(r"<loc>(.*?)</loc>", block)
        if not loc:
            continue
        p = loc.group(1).strip().split("/g-league/", 1)[-1]
        lm = re.search(r"<lastmod>(.*?)</lastmod>", block)
        paths.add(p)
        lastmod[p] = lm.group(1).strip() if lm else ""
    teams, players_idx = {}, {}
    for e in arr:
        if e.get("c") == "G League team":
            for n in [e["n"]] + list(e.get("a") or []):
                teams.setdefault(n, e["u"])
        elif str(e.get("u", "")).startswith("players/"):
            for n in [e["n"]] + list(e.get("a") or []):
                players_idx.setdefault(norm_name(n), []).append(e["u"])
    nba_teams = {}
    for p in paths:
        if p.startswith("nba-teams/") and p.count("/") == 2:
            nba_teams[p.split("/")[1]] = p
    # Only G League hub players; refetch a page only when its sitemap lastmod moved.
    old = prev.get("players", {})
    want = sorted({u for n in hub.gl_norms for u in players_idx.get(n, [])})
    players, fetched, failed = {}, 0, 0
    for u in want:
        o = old.get(u)
        if o and o.get("lm") == lastmod.get(u, ""):
            players[u] = o
            continue
        try:
            rec = parse_gl_player(get(f"{HM}/g-league/{u}").decode("utf-8"))
            rec["lm"] = lastmod.get(u, "")
            rec["n"] = next((e["n"] for e in arr if e.get("u") == u), "")
            players[u] = rec
            fetched += 1
        except Exception as ex:  # keep yesterday's record for this page
            failed += 1
            print(f"::warning::G League page {u} failed ({ex}); keeping yesterday's copy")
            if o:
                players[u] = o
        time.sleep(PAUSE)
    print(f"G League section: {len(want)} hub players with a page, fetched {fetched}, failed {failed}")
    return {"players": players, "teams": teams, "nba_teams": nba_teams}


def src_prospect(hub: Hub):
    d = get_json(f"{HM}/data/combine.json")
    keep_metrics = ["Height without shoes (in)", "Wingspan (in)", "Standing reach (in)", "Weight (lbs)",
                    "Max Vertical Leap (in)", "Lane Agility (sec)", "Three Quarter Sprint (sec)"]
    out = []
    for p in d.get("players", []):
        nid = str(p.get("nba_id") or "")
        if nid in hub.gl_ids or norm_name(p.get("player")) in hub.norms:
            mets = p.get("metrics") or {}
            out.append({
                "n": p.get("player"), "slug": p.get("player_slug"), "season": p.get("season"),
                "id": nid or None, "pos": p.get("position"),
                "draft": {k: (p.get("draft") or {}).get(k) for k in ("status", "year", "pick", "team")},
                "m": {k: (mets.get(k) or {}).get("raw") for k in keep_metrics if (mets.get(k) or {}).get("raw") is not None},
            })
    out.sort(key=lambda x: (x["n"] or "", x["season"] or 0))
    return {"players": out}


def src_salary(hub: Hub):
    d = get_json(f"{HM}/salary-season-finder/data/data.json")
    slugs = get_json(f"{HM}/salary-season-finder/data/slugs.json").get("slugs", {}).get("player", {})
    out = {}
    for r in d.get("seasons", []):
        n = r.get("player")
        if norm_name(n) not in hub.norms:
            continue
        e = out.setdefault(n, {"slug": slugs.get(n), "rows": []})
        e["rows"].append([r.get("season"), r.get("team"), r.get("salary")])
    for e in out.values():
        e["rows"].sort()
    return {"players": out}


def _money(s):
    s = re.sub(r"[^\d]", "", s or "")
    return int(s) if s else None


def src_contracts(hub: Hub):
    rows = list(csv.reader(io.StringIO(get(f"{HM}/api/rm-contracts").decode("utf-8"))))
    head = rows[0]
    ix = {h: i for i, h in enumerate(head) if h}
    out = {}
    for r in rows[1:]:
        if not r or not r[0].strip():
            break  # first block only: the players
        n = r[0].strip()
        if norm_name(n) not in hub.norms:
            continue
        g = lambda h: r[ix[h]].strip() if h in ix and ix[h] < len(r) else ""  # noqa: E731
        out[n] = {"team": g("TEAM") or None, "sal": _money(g("2027")), "st": g("ST 26-27") or None,
                  "yos": g("YOS") or None}
    tv = list(csv.reader(io.StringIO(get(f"{HM}/api/rm-tv").decode("utf-8"))))
    bdays = {}
    for r in tv[1:]:
        if len(r) < 5 or not r[1].strip():
            continue
        if norm_name(r[1]) in hub.norms:
            bdays[r[1].strip()] = parse_us_date(r[4])
    return {"players": out, "birthdays": bdays}


def src_h2h(hub: Hub, opponents: set[str]):
    search = get_json(f"{HM}/head-to-head/data/search.json")
    prebuilt = get_json(f"{HM}/head-to-head/data/prebuilt.json")
    keep, hub_ids = [], set()
    for row in search:
        nid, name = str(row[0]), row[1]
        is_hub = norm_name(name) in hub.norms or nid in hub.gl_ids
        if is_hub or name in opponents or row[5] == 1:
            keep.append(row)
        if is_hub:
            hub_ids.add(nid)
    pairs = {k: v for k, v in prebuilt.items() if set(k.split("-")) & hub_ids}
    return {"search": keep, "pairs": pairs}


def src_tradehim(hub: Hub):
    d = get_json(f"{HM}/hoopsmatic-trade-him.json")
    out = {k: v for k, v in d.get("players", {}).items()
           if str(v[0]) in hub.gl_ids or norm_name(v[3]) in hub.norms}
    return {"players": out}


def src_manifest(hub: Hub):
    m = get_json(f"{HM}/hoopsmatic-cards-manifest.json")
    opponents = list(m.get("opponents") or [])
    opp_slugs = {slugify_cm(n) for n in opponents}
    compare = {s: v for s, v in (m.get("slugs", {}).get("compare") or {}).items()
               if s in opp_slugs or norm_name(s.replace("-", " ")) in hub.norms}
    heads = {s: v for s, v in (m.get("headshots") or {}).items()
             if s in opp_slugs or norm_name(s.replace("-", " ")) in hub.norms}
    return {"opponents": opponents, "compare": compare, "headshots": heads}


def slugify_cm(name: str) -> str:
    return slugify(name.replace(".", " "))


def src_bio(hub: Hub, opponents: set[str]):
    rows = get_json(f"{RAW}/nba-player-data/main/bio.json")
    out = {}
    for r in rows:
        n = r.get("PLAYER")
        if norm_name(n) in hub.norms or n in opponents:
            out.setdefault(n, []).append({"bd": parse_us_date(r.get("BIRTHDAY")), "pos": r.get("POS"),
                                          "nat": r.get("NATIONALITY"), "draft": r.get("DRAFT")})
    return {"players": out}


NBA_SCHEDULE = "https://jsierrahoopshype.github.io/nba-editorial-bots/data/schedule_{season}.csv"


def src_nbaschedule(prev):
    """NBA opening night per season: the first regular-season game in nba-editorial-bots' schedule
    file (published on its GitHub Pages). Tries this season and next; keeps every season already saved,
    so a missing file (next season not out yet) changes nothing."""
    openers = dict((prev or {}).get("openers") or {})
    now = time.gmtime()
    y = now.tm_year if now.tm_mon >= 7 else now.tm_year - 1
    for start in (y, y + 1):
        season = f"{start}-{(start + 1) % 100:02d}"
        try:
            rows = list(csv.DictReader(io.StringIO(get(NBA_SCHEDULE.format(season=season)).decode("utf-8"))))
        except Exception as ex:  # not published yet
            print(f"schedule {season}: {ex}")
            continue
        days = [r["game_date_et"] for r in rows if r.get("season_type") == "Regular Season" and r.get("game_date_et")]
        if days:
            openers[season] = min(days)
    if not openers:
        raise RuntimeError("no NBA schedule found")
    return {"openers": dict(sorted(openers.items()))}


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hub", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="", help="comma list of sources to run (testing)")
    a = ap.parse_args()
    hub = Hub(a.hub)
    only = set(filter(None, a.only.split(",")))
    results = {}

    def run(name, fn, *args):
        if only and name not in only:
            return
        path = f"{a.out}/{name}.json"
        try:
            data = fn(*args)
            changed = write_json(path, data)
            results[name] = "updated" if changed else "unchanged"
        except Exception as ex:
            results[name] = f"FAILED ({ex}); kept yesterday's copy"
            print(f"::warning::{name}: {ex}; keeping yesterday's copy")

    run("manifest", src_manifest, hub)
    opponents = set((read_json(f"{a.out}/manifest.json", {}) or {}).get("opponents") or [])
    run("careermap", src_careermap, hub)
    run("nbaschedule", src_nbaschedule, read_json(f"{a.out}/nbaschedule.json"))
    run("prospect", src_prospect, hub)
    run("salary", src_salary, hub)
    run("contracts", src_contracts, hub)
    run("h2h", src_h2h, hub, opponents)
    run("tradehim", src_tradehim, hub)
    run("bio", src_bio, hub, opponents)
    run("gleague", src_gleague, hub, read_json(f"{a.out}/gleague.json"))
    for k, v in results.items():
        print(f"{k:10s} {v}")


if __name__ == "__main__":
    main()
