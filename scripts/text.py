"""Sentences for the daily dashboard, filled from data. Several wordings per type,
picked by a hash of the game and player so the same night always reads the same
(stable pages, stable sitemap dates). No model-written text."""
from __future__ import annotations

import zlib

from model import AST, BLK, FGA, FGM, FTA, FTM, MIN, PTS, REB, STL, TOV, TPA, TPM, game_score


def pick(options, *seed):
    h = zlib.crc32("|".join(str(s) for s in seed).encode())
    return options[h % len(options)]


def stat_line(r) -> str:
    """'31 points, 9 rebounds, 6 assists' with only what stands out."""
    parts = [f"{r[PTS]} point{'s' if r[PTS] != 1 else ''}"]
    if r[REB] >= 5:
        parts.append(f"{r[REB]} rebounds")
    if r[AST] >= 4:
        parts.append(f"{r[AST]} assists")
    if r[STL] >= 3:
        parts.append(f"{r[STL]} steals")
    if r[BLK] >= 3:
        parts.append(f"{r[BLK]} blocks")
    if len(parts) == 1 and r[REB]:
        parts.append(f"{r[REB]} rebounds")
    return join(parts)


def shooting(r) -> str:
    s = f"{r[FGM]}-of-{r[FGA]} shooting"
    if r[TPM] >= 3:
        s += f", {r[TPM]}-of-{r[TPA]} from three"
    return s


def join(parts):
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def record(wl):
    return f"{wl[0]}-{wl[1]}"


# Every function returns a list of segments: plain strings and ("p", key) / ("t", team) / ("g", game id)
# tokens that the page renders as links, so names are escaped and linked in one place.

def lead_sentence(g, side, r, win):
    opp = g.side("h" if side == "a" else "a")["n"]
    res = "win" if win else "loss"
    opts = [
        [f"{stat_line(r)} on {shooting(r)} in a {g.side(side)['s']}-{g.side('h' if side == 'a' else 'a')['s']} {res} against ", ("t", opp), "."],
        [f"{shooting(r).capitalize()} for {stat_line(r)}, in a {res} against ", ("t", opp), "."],
        [f"Best game of the night: {stat_line(r)} against ", ("t", opp), f", {shooting(r)}."],
    ]
    return pick(opts, g.id, r[0], "lead")


def short_stats(r) -> str:
    """'39 pts, 5 reb, 4 ast' (+ stl/blk when 3 or more)."""
    out = [f"{r[PTS]} pts", f"{r[REB]} reb", f"{r[AST]} ast"]
    if r[STL] >= 3:
        out.append(f"{r[STL]} stl")
    if r[BLK] >= 3:
        out.append(f"{r[BLK]} blk")
    return ", ".join(out)


def _vs(side):
    return " vs " if side == "h" else " at "


def note_big_game(g, side, r, key):
    opp = g.side("h" if side == "a" else "a")["n"]
    return [("p", key), f": {short_stats(r)}{_vs(side)}", ("t", opp)]


def note_upset(g, before):
    w, l = g.winner, ("h" if g.winner == "a" else "a")
    W, Lo = g.side(w), g.side(l)
    wr, lr = before[(W["n"], g.d, g.id)], before[(Lo["n"], g.d, g.id)]
    return ["Upset: ", ("ts", W["n"]), f" ({record(wr)}) ", ("g", g.id, f"{W['s']}-{Lo['s']}"), " over ", ("ts", Lo["n"]), f" ({record(lr)})"]


def note_ot(g):
    tag = "OT" if g.ot_periods <= 1 else f"{g.ot_periods}OT"
    return [("ts", g.a["n"]), f" {g.a['s']}, ", ("ts", g.h["n"]), f" {g.h['s']} (", ("g", g.id, tag), ")"]


def note_season_high(g, side, r, key, prev_high, stat_name):
    opp = g.side("h" if side == "a" else "a")["n"]
    v = {"points": (r[PTS], "pts"), "rebounds": (r[REB], "reb"), "assists": (r[AST], "ast")}[stat_name]
    return [("p", key), f": season-high {v[0]} {v[1]} (was {prev_high}){_vs(side)}", ("t", opp)]


def note_debut(g, side, r, key):
    opp = g.side("h" if side == "a" else "a")["n"]
    return [("p", key), f": {short_stats(r)} in his first game{_vs(side)}", ("t", opp)]
