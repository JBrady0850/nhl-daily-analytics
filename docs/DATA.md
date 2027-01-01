# The data file

The workflow writes one file a day, `app/data/latest.json`, and publishes it with the
app at `https://jbrady0850.github.io/nhl-daily-analytics/data/latest.json`. Anyone may
read it. `app/data/latest.js` holds the same data as `window.NDA_DATA = {...};` so the
app also works when opened as a plain file.

Every past version is in the repository history (`git log -- app/data/latest.json`).

`python -m nhlda check <file>` validates a file: the format name, and that it carries
no wager, account or chat wording.

## Top level

| Key | Type | Meaning |
| --- | --- | --- |
| `format` | text | Always `nhl-daily-analytics/1` for this layout. A breaking change gets a new number. |
| `data_version` | number | Version of the fields inside the format. |
| `generated_utc` | text | When the build finished, UTC, `YYYY-MM-DDTHH:MM:SSZ`. |
| `date` | text | The slate date, `YYYY-MM-DD`, on the league's US Central clock. |
| `season` | text | NHL season id, for example `20262027`. |
| `model_version` | text | Version of the prediction model. |
| `teams` | object | All 32 teams by abbreviation: `name`, `conference`, `division`, `record` (W-L-OTL), `pts`, `games_played`, and `logo` and `logo_dark` (the official primary logo on the NHL's image server, for light and dark backgrounds; the app loads it from there and keeps its own badge when it cannot). |
| `standings` | object | League standings from the NHL standings feed. See below. |
| `slate` | object | Today's games. See below. |
| `lines` | object | Lines and pairs for all 32 teams. See below. |
| `results` | object | Settled picks. See below. |
| `model` | object | Settings, learning and calibration. See below. |
| `injuries` | object | Every injured player the injury reports name, league-wide. See below. |
| `gamescore` | object | Each team's last finished game, scored player by player. See below. |
| `dfs` | object | DraftKings projections: `skaters` (top 30 by projection) and `goalies` (every probable starter, highest team win probability first, ties by projection). |
| `sources` | object | What loaded: goalie and injury counts, `injuries.sources` (the reports read: `espn`, `hockey_reference`, `daily_faceoff`) and `injuries.source` (the same joined with `+`, or `none`), market games, lines by source, request counts, build seconds. `starting_goalies.refused` and `lines.refused` (teams) say Daily Faceoff did not answer this update; `starting_goalies.cached_utc`, `lines.cached` and `lines.cached_utc` say its earlier answer was used instead. `team_form` (since 1.23.1, on game days): where each team's results this season came from (`source`: `stats_api`, or `score_pages` when the NHL's statistics service refuses), how many were read (`team_games`, two per game) and the days that could not be read in full (`missing_days`). |
| `problems` | list | Plain-text notes about anything that failed or fell back. Empty on a clean run. |
| `update` | object | Since 1.22.0: this file's update number and record. See below. |
| `update_log` | list | Since 1.22.0: the newest 30 update records, newest first (the first is `update`). |

## `update` and `update_log`

Every build of the data file gets the next number for its slate date. The record:

| Key | Meaning |
| --- | --- |
| `id` | `YYYY-MM-DD.N`, for example `2026-11-25.7`: the seventh update of the November 25 data. |
| `date`, `n` | The slate date and the number within it (1 for the first update of a day). |
| `utc` | When the update was built (the same as `generated_utc`). |
| `why` | Why it ran: `Scheduled update (9:00 AM Central)` or `(4:45 PM Central)`, `Game-day watch: ` and the goalie or lineup change it saw, `Run by hand`, or `Automatic update` (a backup run). |
| `changes` | What it changed from the file it replaced, one plain line each: goalies (name, and projected, confirmed or rotation guess), picks and win chances that moved 2 points or more before puck drop, final scores, Game Scores of newly finished games and rescored ones, games newly settled in the season record, the model's learning cycles, injury list additions, removals and status changes (six at most, then a count) and teams whose lines changed. Twelve lines at most; the first update of a day starts with `First update for ...`. |

The repository keeps the last 60 records in `state/updates.json`.

## `slate`

| Key | Meaning |
| --- | --- |
| `game_count`, `game_type` | Number of games and `REGULAR` or `PLAYOFF`. |
| `gate` | `floor`, `dynamic_gate` (rating points) and `cleared` (games that reached it). Information only. |
| `next` | The next game day after today: `date`, `game_count` and `matchups`. The app shows it when there are no games today. |
| `games` | One entry per game, highest win probability first. |

Each game:

| Key | Meaning |
| --- | --- |
| `game_id`, `matchup`, `away`, `home`, `start_utc`, `venue`, `state` | The NHL game id, `AWY @ HOM`, team abbreviations, start time in UTC, arena, and the NHL game state at this update: `FUT` or `PRE` before puck drop, `LIVE` or `CRIT` under way, `FINAL` or `OFF` over. |
| `projected`, `win_prob`, `rank` | The projected winner, its win probability (0 to 1), and its rank on the slate. |
| `home_win_prob`, `away_win_prob` | Both sides' probabilities. |
| `tier`, `confidence_pct` | `HIGH` (58.5 percent or more), `MODERATE` (54.0 to 58.4) or `LOW`. |
| `delta`, `gate_cleared` | The rating gap between the teams and whether it reached the day's gate. |
| `market` | `home_prob`, `away_prob` and `books`: the sportsbook consensus from the NHL score feed, margin removed. For comparison, and for the market blend once it passes its test (see `model.market_blend`). `null` when the feed has no lines. |
| `model_home_win_prob` | Only when the market blend is in use and the game has a line: the model's own home win probability; `home_win_prob`, `away_win_prob`, `projected`, `win_prob`, `tier` and `confidence_pct` then follow the blend. |
| `form_model` | Since 1.24.0: the version of the form weights behind the pick, `v2`, or `v1` (the earlier weights, also used in the playoffs). |
| `previous_home_win_prob` | Since 1.24.0, with `v2` only: the home win probability the earlier weights would have published for this game (blended with the market the same way). |
| `pick_locked` | `true` when the game had started by this update, so its pick and every other prediction field come from the last update before puck drop. A later update never changes or grades a different pick. |
| `result` | Only for a game that was over at this update: `away_score`, `home_score`, `last_period` (`REG`, `OT` or `SO`), `winner`, and `pick` (`win` or `loss`). The season record in `results` counts the game the next morning. |
| `home_side`, `away_side` | `raa` (team score), `pillars` (`p1_form`, `p2_absence`, `p3_motivation`, `p4_gvi`, `p5_friction`, `adj_raa`), `form`, `goalie`, `absences`. |

`goalie` holds `name`, `player_id`, `source` (`CONFIRMED`, `PROJECTED` or `ROTATION`),
`confirmed`, `last_start`, `days_rest`, `window_starts`, `window_toi_min`,
`season_sv_pct`, `gsax`, `hdsv_pct`, `gaa`, `games_played`, `reported_by`,
`source_url`, `reported_at` and `report_strength`. The season numbers are `null` for a
goalie who has not played this season (for example one just traded in); his
`window_starts` then come from last season. `reported_by`, `source_url`, `reported_at`
and `report_strength` appear only when Daily Faceoff named this goalie: the beat
writer whose post Daily Faceoff relays, the post's address (usually on X), when it was
posted (UTC), and how sure it is (`Confirmed`, `Likely`, or `null` when Daily Faceoff
names the goalie without a report). `dfo_named` appears only when Daily Faceoff named a starter who is not on the
NHL roster the update read; the card then shows the rotation guess and `problems`
says so. In `dfs.goalies`, `save_pct` and `gsax` are `null` for such a goalie, and his
projection uses last season's rates.

`form` holds shot shares (`l5_shot_share`, `l3_shot_share`, `ssn_shot_share`,
`venue_shot_share`), records (`l5_record`, `l3_record`), `ssn_goal_diff_pg`,
`ssn_xgf_pct`, `rest_days`, `venue`, `venue_games` and `l3_vs_l5_momentum`. Since
1.24.0 also `form_model` and `form2`: the four rates the weights in use read
(`l5_shot_share`, `ssn_shot_share`, `ssn_xg_share`, `goal_diff_pg`), after the pull
toward last season. Since 1.25.0 `season_totals` and `l5_totals` hold shots for, shots
against, goals for and goals against. The venue split and the last-3-games numbers are no longer used.

Each entry in `absences` holds `player_id`, `name`, `position`, `toi_share`,
`points_share`, `source` and an `injury_note` when the injury report has one. `source`
is `LINEUP_DIFF` (did not dress in the last game), `ESPN_INJURY_REPORT`,
`DFO_INJURY_REPORT` or `HR_INJURY_REPORT` (listed by ESPN, Daily Faceoff or
Hockey-Reference), or the lineup and a report joined, for example
`LINEUP_DIFF+ESPN_INJURY`.

Every `player_id` and `nhl_id` is the NHL's own player id. The player's official page is
`https://www.nhl.com/player/<id>`.

## `lines`

One object per team abbreviation:

| Key | Meaning |
| --- | --- |
| `source` | `daily_faceoff`, `shift_chart` (rebuilt from the last game; forward lines numbered by season points per game) or `none`. |
| `cached_utc` | Present only when Daily Faceoff did not answer this update and these are its earlier answer (kept up to three days in `state/dfo_cache.json`): when that answer was read. |
| `url`, `source_name`, `source_url`, `updated_at` | Where the combinations came from and when that source last changed them. |
| `error` | Why lines are missing, or `null`. |
| `lines` | Four forward lines: `line`, `players`, `totals`, `leaders`. |
| `pairs` | Three defense pairs: `pair`, `players`, `totals`. |

Each player has `name`, `pos`, `nhl_id`, `num` (since 1.23.0: his jersey number on today's NHL roster, or `null`), `pp` (power-play unit), `gtd`, `injury`, and
two stat windows, `last10` and `season`: `gp`, `g`, `a`, `p`, `sog`, `ppp`, `pim`,
`toi_pg` (minutes) and `toi_sec_pg`. Stats come from the NHL's per-game logs for the
current regular season only.

`totals` adds the same fields per window, plus `p_pg` and `sog_pg` (the sum of each
player's own per-game rate). `leaders` says, per window, whether the line leads its
team in points and shots per game, and whether that lead is tied.

## `results`

| Key | Meaning |
| --- | --- |
| `last_date`, `last_games` | The last settled day and its games: `matchup`, `projected`, `win_prob`, `tier`, `actual`, scores, `last_period` (`REG`, `OT` or `SO`), `correct`, `market_prob`. |
| `season` | `games`, `correct`, `accuracy`, `gate_cleared`, `gate_correct`, `gate_accuracy`, `brier`, `log_loss`, `by_tier`, `strong` (since 1.25.0: picks of 60 percent or more apart from the rest: `floor`, `games`, `correct`, `rest_games`, `rest_correct`), `market` (model and market log loss on games with a captured line, and how often they agreed), `calibration`, `first_date`, `last_date`. |

The full game-by-game record is `state/results_ledger.csv` in the repository.
`state/pick_details.csv` (since 1.25.0) keeps, for each settled game, the numbers behind
the pick: both teams' shots and goals, each goalie and whether he was confirmed, the
market's line used in the pick, and the last line read in the 20 minutes before puck
drop. It is a record for later tests; no pick reads it. `state/late_lines.json` holds
those late lines for 14 days.

## `standings`

| Key | Meaning |
| --- | --- |
| `as_of_utc` | When the NHL last updated its standings, UTC. |
| `wildcard_format` | `true` while the league uses the wild-card playoff format. |
| `teams` | All 32 teams in league order (see below). |

Each team: `team` (abbreviation), `conference`, `division`, `gp` (games played), `w`
(wins), `l` (regulation losses), `otl` (overtime and shootout losses), `pts`, `p_pct`
(points percentage, 0 to 1), `rw` (regulation wins), `row` (regulation plus overtime
wins), `gf`, `ga`, `diff` (goals for, against and the difference), `l10` (last 10 games
as W-L-OTL), `streak` (for example `W3`, `L1`, `OT2`, or `null`), `div_rank`,
`conf_rank`, `league_rank`, `wc_rank` (the NHL's own order within the division,
conference, league and wild-card race; `wc_rank` is `0` for the top three in each
division) and `clinch` (`x` playoff spot, `y` division, `z` conference, `p` Presidents'
Trophy, `e` eliminated, or `null`).

## `model`

| Key | Meaning |
| --- | --- |
| `settings_in_use`, `baseline`, `candidate` | `h` (home ice in rating points), `k` (logistic slope) and `w` (the five pillar weights). `candidate` is the setting under test, proposed at the last learning cycle; `null` before the first cycle. |
| `learning` | `games`, `next_at`, `cycles`, `accepted_cycles`, `forward` (the candidate's score on unseen games: `games`, `mean_gain`, `t`, `passed`), `min_forward`, `forward_t` (the lead required, in standard errors, negative), `forward_max` (the latest games the record keeps), `last`, `candidate_from` (settled games when the candidate was proposed) and `scores` (`in_use`, `candidate`, `baseline`, each `log_loss`, `brier` and `accuracy` on this season's settled games at the last cycle; the candidate was fit on those games). `left_out` (since 1.23.2): `games`, `from` and `to`, the settled games the learning does not count because their picks were made without this season's team form; `games` above does not include them. |
| `market_blend` | The market blend test (1.18.0): `weight` (the model's share, 0.5), `since` (only games played from this date count), `in_use`, `adopted_utc`, `games` (settled games with a line since `since`), `mean_gain` (log loss per game, positive when the blend did better than the published probability), `t`, `min_games` (40) and `required_t` (-2.0). Once `in_use`, the test stays as it stood when it passed. |
| `form_comparison` | Since 1.24.0: the published picks beside those of the earlier form weights on the same settled games: `games`, `since`, `correct`, `previous_correct`, `log_loss`, `previous_log_loss`, `disagree` (games where only one was right) and `disagree_correct` (of those, the ones the weights in use got right). Only `games` (0) before the first settled game. `learning.form_model` names the version the learning runs on; it started again when the version changed. |
| `calibration` | Probability bands: `lo`, `hi`, `games`, `correct`, `hit_rate`, `mean_prob`. |

## `injuries`

`sources`: the reports read, in order of preference (`espn`, `hockey_reference`,
`daily_faceoff`). `players`: one row per injured player, team by team, shortest
absence first. The first report that names a player supplies his row.

| Field | Meaning |
| --- | --- |
| `team` | Team abbreviation. |
| `name` | Player name as the report spells it. |
| `player_id` | NHL player id (text), from the NHL roster list or the NHL's player search; `null` when not found. |
| `position` | `C`, `L`/`LW`, `R`/`RW`, `D` or `G`; `null` when unknown. |
| `status` | `GTD` game-time decision, `DTD` day to day, `OUT`, `IR` injured reserve, `LTIR` long-term injured reserve, `IR-NR` injured non-roster, `SUSP` suspended. |
| `injury` | Body part, with ESPN's detail in brackets (`Hip (surgery)`); `Undisclosed`; or `null`. |
| `reported` | Date of the latest report, `YYYY-MM-DD`, or `null`. |
| `return_est` | ESPN's estimated return date (today or later), or `null`. |
| `note` | The report's short comment, or `null`. |
| `source` | `ESPN`, `HR` (Hockey-Reference) or `DFO` (Daily Faceoff). |
| `in_lineup` | Present and `true` when Daily Faceoff has him in today's lineup anyway. |

Ids the roster list lacks (players on long-term or non-roster injured reserve) come
from the NHL's public player search and are kept in `state/injury_ids.json` between
runs, so each name is looked up once.

## `gamescore`

`teams` holds one entry per team that has a scored game, keyed by abbreviation, and
`credit` names the sources. Each entry:

| Key | Meaning |
| --- | --- |
| `game_id`, `date`, `opp`, `home` | The NHL game id, its date, the opponent, and whether the team was at home. |
| `for`, `against`, `last_period`, `result` | The final score from the team's side, `REG`, `OT` or `SO`, and `W`, `L` or `OTL`. |
| `inputs`, `pending` | `inputs` is `full` (the NHL's shift charts and MoneyPuck's shot values), `estimated` (the shift charts, with each unblocked shot valued at MoneyPuck's season average for shots of its type from its distance, because MoneyPuck had not posted the game; goalie `xga` and `gsax` are then null), or `production` (no shift charts: only the production parts are scored). `pending` is true while better inputs are still expected: a game appears as soon as it is final, usually `estimated` on the evening of the game, and a later update replaces it with the full score once MoneyPuck posts. Two days after the game the score is final (`pending` false). |
| `skaters` | Forwards then defensemen, each best first: `id`, `name`, `pos`, `num` (since 1.23.0: the jersey number he wore in the game, from the NHL play-by-play's roster, else the last one known, else today's roster; `null` when none has it), `toi` (minutes, the NHL boxscore's), `gs` (the Game Score, the sum of the eight parts), `o` and `d` (offense and defense, each `[production, play driving, special teams, usage]`; the app draws `o` as the top bar and `d` as the bottom bar), and `box` (`g`, `a1`, `a2`, `sog`, `blk`, `pd` penalties drawn, `pt` penalties taken). |
| `goalies` | `id`, `name`, `num` (as for skaters), `shots` faced and `ga` (the NHL boxscore's), `xga` (MoneyPuck's expected goals of the unblocked shots he faced, its own figure for him) and `gsax` (`xga` minus `ga`). |
| `trend_games` | Since 1.19.0: the team's last games (up to ten), oldest first, each `game`, `date`, `opp`, `home` and `result`; the last one is this game. |
| `skaters[].trend` | Since 1.19.0: `g` (his Game Score in each of `trend_games`, null where he did not play), `n` (games he played), `avg` (his average over them), `slope` (his least-squares trend, Game Score per game, null under two games) and `drag` (true when he played at least five, `avg` is -0.05 or lower, since 1.22.0, and `slope` is zero or less: he is dragging the team down). |
| `skaters[].cols` | Since 1.21.0: his Game Score in six parts that add up to `gs` (within rounding): `gc` goal creation (goals 0.75, first assists 0.70, second assists 0.55, shots 0.075), `on_o` and `on_d` (5-on-5 on-ice play driving, offense and defense), `pp` (power play), `pen` (penalties drawn minus taken, 0.15 each) and `other` (faceoffs, blocked shots, the penalty kill and the usage adjustment: the rest of `gs`). The My Teams table "Game Score by part" shows them. |
| `trend_others` | Since 1.20.0: every other skater who played for the team in `trend_games` but not in this game, forwards first, then most games played: `id`, `name`, `pos`, `num` (since 1.23.0: his jersey number, the last one known, else today's roster), `trend` (as above), `on_roster` (true when he is on the team's NHL roster today, false when he is not, null when the rosters could not be read) and `now_team` (the team whose roster he is on today, when it is another team, else null). Goalies are not included. |

The model is this app's own, in the units of the public Game Score (Dom Luszczyszyn,
Hockey Graphs, 2016):

- Production. Offense: 0.75 per goal, 0.70 per first assist, 0.55 per second assist,
  0.075 per shot on goal, 0.15 per penalty drawn, 0.01 per faceoff won minus 0.01 per
  faceoff lost. Defense: 0.05 per blocked shot minus 0.15 per penalty taken.
- Play driving, at 5 on 5 while he was on the ice. Offense: 0.9 x (expected goals for
  minus the league rate for his 5-on-5 time) + 0.15 x (goals for minus the league
  rate). Defense: the same for expected goals and goals against, the other way round.
- Special teams. Offense: 0.15 x (power-play goals for on the ice minus the league
  power-play rate for his power-play time). Defense: 0.15 x (the league rate for his
  short-handed time minus the goals against on the ice).
- Usage, at 5 on 5: -0.45 x hours x [(teammates' season on-ice xGF/60 - league) +
  (opponents' xGA/60 - league)] for offense, and -0.45 x hours x [(league -
  teammates' xGA/60) + (league - opponents' xGF/60)] for defense, from MoneyPuck's
  season rows, each shrunk toward the league with one hour of league play and weighted
  by the seconds shared.

Who was on the ice comes from the NHL shift charts; the strength (5 on 5, power play,
penalty kill, empty net) from the play-by-play `situationCode`; expected goals for each
unblocked shot from MoneyPuck's season shot file, updated nightly, matched on period,
second (within two) and shooter, each MoneyPuck shot used once (exact seconds first).
League rates come from MoneyPuck's season team file. Shots on goal, blocked shots, time
on ice and each goalie's shots and goals against are the NHL boxscore's official
numbers; a shot that hits the shooter's own teammate is not a block, and a shift the
shift chart lists twice counts once. A game is scored the first update after both are
published (usually the next morning) and again at every update for three days after
the game, so the NHL's later corrections reach the app; a run that cannot read the
shot values keeps the earlier full score. `state/gamescore.json` keeps each team's
latest scored game, and `state/gamescore_history.json` (1.19.0) each team's last ten
games, every skater's Game Score in each. Each update reads the NHL's weekly schedule
back to each team's tenth-last game and scores any of those games the history lacks
(on the first run, the season so far; at most 200 a run). When the NHL's shift chart
feed returns no rows for a game (it later empties for many games), the shifts come
from the NHL's official time-on-ice reports (`TH` home and `TV` visitor, HTML), each
player matched by sweater number; on two games with both, each skater's Game Score
from the reports was within 0.11 of the feed's (mean 0.006).

## `dfs`

Skaters: `player_id`, `name`, `team`, `opp`, `position`, `avg_toi_min`, `proj_goals`,
`proj_assists`, `proj_points`, `proj_sog`, `proj_blocks`, `proj_hits`, `dk_proj`.

Goalies: `player_id`, `name`, `team`, `opp`, `win_prob`, `save_pct`, `gsax`, `dk_proj`.
