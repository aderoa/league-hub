# League hub data

Built by `hub_preview.py` on the Global Rating machine and pushed here by
`python hub_preview.py --push`. Computed figures only.

- `hub-data.json` -- the data, for the HoopsMatic page:
  https://raw.githubusercontent.com/aderoa/league-hub/main/hub-data.json
- `index.html` -- the preview page built from the same data.

## hub-data.json

```
season   "2026-27"          min    minimum games for the rankings
today    build date          built  build time
flags    {code: image}       flag images, keyed by the codes used below
leagues  [EuroLeague, G League], each:
  key "el" | "gl", title
  games   played: {id, d (date), ph (phase), ot,
                   a / h: {n team, s score, p: [player rows]}}
          player row: [0 name, 1 min, 2 pts, 3 reb, 4 oreb, 5 ast, 6 stl,
                       7 blk, 8 tov, 9 pf, 10 fgm, 11 fga, 12 fg3m, 13 fg3a,
                       14 ftm, 15 fta, 16 flag code, 17 nationality,
                       18 Global Rating in this game (null until rated)]
  next    to come: {id, d, a (away), h (home)}
  stand   {groups: [{title, phase, rows: [{team, gp, w, l, pct, pf, pa,
                      home, away, form, q}], zones: [[up to rank, label, key]]}],
           phase, note}
  bracket EuroLeague: {type "el", seeds, pi, po, ff}
          G League:   {type "gl", phase, showcase, conf, po}
          pi / po / ff: {"teamA|teamB": [wins A, wins B]}
  rank    ranked players, by Global Rating: {id, name, team, age (years),
          ages ("22-234"), pos, nat, natg (grouped countries), flag, gp, w,
          n3, t: [min, pts, reb, oreb, ast, stl, blk, tov, pf, fgm, fga,
          ftm, fta, fg3m, fg3a] (totals), gr (Global Rating), rv (Real Value,
          dollars), rvc (the games the Real Value counts), iv (International
          Real Value: what a FIBA club would pay, gross, dollars),
          nba_exp (NBA seasons: those on record, or for a player on an NBA
          contract now an estimate from his age; null with no Real Value),
          nba_seasons (NBA seasons on record)}
  teams   {team: {flag, players: [same shape as rank, for that team]}}
```

rvc: window [from, to]; comps [[competition, games, min, pts, reb, ast,
GR]] (per game). League factors and the steps of the value are not
published.
