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


def note_big_game(g, side, r, key):
    opp = g.side("h" if side == "a" else "a")["n"]
    gs = game_score(r)
    opts = [
        [("p", key), f" put up {stat_line(r)} against ", ("t", opp), f" ({shooting(r)})."],
        [("p", key), f" had {stat_line(r)} against ", ("t", opp), "."],
        [("p", key), f" went for {stat_line(r)} in ", ("g", g.id, "the game against " + opp), "."],
    ]
    return pick(opts, g.id, r[0], "big", gs)


def note_upset(g, before):
    w, l = g.winner, ("h" if g.winner == "a" else "a")
    W, Lo = g.side(w), g.side(l)
    wr, lr = before[(W["n"], g.d, g.id)], before[(Lo["n"], g.d, g.id)]
    opts = [
        ["Upset of the night: ", ("t", W["n"]), f" ({record(wr)}) beat ", ("t", Lo["n"]), f" ({record(lr)}), ",
         ("g", g.id, f"{W['s']}-{Lo['s']}"), "."],
        [("t", W["n"]), f" came in at {record(wr)} and still beat ", ("t", Lo["n"]), f" ({record(lr)}), ",
         ("g", g.id, f"{W['s']}-{Lo['s']}"), "."],
        ["The biggest surprise: ", ("t", W["n"]), f", {record(wr)} before the game, took down ", ("t", Lo["n"]),
         f" ({record(lr)}) ", ("g", g.id, f"{W['s']}-{Lo['s']}"), "."],
    ]
    return pick(opts, g.id, "upset")


def note_ot(g):
    w, l = g.winner, ("h" if g.winner == "a" else "a")
    W, Lo = g.side(w), g.side(l)
    periods = "overtime" if g.ot_periods <= 1 else f"{g.ot_periods} overtimes"
    opts = [
        [("t", W["n"]), f" needed {periods} to beat ", ("t", Lo["n"]), ", ", ("g", g.id, f"{W['s']}-{Lo['s']}"), "."],
        [("t", W["n"]), " and ", ("t", Lo["n"]), f" went to {periods}; ", ("t", W["n"]), " won it ",
         ("g", g.id, f"{W['s']}-{Lo['s']}"), "."],
    ]
    return pick(opts, g.id, "ot")


def note_season_high(g, side, r, key, prev_high, stat_name):
    opts = [
        [("p", key), f" scored a season-high {r[PTS]} points" if stat_name == "points" else
         f" grabbed a season-high {r[REB]} rebounds" if stat_name == "rebounds" else
         f" handed out a season-high {r[AST]} assists",
         f" (his previous best this season was {prev_high}).", ],
        ["Season high for ", ("p", key), ": " + (f"{r[PTS]} points" if stat_name == "points" else
                                              f"{r[REB]} rebounds" if stat_name == "rebounds" else
                                              f"{r[AST]} assists") + f", up from {prev_high}."],
    ]
    return pick(opts, g.id, r[0], "high", stat_name)


def note_debut(g, side, r, key):
    team = g.side(side)["n"]
    opts = [
        [("p", key), f" played his first game of the season for ", ("t", team), f": {stat_line(r)}."],
        ["First game of the season for ", ("p", key), f" with ", ("t", team), f", and {stat_line(r)}."],
    ]
    return pick(opts, g.id, r[0], "debut")
