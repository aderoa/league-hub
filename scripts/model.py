"""Data model for the HoopsMatic Leagues build: Alberto's hub-data.json plus the
saved outside sources (data/sources/*.json), joined by name + birth date or NBA id."""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from common import birth_from_ages, days_apart, norm_name, read_json, slugify

LEAGUE_PATH = {"el": "euroleague", "gl": "g-league"}
LEAGUE_NAME = {"el": "EuroLeague", "gl": "G League"}
REG_MIN = {"el": 200, "gl": 240}  # team minutes in a regulation game
POS_GROUP = {"PG": "G", "SG": "G", "G": "G", "SF": "F", "PF": "F", "F": "F", "C": "C", "FC": "F", "Sf": "F"}
NBA_DEAL = {"GUARANTEED", "TWO-WAY", "PARTIAL G", "10-DAY", "NOT G"}

# box row indexes (README)
NAME, MIN, PTS, REB, OREB, AST, STL, BLK, TOV, PF, FGM, FGA, TPM, TPA, FTM, FTA, FLAG, NAT, GR = range(19)
NBA_EXP = {}   # NBA seasons per player id, from data/sources/nba_exp.json (filled by Sources)


def game_gr(r):
    """This game's Global Rating for one box-score row (index GR), or None
    before the game is rated. The formula is never here: hub-data.json
    carries the finished number."""
    v = r[GR] if len(r) > GR else None
    return None if v is None else float(v)


def game_score(r) -> float:
    """Hollinger Game Score from one box-score row."""
    dreb = r[REB] - r[OREB]
    return round(r[PTS] + 0.4 * r[FGM] - 0.7 * r[FGA] - 0.4 * (r[FTA] - r[FTM]) + 0.7 * r[OREB]
                 + 0.3 * dreb + r[STL] + 0.7 * r[AST] + 0.7 * r[BLK] - 0.4 * r[PF] - r[TOV], 1)


class Sources:
    def __init__(self, folder):
        g = lambda n: read_json(f"{folder}/{n}.json", {}) or {}  # noqa: E731
        self.careermap = g("careermap")
        self.gleague = g("gleague")
        self.prospect = g("prospect")
        self.salary = g("salary")
        self.contracts = g("contracts")
        self.h2h = g("h2h")
        self.tradehim = g("tradehim")
        self.manifest = g("manifest")
        self.bio = g("bio")
        self.nbaschedule = g("nbaschedule")
        NBA_EXP.update((g("nba_exp").get("players") or {}))
        # indexes
        self.cm_by_norm = defaultdict(list)
        for p in self.careermap.get("players", []):
            self.cm_by_norm[norm_name(p["n"])].append(p)
            if p.get("a"):  # the League Hub's name for him (fetch_sources.CM_ALIASES)
                self.cm_by_norm[norm_name(p["a"])].append(p)
        self.nba_names = set(self.careermap.get("nba_names", []))
        self.eras = self.careermap.get("eras", {})
        self.h2h_by_id, self.h2h_by_norm = {}, defaultdict(list)
        for row in self.h2h.get("search", []):
            self.h2h_by_id[str(row[0])] = row
            self.h2h_by_norm[norm_name(row[1])].append(row)
        self.bio_by_norm = defaultdict(list)
        for n, rows in (self.bio.get("players") or {}).items():
            for r in rows:
                self.bio_by_norm[norm_name(n)].append((n, r))
        self.contract_by_norm = defaultdict(list)
        bdays = self.contracts.get("birthdays", {})
        for n, c in (self.contracts.get("players") or {}).items():
            self.contract_by_norm[norm_name(n)].append((n, c, bdays.get(n)))
        self.th_by_id, self.th_by_norm = {}, defaultdict(list)
        for k, v in (self.tradehim.get("players") or {}).items():
            self.th_by_id[str(v[0])] = v
            self.th_by_norm[norm_name(v[3])].append(v)
        self.gl_by_id = {}
        for u, rec in (self.gleague.get("players") or {}).items():
            if rec.get("id"):
                self.gl_by_id[str(rec["id"])] = dict(rec, url=u)
        self.prospect_by_id, self.prospect_by_norm = defaultdict(list), defaultdict(list)
        for p in self.prospect.get("players", []):
            if p.get("id"):
                self.prospect_by_id[str(p["id"])].append(p)
            self.prospect_by_norm[norm_name(p["n"])].append(p)
        self.salary_by_norm = defaultdict(list)
        for n, e in (self.salary.get("players") or {}).items():
            self.salary_by_norm[norm_name(n)].append((n, e))
        self.headshots = self.manifest.get("headshots") or {}
        self.compare = self.manifest.get("compare") or {}
        self.opponents = self.manifest.get("opponents") or []
        self.pairs = self.h2h.get("pairs") or {}


class Player:
    def __init__(self, league, key):
        self.league = league
        self.key = key
        self.name = ""
        self.rank = None          # Alberto's ranked row
        self.rows = []            # team rows
        self.teams = []           # teams he played for, oldest first
        self.team = None          # current team
        self.games = []           # [(game, side, row)] oldest first
        self.slug = None
        self.birth = None
        self.nba_id = None
        self.ext = {}             # matched outside data
        self.age_conflict = None

    # handy fields
    @property
    def gp(self):
        return len(self.games)

    @property
    def flag(self):
        src = self.rank or (self.rows[0] if self.rows else {})
        return src.get("flag")

    @property
    def nat(self):
        src = self.rank or (self.rows[0] if self.rows else {})
        return src.get("nat")

    @property
    def pos(self):
        src = self.rank or (self.rows[0] if self.rows else {})
        return src.get("pos")

    @property
    def age(self):
        src = self.rank or (self.rows[0] if self.rows else {})
        return src.get("age")

    @property
    def ages(self):
        src = self.rank or (self.rows[0] if self.rows else {})
        return src.get("ages")

    @property
    def gr(self):
        return (self.rank or {}).get("gr")

    @property
    def rv(self):
        return (self.rank or {}).get("rv")

    @property
    def iv(self):
        return (self.rank or {}).get("iv")

    @property
    def counted(self):
        """The games his values count: {"window": [from, to], "comps": [[competition, games, min, pts, reb, ast, rating], ...]}."""
        return (self.rank or {}).get("rvc")

    @property
    def had_his_draft(self):
        """No longer a prospect, whatever his age: he was drafted, has been in the NBA, or plays in the G League
        after going undrafted (at the combine of a past draft: nobody goes back to college from there)."""
        if self.nba_seasons or self.ext.get("nba_stops") or self.ext.get("nba_deal"):
            return True
        pr = self.ext.get("prospect") or {}
        if (pr.get("draft") or {}).get("status") == "drafted":
            return True
        t = dt.date.today()
        coming = t.year if t.month < 7 else t.year + 1
        return self.league == "gl" and bool(pr.get("season")) and int(pr["season"]) < coming

    @property
    def draft(self):
        """Draft prospect: "Draft" in Alberto's viewer ("dr" in hub-data.json,
        typed or by age). Data without "dr" falls back to the viewer's age
        rule: he turns 19 to 22 in the coming draft's year."""
        r = self.rank or {}
        if self.had_his_draft:
            return False
        if "dr" in r:
            return bool(r["dr"])
        if not self.birth:
            return False
        t = dt.date.today()
        year = t.year if t.month < 7 else t.year + 1
        return year - 22 <= int(str(self.birth)[:4]) <= year - 19

    @property
    def nba_seasons(self):
        """How many NBA seasons he has, or None if we do not know."""
        r = self.rank or {}
        n = r.get("nba_seasons")   # Alberto's "nba_exp" is an age estimate for some players: not this
        if n is None:
            n = NBA_EXP.get(str(r.get("id")))
        if n and self.age and n > self.age - 18:
            return None            # more seasons than his age allows: a father's record
        return n

    @property
    def nba_exp(self):
        return self.nba_seasons or 0

    @property
    def nba_exp_text(self):
        return "–" if self.nba_seasons is None else str(self.nba_seasons)

    def totals(self):
        """[min, pts, reb, oreb, ast, stl, blk, tov, pf, fgm, fga, tpm, tpa, ftm, fta] over his games."""
        t = [0.0] * 15
        for _, _, r in self.games:
            vals = [r[MIN], r[PTS], r[REB], r[OREB], r[AST], r[STL], r[BLK], r[TOV], r[PF],
                    r[FGM], r[FGA], r[TPM], r[TPA], r[FTM], r[FTA]]
            for i, v in enumerate(vals):
                t[i] += v or 0
        return t


class Team:
    def __init__(self, league, name, flag):
        self.league = league
        self.name = name
        self.flag = flag
        self.slug = None
        self.games = []   # [(game, side)] oldest first
        self.next = []    # upcoming
        self.stand = None  # standings row (current phase)
        self.group = None
        self.place = None
        self.players = []


class Game:
    def __init__(self, league, g):
        self.league = league
        self.id = str(g["id"])
        self.d = g["d"]
        self.raw = g
        for s in "ah":  # empty stat cells in the feed count as 0
            g[s]["p"] = [[r[0]] + [(v or 0) for v in r[1:16]] + list(r[16:]) for r in g[s]["p"]]
        self.a, self.h = g["a"], g["h"]
        mins = max(sum((p[MIN] or 0) for p in g[s]["p"]) for s in "ah")
        # Overtime from team minutes played, never the feed's flag. Both teams must show the same
        # extra time (within 5 team minutes), and it must fit the league's overtime:
        # EuroLeague: 5-minute periods, so the extra lands within 5 of 25, 50, 75 or 100.
        # G League: one untimed period (first to the tied score + 7), so 5-40 extra minutes, always "OT"
        # (a quick one is 1-2 minutes, 6-10 team minutes; regular games land within 2 of 240).
        # Anything else is a feed error: no tag (self.ot_suspect keeps it for the build report).
        ex = [sum((p[MIN] or 0) for p in g[s]["p"]) - REG_MIN[league] for s in "ah"]
        agree = abs(ex[0] - ex[1]) <= 5
        avg = (ex[0] + ex[1]) / 2
        self.ot, self.ot_periods = False, 0
        if league == "gl":
            if agree and 5 <= avg <= 40:
                self.ot, self.ot_periods = True, 1
        else:
            k = round(avg / 25)
            if agree and 1 <= k <= 4 and abs(avg - 25 * k) <= 5:
                self.ot, self.ot_periods = True, k
        self.ot_suspect = not self.ot and (max(ex) > 12 or bool(g.get("ot")))
        self.winner = "a" if g["a"]["s"] > g["h"]["s"] else "h"
        # Team minutes that can't be right (feed error): kept for the box score only,
        # never used for the "Last night" lead, its notes or season highs.
        tm = [sum((p[MIN] or 0) for p in g[s]["p"]) for s in "ah"]
        self.broken = any(m > 300 or m < 200 for m in tm)

    def side(self, s):
        return self.a if s == "a" else self.h


class League:
    def __init__(self, raw, today):
        self.key = raw["key"]
        self.path = LEAGUE_PATH[self.key]
        self.name = LEAGUE_NAME[self.key]
        self.raw = raw
        self.today = today
        self.games = sorted((Game(self.key, g) for g in raw["games"]), key=lambda g: (g.d, g.id))
        # NO BOX SCORE BEFORE ITS GLOBAL RATING (Alberto, Dec 2026): a game joins
        # the site once a row of it carries its Global Rating (index GR), usually
        # within half an hour. Only when the league has rated games at all, so
        # data from before the per-game rating never empties the site.
        rated = lambda g: any(game_gr(r) is not None for sd in "ah" for r in g.side(sd)["p"])  # noqa: E731
        if any(rated(g) for g in self.games):
            self.waiting = [g for g in self.games if not rated(g)]
            self.games = [g for g in self.games if rated(g)]
        else:
            self.waiting = []
        self.next = sorted(raw["next"], key=lambda g: (g["d"], str(g["id"])))
        self.teams: dict[str, Team] = {}
        for n, t in raw["teams"].items():
            self.teams[n] = Team(self.key, n, t.get("flag"))
        for g in self.games:
            for s in "ah":
                self.teams[g.side(s)["n"]].games.append((g, s))
        for g in self.next:
            for s in ("a", "h"):
                if g[s] in self.teams:
                    self.teams[g[s]].next.append(g)
        self.phase = raw["stand"].get("phase") or "reg"
        self.groups = raw["stand"]["groups"]
        self._place_teams()
        self.players: dict[str, Player] = {}
        self._build_players()

    def key_for(self, name):
        return norm_name(name)

    def cur_groups(self):
        gs = [g for g in self.groups if (g.get("phase") or self.phase) == self.phase]
        return gs or self.groups

    def _place_teams(self):
        for g in self.cur_groups():
            for i, r in enumerate(g["rows"], 1):
                t = self.teams.get(r["team"])
                if t:
                    t.stand, t.group, t.place = r, g, i

    def _build_players(self):
        by_key = {}
        for tname, t in self.raw["teams"].items():
            for row in t["players"]:
                k = norm_name(row["name"])
                p = by_key.get(k) or Player(self.key, k)
                by_key[k] = p
                p.rows.append(row)
                p.name = p.name or row["name"]
        for r in self.raw["rank"]:
            k = norm_name(r["name"])
            p = by_key.get(k) or Player(self.key, k)
            by_key[k] = p
            p.rank = r
            p.name = r["name"]
        # games: a box row belongs to the player of that name on that team
        team_of = {(norm_name(row["name"]), tname) for tname, t in self.raw["teams"].items() for row in t["players"]}
        for g in self.games:
            for s in "ah":
                tm = g.side(s)["n"]
                for r in g.side(s)["p"]:
                    k = norm_name(r[NAME])
                    if (k, tm) in team_of and k in by_key:
                        p = by_key[k]
                        p.games.append((g, s, r))
                        if tm not in p.teams:
                            p.teams.append(tm)
        for p in by_key.values():
            p.team = (p.rank or {}).get("team") or (p.teams[-1] if p.teams else p.rows[0]["team"])
            if p.team not in p.teams:
                p.teams.append(p.team)
            p.birth = birth_from_ages(p.ages, self.today)
            # ages that disagree between his ranked row and his team rows (report for Alberto)
            if p.rank:
                other = {r.get("ages") for r in p.rows if r.get("ages") and r.get("ages") != p.rank.get("ages")}
                if other:
                    p.age_conflict = (p.rank.get("ages"), sorted(other))
            for t in p.teams:
                if t in self.teams and p not in self.teams[t].players:
                    self.teams[t].players.append(p)
        self.players = by_key

    def indexed(self, p: Player, min_games: int) -> bool:
        return p.rank is not None and p.gp >= min_games

    def records_before(self):
        """Win-loss of every team before each game date: {(team, date): (w, l)}."""
        rec = defaultdict(lambda: [0, 0])
        out = {}
        for g in self.games:
            for s in "ah":
                n = g.side(s)["n"]
                out[(n, g.d, g.id)] = tuple(rec[n])
            for s in "ah":
                n = g.side(s)["n"]
                rec[n][0 if s == g.winner else 1] += 1
        return out

    def form(self, team: Team, n=5):
        res = []
        for g, s in team.games[-n:]:
            res.append("W" if s == g.winner else "L")
        return "".join(res)


# ------------------------------------------------------------------ matching
def _bd_ok(a, b, exact_name: bool, tolerance=1):
    d = days_apart(a, b)
    if d is None:
        return False
    return d <= tolerance or (exact_name and d <= 31)


def match_players(leagues: list[League], src: Sources):
    for L in leagues:
        for p in L.players.values():
            match_one(L, p, src)


def match_one(L: League, p: Player, src: Sources):
    n = norm_name(p.name)
    ext = p.ext
    # 1. NBA id: G League team rows carry NBA.com ids; EuroLeague uses name + birth date
    if L.key == "gl":
        ids = [str(r["id"]) for r in p.rows if str(r.get("id", "")).isdigit()]
        if ids:
            p.nba_id = ids[0]
    if not p.nba_id:
        for bn, b in src.bio_by_norm.get(n, []):
            if _bd_ok(b.get("bd"), p.birth, bn == p.name):
                rows = src.h2h_by_norm.get(n, [])
                if len(rows) == 1:
                    p.nba_id = str(rows[0][0])
                elif rows and p.birth:
                    by = int(p.birth[:4])
                    fit = [r for r in rows if 17 <= (r[3] or 0) - by <= 25]
                    if len(fit) == 1:
                        p.nba_id = str(fit[0][0])
                break
    h2h = src.h2h_by_id.get(p.nba_id) if p.nba_id else None
    if h2h:
        ext["h2h"] = h2h  # [id, name, slug, first, last, allstar, games, stem]
    # headshot stem (NBA-matched only)
    if p.nba_id:
        stem = (h2h[7] if h2h and len(h2h) > 7 and h2h[7] else None)
        if not stem:
            for s, f in src.headshots.items():
                if f.startswith(p.nba_id + "-"):
                    stem = f[:-5] if f.endswith(".webp") else f
                    break
        if stem and re.fullmatch(r"[0-9a-z-]+", stem):
            ext["headshot"] = stem
    # 2. Career Map: name + birth (±1 day; ±31 only with the exact same name)
    for c in src.cm_by_norm.get(n, []):
        if _bd_ok(c.get("bd"), p.birth, p.name in (c["n"], c.get("a"))):
            ext["careermap"] = c
            break
    # 3. G League section page: NBA id only (it has no birth dates)
    if p.nba_id and p.nba_id in src.gl_by_id:
        ext["gleague"] = src.gl_by_id[p.nba_id]
    # 4. Prospect Database: NBA id, else a unique name whose combine year fits his age
    pr = src.prospect_by_id.get(p.nba_id or "", [])
    if not pr and p.birth:
        by = int(p.birth[:4])
        cands = [x for x in src.prospect_by_norm.get(n, []) if 17 <= (x.get("season") or 0) - by <= 24]
        if len({x["slug"] for x in cands}) == 1:
            pr = cands
    if pr:
        ext["prospect"] = sorted(pr, key=lambda x: x.get("season") or 0)[-1]
    # 5. Contracts (2026-27 deal): name + birth date from the same sheet
    for cn, c, bd in src.contract_by_norm.get(n, []):
        if _bd_ok(bd, p.birth, cn == p.name):
            ext["contract"] = dict(c, name=cn)
            break
    # 6. Salary Season Finder: name, with the age in each season matching his birth year
    if p.birth:
        for sn, e in src.salary_by_norm.get(n, []):
            if e.get("slug") and (p.nba_id or ext.get("contract")):
                ext["salary"] = dict(e, name=sn)
                break
    # 7. Trade him list: NBA id, else name + birth date (contract sheet birthday)
    th = src.th_by_id.get(p.nba_id or "")
    if not th:
        for v in src.th_by_norm.get(n, []):
            bd = next((b for cn, c, b in src.contract_by_norm.get(n, []) if norm_name(cn) == n), None)
            if _bd_ok(bd, p.birth, v[3] == p.name):
                th = v
                break
    if th:
        ext["tradehim"] = th
    # on an NBA deal right now?
    c = ext.get("contract")
    ext["nba_deal"] = bool(th) or bool(c and c.get("team") and (c.get("st") or "").upper() in NBA_DEAL)
    # 8. NBA stops (era names) from the Career Map
    stops = []
    for st in (ext.get("careermap") or {}).get("stops", []):
        years, team, country = st[:3]
        if team in src.nba_names and (not stops or stops[-1][1] != team):
            stops.append((years, team))
    ext["nba_stops"] = stops
    # 9. Compare opponent: an All-Star of the same position group and era
    if h2h and p.nba_id:
        ext["compare"] = pick_opponent(p, h2h, src)


def pick_opponent(p: Player, h2h, src: Sources):
    first, last = h2h[3] or 0, h2h[4] or 0
    if not first:
        return None
    grp = POS_GROUP.get((p.pos or "").upper(), POS_GROUP.get(p.pos or "", "F"))
    best = None
    for name in src.opponents:
        s = slugify(name.replace(".", " "))
        v = src.compare.get(s)
        if not v:
            continue
        f, l, pg = (v[-3], v[-2], v[-1]) if len(v) >= 3 else (0, 0, "")
        if pg != grp or not f:
            continue
        overlap = min(last, l) - max(first, f) + 1
        mid = abs((first + last) / 2 - (f + l) / 2)
        score = (overlap >= 3, overlap if overlap >= 3 else 0, -mid, name)
        if best is None or score > best[0]:
            best = (score, name)
    if not best:
        return None
    opp = best[1]
    opp_row = next((r for r in src.h2h_by_norm.get(norm_name(opp), []) if r[5] == 1), None)
    pair = None
    if opp_row:
        a, b = sorted([int(p.nba_id), int(opp_row[0])])
        pair = src.pairs.get(f"{a}-{b}")
    return {"opp": opp, "p1": h2h[1], "pair": pair}
