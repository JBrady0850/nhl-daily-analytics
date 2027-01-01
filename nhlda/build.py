"""Daily build: price the slate, settle results, run the learning cycle, build
lines for all 32 teams, and write the app's data file.

Outputs
  <out>/latest.json   the public data file (format nhl-daily-analytics/1)
  <out>/latest.js     the same data as `window.NDA_DATA = {...}` so the app also
                      works when opened straight from a downloaded folder
  <state>/...         results ledger, learning state, one compact file per
                      slate (used to settle results the next day), player list
Free public sources only (NHL web and stats APIs, MoneyPuck, Daily Faceoff,
Hockey-Reference). No keys, no accounts, nothing personal.
"""
import asyncio
import datetime as dt
import json
import logging
import os

import aiohttp

from . import core as C
from . import intel as I
from . import raa_core as R
from .data import (Fetcher, SlateDetector, TeamGameLog, MoneyPuckLoader, StandingsResolver,
                   PlayoffSeriesResolver, GAME_TYPE_PLAYOFFS, season_string, next_slate,
                   fetch_market_odds, fetch_finals)
from .lines import all_team_lines, dfo_goalies_with_cache, dfo_note
from . import gamescore as GS
from . import updates as U

FORMAT = "nhl-daily-analytics/1"
# Official team logos stay on the NHL's own image server; the app shows them from
# there and falls back to its own badges. Primary marks for light and dark backgrounds,
# checked for all 32 teams on 2026-10-26 (the standings feed names Washington's
# secondary mark, so the address is built from the abbreviation instead).
LOGO_BASE = "https://assets.nhle.com/logos/nhl/svg/"
APP_DATA_VERSION = 1
log = logging.getLogger("nhlda.build")

# Keys that must never reach the public file (checked by `python -m nhlda check`):
# anything about stakes, wagers, mail or chat commands. Hockey points (goals plus
# assists) are fine and appear throughout.
FORBIDDEN_KEYS = {"allocation", "balance", "base_net", "discord", "commands", "bet", "bets",
                  "playable", "reserve", "pool", "stake", "staked", "wager", "funded",
                  "email", "recipient", "gmail", "authorized", "points_staked"}
FORBIDDEN_TEXT = ("!bet", "@gmail.", "discord")


def _r(x, n=4):
    return round(x, n) if isinstance(x, (int, float)) else x


# NHL game states: a game has started once it is live, and is over once the league
# marks it final (FINAL) or closes it (OFF)
STARTED_STATES = {"LIVE", "CRIT", "FINAL", "OFF"}
FINAL_STATES = {"FINAL", "OFF"}


def jersey_numbers(lines, roster):
    """Set num (the jersey number on today's NHL roster, or None) on every player of
    every team's lines and pairs. roster: {player id: master-list entry} or None."""
    for t in (lines or {}).values():
        for grp in ("lines", "pairs"):
            for ln in (t or {}).get(grp) or []:
                for p in ln.get("players") or []:
                    p["num"] = ((roster or {}).get(str(p.get("nhl_id") or "")) or {}).get("jersey")
    return lines


def previous_games(out_dir, target_date):
    """Today's priced games from the file the last update wrote, keyed by game id
    (matchup when there is no id). Empty when that file is for another day."""
    try:
        prev = json.load(open(os.path.join(out_dir, "latest.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if prev.get("date") != target_date:
        return {}
    return {str(g.get("game_id") or g.get("matchup")): g
            for g in (prev.get("slate") or {}).get("games") or [] if g.get("projected")}


def settle_started(games, prev, finals):
    """A game that has started keeps the pick from the last update before puck drop
    (pick_locked), so a later update never changes or grades a different pick. A
    game the league has closed gets its final score and the pick's result."""
    out = []
    for g in games:
        key = str(g.get("game_id") or g.get("matchup"))
        if g.get("state") in STARTED_STATES and key in prev:
            keep = {k: v for k, v in prev[key].items() if k not in ("rank", "result", "state")}
            g = dict(keep, state=g.get("state"), pick_locked=True)
        fin = (finals or {}).get(f"{g.get('away')}_vs_{g.get('home')}")
        if g.get("state") in FINAL_STATES and fin and g.get("projected"):
            g["result"] = {"away_score": fin["away_score"], "home_score": fin["home_score"],
                           "last_period": fin["last_period"], "winner": fin["winner"],
                           "pick": "win" if fin["winner"] == g["projected"] else "loss"}
        out.append(g)
    return out


def _pillars(p):
    return {k: _r(p.get(k), 3) for k in ("p1_form", "p2_absence", "p3_motivation", "p4_gvi",
                                         "p5_friction", "adj_raa") if k in p}


def _goalie(g):
    keep = ("name", "player_id", "source", "confirmed", "last_start", "days_rest", "window_starts",
            "window_toi_min", "season_sv_pct", "gsax", "hdsv_pct", "gaa", "games_played", "dfo_named")
    out = {k: g.get(k) for k in keep if k in g}
    intel = g.get("intel") or {}
    if intel:
        out["reported_by"] = intel.get("reported_by")
        out["source_url"] = intel.get("source_url")
        # 1.17.0: when the beat writer's post was made, and how sure it is (Daily
        # Faceoff's Confirmed or Likely; none when it names the goalie without a report)
        out["reported_at"] = intel.get("reported_at") if intel.get("reported_by") else None
        out["report_strength"] = intel.get("strength")
    return out


def _absence(a):
    return {k: a.get(k) for k in ("player_id", "name", "position", "toi_share", "points_share", "source", "injury_note")
            if k in a}


def standings_from(d):
    """Team names and the league standings from the NHL standings feed.
    Returns (names by abbreviation, standings block for the public file)."""
    names, rows = {}, []
    for t in (d or {}).get("standings") or []:
        ab = (t.get("teamAbbrev") or {}).get("default")
        if not ab:
            continue
        names[ab] = {"name": (t.get("teamName") or {}).get("default", ab),
                     "conference": t.get("conferenceName"), "division": t.get("divisionName"),
                     "record": f"{t.get('wins', 0)}-{t.get('losses', 0)}-{t.get('otLosses', 0)}",
                     "pts": t.get("points"), "games_played": t.get("gamesPlayed"),
                     "logo": f"{LOGO_BASE}{ab}_light.svg", "logo_dark": f"{LOGO_BASE}{ab}_dark.svg"}
        rows.append({
            "team": ab, "conference": t.get("conferenceName"), "division": t.get("divisionName"),
            "gp": t.get("gamesPlayed"), "w": t.get("wins"), "l": t.get("losses"), "otl": t.get("otLosses"),
            "pts": t.get("points"),
            "p_pct": round(t["pointPctg"], 4) if isinstance(t.get("pointPctg"), (int, float)) else None,
            "rw": t.get("regulationWins"), "row": t.get("regulationPlusOtWins"),
            "gf": t.get("goalFor"), "ga": t.get("goalAgainst"), "diff": t.get("goalDifferential"),
            "l10": f"{t.get('l10Wins', 0)}-{t.get('l10Losses', 0)}-{t.get('l10OtLosses', 0)}",
            "streak": f"{t.get('streakCode') or ''}{t.get('streakCount') or ''}" or None,
            "div_rank": t.get("divisionSequence"), "conf_rank": t.get("conferenceSequence"),
            "league_rank": t.get("leagueSequence"), "wc_rank": t.get("wildcardSequence"),
            "clinch": t.get("clinchIndicator")})
    rows.sort(key=lambda r: (r["league_rank"] or 99, r["team"]))
    block = {"as_of_utc": (d or {}).get("standingsDateTimeUtc"),
             "wildcard_format": bool((d or {}).get("wildCardIndicator", True)), "teams": rows}
    return names, block


async def team_names(f):
    d = await f.get("https://api-web.nhle.com/v1/standings/now") or {}
    return standings_from(d)


def team_form_note(gl, season_open, target_date):
    """1.23.1: a plain note when this season's team form is missing or has gaps,
    else None. In the first two weeks of a season, and as the playoffs open, an
    empty game log is normal."""
    young = (dt.date.fromisoformat(target_date) - dt.date.fromisoformat(season_open)).days < 14
    if not gl.team_games:
        if young or gl.game_type == GAME_TYPE_PLAYOFFS and not gl.missing_days:
            return None
        return ("This season's team results could not be read this run, so the picks lean on last season's "
                "team form and are less reliable than usual.")
    if gl.missing_days:
        n = len(gl.missing_days)
        return (f"Results from {n} game day{'' if n == 1 else 's'} could not be read in full this run, so some "
                "teams' recent form is incomplete.")
    return None


async def build(target_date, state_dir, out_dir, teams=None, use_dfo=True):
    os.makedirs(os.path.join(state_dir, "slates"), exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    teams = teams or C.TEAMS_32
    d = dt.date.fromisoformat(target_date)
    season = season_string(d)
    season_open = C.SEASON_OPENS if season == "20262027" else f"{d.year if d.month >= 9 else d.year - 1}-09-15"
    started = dt.datetime.now(dt.timezone.utc)
    problems = []
    prev = previous_games(out_dir, target_date)   # read before this build replaces the file

    timeout = aiohttp.ClientTimeout(total=180, connect=30)
    async with aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(limit=12)) as session:
        f = Fetcher(session)
        try:
            results = await C.settle_results(f, state_dir, target_date)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"results: {exc}")
            results = {"season_to_date": C.season_to_date(C.read_ledger(state_dir))}
        try:
            learning = C.run_learning(state_dir)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"learning: {exc}")
            learning = {"error": str(exc)[:160]}
            C._apply_learning(C._baseline_settings())
        try:
            blend = C.market_blend(state_dir)         # 1.18.0: the market blend test
        except Exception as exc:  # noqa: BLE001
            problems.append(f"market blend: {exc}")
            blend = {"in_use": False}
        try:
            await C.refresh_master_list(f, season, state_dir)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"player list: {exc}")
        names, standings = await team_names(f)
        if not standings["teams"]:
            problems.append("The NHL standings could not be reached this run.")
        try:
            upcoming = await next_slate(f, target_date)
        except Exception:  # noqa: BLE001
            upcoming = None

        slate = await SlateDetector(target_date).detect(f)
        games, top_sk, top_g, gate, intel_status = [], [], [], {}, {}
        espn = dfo_inj = hr_list = None
        if slate.matchups:
            gl, mp, st = await asyncio.gather(
                TeamGameLog(season_open, target_date, slate.game_type, exclude_from=target_date).load(f),
                MoneyPuckLoader(int(season[:4]), slate.game_type, situation="all").load(f),
                StandingsResolver().resolve(f))
            form_note = team_form_note(gl, season_open, target_date)
            if form_note:
                problems.append(form_note)
            series = PlayoffSeriesResolver(season)
            if slate.game_type == GAME_TYPE_PLAYOFFS:
                await series.resolve(f)
            dfo = hr = None
            if use_dfo:
                try:
                    # 1.13.3: when Daily Faceoff refuses, its earlier answer for the same date
                    dfo = await dfo_goalies_with_cache(f, target_date, state_dir)
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"goalies: {exc}")
            # Injuries: ESPN's public feed first (it answers GitHub's servers), the
            # injured lists on Daily Faceoff's team pages for today's teams (also
            # the lineup check), and Hockey-Reference only when ESPN cannot be read,
            # because Hockey-Reference refuses GitHub's servers. A note appears in
            # the app only when the main list is missing.
            try:
                espn = await I.EspnInjuries().resolve(f, as_of=target_date)
            except Exception as exc:  # noqa: BLE001
                log.warning("ESPN injuries: %s", exc)
            if use_dfo:
                slate_teams = sorted({t for m in slate.matchups for t in (m["away_abbrev"], m["home_abbrev"]) if t})
                try:
                    dfo_inj = await I.DailyFaceoffInjuries().resolve(f, slate_teams)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Daily Faceoff injuries: %s", exc)
            if not (espn and espn.loaded):
                try:
                    hr_list = await I.HockeyReferenceInjuries().resolve(f, as_of=target_date)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Hockey-Reference injuries: %s", exc)
            hr = I.CombinedInjuries([espn, hr_list, dfo_inj], lineup=dfo_inj.lineup if dfo_inj else None)
            used = [name for name, obj in (("espn", espn), ("hockey_reference", hr_list), ("daily_faceoff", dfo_inj))
                    if obj is not None and obj.loaded]
            labels = {"espn": "ESPN's injury report", "hockey_reference": "Hockey-Reference's injury report",
                      "daily_faceoff": "the injured lists on Daily Faceoff's team pages"}
            if not used:
                problems.append("No injury report could be reached this run, so missing players come only "
                                "from each team's last lineup.")
            elif "espn" not in used:
                problems.append("ESPN's injury report could not be reached this run, so injuries come from "
                                + " and ".join(labels[u] for u in used) + ".")
            inj_status = {"loaded": hr.loaded, "source": "+".join(used) or "none", "sources": used,
                          "rows": sum(len(v) for v in hr.by_team.values())}
            try:
                market = await fetch_market_odds(f, target_date) or {}
            except Exception:  # noqa: BLE001
                market = {}
            intel_status = {
                "team_form": {"source": gl.source, "team_games": gl.team_games, "missing_days": gl.missing_days},
                "starting_goalies": {"loaded": bool(dfo and dfo.loaded),
                                     "teams": len(dfo.by_team) if dfo else 0,
                                     "confirmed": sum(1 for v in dfo.by_team.values() if v.get("confirmed")) if dfo else 0,
                                     "refused": bool(dfo and dfo.refused),
                                     "cached_utc": dfo.cached_utc if dfo else None},
                "injuries": inj_status,
                "market_games": len(market), "moneypuck_season": mp.loaded_season,
            }
            if C.form_model_for(slate.game_type) != R.FORM_MODEL:
                C._apply_learning(R.LEARN_BASELINES[C.form_model_for(slate.game_type)])
            engines = [C.GameEngine(m, season, gl, mp, st, series, target_date, dfo=dfo, hr_injuries=hr,
                                    season_open=season_open) for m in slate.matchups]
            for i in range(0, len(engines), 3):
                await asyncio.gather(*[e.run(f) for e in engines[i:i + 3]])
            deltas = {f"{e.away}_vs_{e.home}": (abs((e.home_raa + R.HOME_ADVANTAGE) - e.away_raa)
                                                 if e.home_raa is not None and e.away_raa is not None else None)
                      for e in engines}
            gate = R.compute_delta_gate(deltas)
            for e in engines:
                key = f"{e.away}_vs_{e.home}"
                wp = e.payload["home_team"].get("win_probability", {}) or {}
                mk = market.get(key) or {}
                # 1.18.0: once the market blend has passed its test, a game with a line
                # publishes the blend; the model's own number stays in model_home_win_prob
                hwp, own = C.blend_game(wp.get("home_win_prob"), mk, blend)
                conf, tier = (R.tier_for(hwp) if own is not None
                              else (wp.get("confidence_pct"), wp.get("confidence_tier")))
                g = {"game_id": e.m.get("game_id"), "matchup": f"{e.away} @ {e.home}",
                     "away": e.away, "home": e.home, "start_utc": e.m.get("start_utc"),
                     "venue": e.m.get("venue"), "state": e.m.get("game_state"),
                     "home_win_prob": _r(hwp), "away_win_prob": _r(1 - hwp) if hwp is not None else None,
                     "tier": tier, "confidence_pct": conf,
                     "delta": _r(deltas[key], 2),
                     "gate_cleared": bool((gate.get("matchups", {}).get(key) or {}).get("authorized")),
                     "market": ({"home_prob": _r(mk.get("home_prob")), "away_prob": _r(mk.get("away_prob")),
                                 "books": mk.get("books")} if mk else None)}
                if own is not None:
                    g["model_home_win_prob"] = _r(own)
                # 1.24.0: what form version 1 would have published, blended the same way
                g["form_model"] = e.form_model
                if e.previous_home_prob is not None:
                    g["previous_home_win_prob"] = _r(C.blend_game(e.previous_home_prob, mk, blend)[0])
                if hwp is not None:
                    g["projected"] = e.home if hwp >= 0.5 else e.away
                    g["win_prob"] = _r(hwp if hwp >= 0.5 else 1 - hwp)
                for side in ("home", "away"):
                    t = e.payload[f"{side}_team"]
                    g[side + "_side"] = {"raa": _r(t["raa_pillars"].get("adj_raa"), 2),
                                         "pillars": _pillars(t["raa_pillars"]),
                                         "form": t.get("form"), "goalie": _goalie(t.get("goalie") or {}),
                                         "absences": [_absence(a) for a in (t.get("absences") or [])[:5]]}
                games.append(g)
            # games under way keep their earlier pick; finished games get the score and result
            try:
                finals = await fetch_finals(f, target_date)
            except Exception as exc:  # noqa: BLE001
                log.warning("final scores: %s", exc)
                finals = None
            games = settle_started(games, prev, finals)
            # Daily Faceoff named a starter who is not on the NHL roster this run read
            # (a trade not yet in the NHL's roster): say so, since the card then shows
            # the rotation guess
            for g in games:
                for side, ab in (("away_side", g.get("away")), ("home_side", g.get("home"))):
                    gk = (g.get(side) or {}).get("goalie") or {}
                    if gk.get("dfo_named"):
                        problems.append(f"Daily Faceoff lists {gk['dfo_named']} as {ab}'s starting goalie, but he is "
                                        f"not on the NHL roster this update read, so the card shows {gk.get('name')}, "
                                        "the rotation guess.")
            games.sort(key=lambda g: -(g.get("win_prob") or 0))
            for k, g in enumerate(games, start=1):
                g["rank"] = k
            pool = [p for e in engines for side in ("home_team", "away_team") for p in e.payload[side]["players"][:10]]
            opp = {e.home: e.away for e in engines} | {e.away: e.home for e in engines}
            keep = ("player_id", "name", "team", "position", "avg_toi_min", "proj_goals", "proj_assists", "proj_points",
                    "proj_sog", "proj_blocks", "proj_hits", "dk_proj", "win_prob", "save_pct", "gsax")
            top_sk = [dict({k: p.get(k) for k in keep if k in p}, opp=opp.get(p.get("team")))
                      for p in sorted((p for p in pool if p["position"] != "G"), key=lambda p: -p["dk_proj"])[:30]]
            # every projected starter (two per game), highest team win probability first;
            # ties go to the higher DraftKings projection
            starters = [p for e in engines for side in ("home_team", "away_team")
                        for p in e.payload[side]["players"] if p["position"] == "G"]
            top_g = [dict({k: p.get(k) for k in keep if k in p}, opp=opp.get(p.get("team")))
                     for p in sorted(starters, key=lambda p: (-(p.get("win_prob") or 0), -(p.get("dk_proj") or 0),
                                                              p.get("name") or ""))]
            # compact copy for settling tomorrow
            json.dump({"date": target_date, "games": [
                {"matchup": g["matchup"], "home_win_prob": g["home_win_prob"], "tier": g["tier"],
                 "gate_cleared": g["gate_cleared"], "market": g["market"],
                 "model_home_win_prob": g.get("model_home_win_prob"),
                 "form_model": g.get("form_model"), "previous_home_win_prob": g.get("previous_home_win_prob"),
                 "details": C.game_details(g),
                 "home_pillars": g["home_side"]["pillars"], "away_pillars": g["away_side"]["pillars"]}
                for g in games if g.get("home_win_prob") is not None]},
                open(os.path.join(state_dir, "slates", f"{target_date}.json"), "w", encoding="utf-8"), indent=1)

        # The Injuries tab: every team's injured players, on game days and off days
        if espn is None:
            try:
                espn = await I.EspnInjuries().resolve(f, as_of=target_date)
            except Exception as exc:  # noqa: BLE001
                log.warning("ESPN injuries: %s", exc)
        try:
            master = json.load(open(os.path.join(state_dir, C.MASTER_LIST_NAME), encoding="utf-8")).get("players") or []
        except (OSError, ValueError):
            master = []
        inj_rows = I.injury_list([espn, hr_list, dfo_inj], master, lineup=dfo_inj.lineup if dfo_inj else None,
                                 forbidden=FORBIDDEN_TEXT)
        try:
            await I.resolve_injury_ids(f, inj_rows, os.path.join(state_dir, "injury_ids.json"))
        except Exception as exc:  # noqa: BLE001
            log.warning("injury ids: %s", exc)
        injuries = {"sources": [n for n, o in (("espn", espn), ("hockey_reference", hr_list), ("daily_faceoff", dfo_inj))
                                if o is not None and o.loaded],
                    "players": inj_rows}

        try:
            lines, lines_status = await all_team_lines(f, teams, target_date, season, state_dir, use_dfo=use_dfo)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"lines: {exc}")
            lines, lines_status = {}, {"error": str(exc)[:160]}
        # 1.23.0 (John, 2026-11-27: "On my teams add the jersey numbers for all players"):
        # each player in the lines gets num from today's NHL rosters
        jersey_numbers(lines, GS.load_roster(state_dir))
        # 1.13.3: say so when Daily Faceoff refused this update, and what was used instead
        sg = (intel_status or {}).get("starting_goalies") or {}
        note = dfo_note(bool(sg.get("refused")), bool(lines_status.get("refused")),
                        {t: d["cached_utc"] for t, d in lines.items() if d.get("cached_utc")},
                        lines_status.get("shift_chart", 0) if lines_status.get("refused") else 0,
                        goalies_cached=sg.get("cached_utc"))
        if note:
            problems.append(note)

        # My Teams: every team's latest finished game, broken down by player
        try:
            gamescore = await GS.update(f, session, state_dir, target_date, int(season[:4]))
        except Exception as exc:  # noqa: BLE001
            log.warning("game score: %s", exc)
            gamescore = None

        std = results.get("season_to_date") or {}
        last_rows = [{k: r.get(k) for k in ("date", "matchup", "projected", "win_prob", "tier", "actual",
                                            "away_score", "home_score", "last_period", "correct", "market_prob")}
                     for r in results.get("last_settled_rows") or []]
        out = {
            "format": FORMAT, "data_version": APP_DATA_VERSION,
            "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "date": target_date, "season": season, "model_version": C.MODEL_VERSION,
            "teams": names,
            "standings": standings,
            "slate": {"game_count": len(games),
                      "game_type": "PLAYOFFS" if slate.game_type == GAME_TYPE_PLAYOFFS else "REGULAR",
                      "games": games,
                      "gate": {"floor": R.GATE_FLOOR, "dynamic_gate": gate.get("dynamic_gate"),
                               "cleared": sum(1 for g in games if g.get("gate_cleared"))},
                      "next": upcoming},
            "lines": lines,
            "results": {"last_date": results.get("last_settled_date"), "last_games": last_rows,
                        "season": std},
            "model": {"settings_in_use": learning.get("current"), "baseline": learning.get("baseline"),
                      "candidate": learning.get("candidate"),
                      "learning": {k: learning.get(k) for k in ("games", "next_at", "cycles", "accepted_cycles",
                                                                "forward", "min_forward", "forward_t", "last",
                                                                "candidate_from", "scores", "forward_max", "left_out",
                                                                "form_model")},
                      "form_comparison": std.get("form_comparison"),
                      "market_blend": blend,
                      "calibration": std.get("calibration")},
            "dfs": {"skaters": top_sk, "goalies": top_g},
            "injuries": injuries,
            "gamescore": gamescore,
            "sources": dict(intel_status, lines=lines_status, requests=f.stats,
                            seconds=round((dt.datetime.now(dt.timezone.utc) - started).total_seconds())),
            "problems": problems,
        }
    # 1.22.0 (John, 2026-11-25: "We need to add version numbers so we can track when
    # things are updated"): this update's number for the day, why it ran and what it
    # changed against the file it replaces
    try:
        prev_file = json.load(open(os.path.join(out_dir, "latest.json"), encoding="utf-8"))
    except (OSError, ValueError):
        prev_file = None
    out["update"], out["update_log"] = U.stamp(state_dir, prev_file, out,
                                               os.environ.get("NDA_EVENT"), os.environ.get("NDA_WHY"))
    check_public(out)
    text = json.dumps(out, separators=(",", ":"), ensure_ascii=True)
    for name, body in (("latest.json", text), ("latest.js", "window.NDA_DATA=" + text + ";\n")):
        tmp = os.path.join(out_dir, name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.replace(tmp, os.path.join(out_dir, name))
    return out


def check_public(obj, path="$"):
    """Raise if a forbidden key (stakes, wagers, mail, chat commands) is present."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                raise ValueError(f"forbidden key in public data: {path}.{k}")
            check_public(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_public(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        low = obj.lower()
        for t in FORBIDDEN_TEXT:
            if t in low:
                raise ValueError(f"forbidden text in public data at {path}: {t}")
