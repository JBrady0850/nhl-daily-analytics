"""Browser check of the app with the sample data: every tab renders without a
script error at phone, iPad, Android-tablet and desktop sizes, nothing scrolls
sideways, My Teams is remembered, the goalie table runs from the highest save
percentage down, no wager or chat-command wording appears, and every tag, tile,
column heading and abbreviation shows its definition on hover (mouse), on tap
(touch screen) and on keyboard focus, and the Standings tab shows all 32 teams in
each of its four views (Wild Card, Division, Conference, League) and remembers the
chosen view. With a fake clock it also checks the "next update" line: the countdown,
the due and late states, the automatic checks while an update is due, and the saved
copy note, and the install button, banner and steps on Android, iPhone, a computer,
the installed app and a downloaded copy."""
import datetime as dt
import functools
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TABS = ["today", "myteams", "lines", "goalies", "injuries", "matchups", "standings", "results", "model", "dfs", "settings", "help"]
SIZES = [("phone", 390, 844, True), ("ipad", 834, 1194, True), ("android", 800, 1280, True), ("desktop", 1280, 900, False)]
BANNED = ["!bet", "discord", "points staked", "base net", "allocation"]
# Checked independently of the app's own tables: any of these left as plain text is a miss.
ABBREV_HEADS = {"#", "GP", "G", "A", "P", "SOG", "PPP", "TOI/GP", "TOI", "PIM", "PP", "Pos", "Unit", "SV%", "GSAx",
                "HDSV%", "Window", "Rest", "Status", "Win %", "Tier", "Opp", "DK", "L5 record", "L5 shot%",
                "Season shot%", "Season xG%", "Goal diff", "TOI share", "Home edge", "Band",
                "Rk", "W", "L", "OTL", "PTS", "P%", "RW", "ROW", "GF", "GA", "DIFF", "L10", "STRK"}
TOKENS = ["GP", "SOG", "PPP", "PIM", "TOI", "RAA", "GSAx", "HDSV%", "SV%", "DFS", "DK", "GTD", "DTD", "OT", "SO",
          "PP1", "PP2", "F1", "F2", "F3", "F4", "D1", "D2", "D3", "P1", "P2", "P3", "P4", "P5", "L3", "L5", "NHL", "UTC"]
COVERAGE_JS = """(args) => {
  const [heads, tokens] = args, miss = [];
  const main = document.querySelector('main');
  main.querySelectorAll('.pill, .tile').forEach(p => { if (!p.dataset.tip) miss.push('no tip on ' + p.className + ' ' + p.textContent.trim()); });
  main.querySelectorAll('th').forEach(h => { const t = h.textContent.trim(); if ((heads.includes(t) || /^[A-Z]{3}$/.test(t)) && !h.dataset.tip) miss.push('no tip on heading ' + t); });
  const re = new RegExp('(^|[^A-Za-z0-9%/])(' + tokens.join('|') + ')(?![A-Za-z0-9%/])');
  const w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) {
    const n = w.currentNode, el = n.parentElement;
    if (!el || el.closest('[data-tip],abbr,a,button,.gloss,code')) continue;
    const m = n.nodeValue.match(re);
    if (m) miss.push('plain abbreviation ' + m[2] + ' in "' + n.nodeValue.trim().slice(0, 40) + '"');
  }
  return miss.slice(0, 5);
}"""


def reload(pg):
    """Reload after a short pause. A setting saved by a click reaches the browser's
    storage a moment after the click returns; reloading at once sometimes started the
    new page before it got there, so the page forgot the setting (2026-11-02, in local
    runs: My Teams, the injuries filter and Badges only each lost their saved choice
    now and then). People do not reload within milliseconds of a tap.
    Open item (2026-11-02, 1.18.2 probe of 25 follow-and-reload rounds per run, three
    runs at once): http pages lost nothing (0 of 75 at 300 ms); file:// pages lost every
    save made since the page opened in 3 of 75 rounds at 300 ms and 2 of 75 at 1000 ms,
    so a longer pause does not cure it. GitHub's runner has passed every time."""
    pg.wait_for_timeout(300)
    pg.reload()


STAND_CARDS = {"wildcard": 2, "division": 4, "conference": 2, "league": 1}
STAND_JS = """() => {
  const main = document.querySelector('main');
  const rows = [...main.querySelectorAll('table.standings tbody tr:not(.grp)')];
  return {
    pressed: [...main.querySelectorAll('.seg.stand button[aria-pressed="true"]')].map(b => b.dataset.arg),
    cards: main.querySelectorAll('table.standings').length,
    teams: rows.map(r => r.querySelector('.tm').textContent.trim()),
    pts: rows.map(r => +r.children[6].textContent),
    mine: rows.filter(r => r.classList.contains('lead')).map(r => r.querySelector('.tm').textContent.trim()),
    cuts: main.querySelectorAll('table.standings tr.cut').length,
    groups: [...main.querySelectorAll('table.standings tr.grp')].map(r => r.textContent.trim()),
    streakTips: main.querySelectorAll('table.standings td abbr.tip[data-tip]').length,
    sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
  };
}"""


def check_standings(pg, sample):
    """Each of the four views lists all 32 teams once, in the expected cards, and the
    choice survives a reload."""
    fails, all_teams = [], sorted(sample["teams"])
    pg.click('#tabs button[data-tab="standings"]')
    for view, n_cards in STAND_CARDS.items():
        pg.click(f'main .seg.stand button[data-arg="{view}"]')
        pg.wait_for_timeout(40)
        r = pg.evaluate(STAND_JS)
        if r["pressed"] != [view]:
            fails.append(f"standings {view}: selector shows {r['pressed']}")
        if r["cards"] != n_cards:
            fails.append(f"standings {view}: {r['cards']} tables, expected {n_cards}")
        if sorted(r["teams"]) != all_teams:
            fails.append(f"standings {view}: {len(r['teams'])} team rows, {len(set(r['teams']))} different teams")
        if r["mine"] != ["FLA"]:
            fails.append(f"standings {view}: shaded rows {r['mine']}, expected FLA")
        if r["streakTips"] < 32:
            fails.append(f"standings {view}: {r['streakTips']} streaks carry a definition")
        if r["sideways"]:
            fails.append(f"standings {view}: page scrolls sideways")
        if view == "wildcard":
            if r["cuts"] != 2 or r["groups"].count("Wild Card") != 2 or len(r["groups"]) != 6:
                fails.append(f"standings wildcard: groups {r['groups']}, playoff lines {r['cuts']}")
        if view == "league" and r["pts"] != sorted(r["pts"], reverse=True):
            fails.append(f"standings league: points not in order {r['pts'][:8]}")
    pg.click('main .seg.stand button[data-arg="division"]')
    reload(pg)
    pg.wait_for_timeout(100)
    pg.click('#tabs button[data-tab="standings"]')
    if pg.evaluate(STAND_JS)["pressed"] != ["division"]:
        fails.append("standings: chosen view not remembered after a reload")
    pg.click('main .seg.stand button[data-arg="wildcard"]')
    return fails


LINES_JS = """() => [...document.querySelectorAll('main section.card')].map(c => ({
  team: (c.querySelector('h2 .tm') || {}).textContent,
  units: [...c.querySelectorAll('tbody .unit')].map(u => u.textContent.trim()),
  pairRows: [...c.querySelectorAll('tbody tr')].filter(r => !r.classList.contains('tot')).map(r => [...r.children].map(td => td.textContent.trim())),
  totals: [...c.querySelectorAll('tbody tr.tot')].map(r => r.children[2].textContent.trim())
}))"""


def check_lines_tab(pg, sample):
    """Each projected winner shows its four forward lines and three defense pairs, and
    every defenseman's row carries his stats (John, 2026-10-23)."""
    fails = []
    pg.click('#tabs button[data-tab="lines"]')
    pg.wait_for_timeout(40)
    cards = pg.evaluate(LINES_JS)
    want = [g["projected"] for g in sample["slate"]["games"] if g.get("projected")]
    if [c["team"] for c in cards] != want:
        fails.append(f"lines tab: cards for {[c['team'] for c in cards]}, expected {want}")
    for c in cards:
        L = sample["lines"][c["team"]]
        if c["units"] != [f"F{x['line']}" for x in L["lines"]] + [f"D{x['pair']}" for x in L["pairs"]]:
            fails.append(f"lines tab {c['team']}: units {c['units']}")
        n_d = sum(len(x["players"]) for x in L["pairs"])
        d_rows = c["pairRows"][-n_d:] if n_d else []
        names = [p["name"] for x in L["pairs"] for p in x["players"]]
        if len(d_rows) != n_d or any(not any(nm in cell for cell in r) for r, nm in zip(d_rows, names)):
            fails.append(f"lines tab {c['team']}: defense pair rows missing")
        elif any(not re.match(r"^\d+$", r[4]) for r in d_rows):
            fails.append(f"lines tab {c['team']}: a defenseman has no GP")
        if sum(1 for t in c["totals"] if t.startswith("D")) != len(L["pairs"]):
            fails.append(f"lines tab {c['team']}: pair totals missing")
    return fails


def ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def check_team_places(pg, sample, ab, mob):
    """My Teams: a followed team's card shows its Wild Card, Division, Conference and
    League places, each with a definition (John, 2026-10-23)."""
    r = next(x for x in sample["standings"]["teams"] if x["team"] == ab)
    want = ["Top 3" if not r["wc_rank"] else ordinal(r["wc_rank"]), ordinal(r["div_rank"]), ordinal(r["conf_rank"]), ordinal(r["league_rank"])]
    pg.click('#tabs button[data-tab="myteams"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate("""(ab) => { const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
      if (!c) return null; return [...c.querySelectorAll('.splaces .spos')].map(e => [e.querySelector('.k').textContent.trim(), e.querySelector('b').textContent.trim(), !!e.dataset.tip]); }""", ab)
    if not got:
        return [f"my teams {ab}: no standings places"]
    out = []
    if [g[0] for g in got] != ["Wild Card", "Division", "Conference", "League"] or [g[1] for g in got] != want or not all(g[2] for g in got):
        out.append(f"my teams {ab}: places {got}, expected {want}")
    first = pg.locator("main .splaces .spos").first
    first.scroll_into_view_if_needed()
    pg.wait_for_timeout(100)               # let the tab switch's own scrolling settle first
    (first.tap() if mob else first.hover())
    try:   # wait for it rather than a fixed 60 ms (GitHub's runner missed it once, 2026-11-02)
        pg.wait_for_function("!document.getElementById('tipbox').hidden", timeout=1500)
    except Exception:  # noqa: BLE001 - reported below
        pass
    box = pg.evaluate("""(() => { const b = document.getElementById('tipbox'), t = document.querySelector('main .splaces .spos');
      const r = t ? t.getBoundingClientRect() : null;
      return {shown: !b.hidden, title: (b.querySelector('b') || {}).textContent, scrollY: Math.round(scrollY),
              tile: r ? [Math.round(r.top), Math.round(r.bottom)] : null, focus: (document.activeElement || {}).className}; })()""")
    if not box["shown"] or box["title"] != "Wild Card":
        out.append(f"my teams {ab}: the Wild Card place shows no definition ({box})")
    return out


MODEL_JS = """() => { const t = [...document.querySelectorAll('main table')].find(x => [...x.querySelectorAll('th')].some(h => h.textContent.trim() === 'Setting'));
  if (!t) return null;
  return {heads: [...t.querySelectorAll('thead th')].map(h => [h.textContent.trim(), !!(h.dataset.tip || h.classList.contains('has-tip'))]),
    rows: [...t.querySelectorAll('tbody tr')].map(r => [...r.children].map(c => c.textContent.trim())),
    chg: [...t.querySelectorAll('tbody td.chg')].length,
    note: (document.querySelector('main .cand-note') || {textContent: ''}).textContent}; }"""


WHY_JS = """() => { const w = document.querySelector('main .why'); if (!w) return null;
  const m = w.querySelector('.why-meter > i');
  return {state: w.dataset.state, title: (w.querySelector('h3') || {textContent: ''}).textContent.trim(),
    verdict: (w.querySelector('.why-verdict b') || {textContent: ''}).textContent.trim(),
    tests: [...w.querySelectorAll('.why-tests li')].map(li => [li.className, li.textContent.replace(/\\s+/g, ' ').trim()]),
    meter: m ? parseFloat(m.style.width) : null, text: w.textContent.replace(/\\s+/g, ' ').trim()}; }"""


def _why_numbers(L):
    """What the panel must say, worked out here the long way."""
    import math
    fw = L["forward"]
    n, gain, lead, req = fw["games"], fw["mean_gain"], -fw["t"], -L["forward_t"]
    luck = lambda z: 1 - 0.5 * (1 + math.erf(z / math.sqrt(2)))
    out = {"n": n, "lead": lead, "req": req, "in_n": round(1 / luck(lead)) if lead > 0 else None,
           "req_n": round(1 / luck(req)), "total": gain * n}
    if lead > 0:
        need = n * (req / lead) ** 2
        out["need"] = round(need, -1) if need < 1000 else round(need, -2)
        cap = L["forward_max"]
        out["factor"] = req / (lead * math.sqrt(cap / n)) if n < cap else req / lead
    return out


def check_model_why(pg, L, want_state):
    """Model tab (John, 2026-10-30: "It needs to include a better summary of why the
    Candidate is not being used"): a panel that says, in plain words, which of the two
    tests the candidate fails (enough unseen games; a clear lead), how far it is from
    each, how often luck alone gives a lead its size, and what it would take."""
    pg.click('#tabs button[data-tab="model"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(WHY_JS)
    if not got:
        return ["model: no panel explaining why the candidate is not in use"]
    out = []
    w = _why_numbers(L)
    heads = {"small": ("Why the candidate is not in use", "Its lead is too small to trust yet."),
             "behind": ("Why the candidate is not in use", "It predicts worse than the settings in use."),
             "testing": ("Why the candidate is not in use", "It is still being tested."),
             "passed": ("The candidate has passed", "It goes into use at the next learning cycle.")}
    if got["state"] != want_state or (got["title"], got["verdict"]) != heads[want_state]:
        out.append(f"model why: state {got['state']!r}, title {got['title']!r}, verdict {got['verdict']!r} (want {want_state}: {heads[want_state]})")
    games_ok = w["n"] >= L["min_forward"]
    lead_ok = w["lead"] >= w["req"]
    t1 = ["ok" if games_ok else "no", f"{'Met' if games_ok else 'Not yet'} Enough unseen games: {w['n']} of {L['min_forward']} required."]
    t2 = ["ok" if lead_ok else "no", f"{'Met' if lead_ok else 'Not yet'} A clear lead: " +
          (f"{w['lead']:.1f} of {w['req']:.1f} standard errors required." if w["lead"] > 0
           else f"behind by {-w['lead']:.1f} standard errors; {w['req']:.1f} ahead required.")]
    if got["tests"] != [t1, t2]:
        out.append(f"model why tests {got['tests']} (want {[t1, t2]})")
    meter = max(0, min(100, w["lead"] / w["req"] * 100))
    if got["meter"] is None or abs(got["meter"] - meter) > 0.6:
        out.append(f"model why meter {got['meter']} (want {meter:.1f})")
    must = [f"about 1 time in {w['req_n']}"]
    if want_state in ("small", "testing") and w["lead"] > 0:
        must += [f"about 1 time in {w['in_n']}", f"about {w['need']:,.0f} unseen games", f"{w['total']:.3f}"]
        if w["n"] < L["forward_max"] and w["need"] > L["forward_max"]:
            must.append(f"about {w['factor']:.1f} times")
    if want_state == "behind":
        must.append("worse")
    for m in must:
        if m not in got["text"]:
            out.append(f"model why: missing {m!r} in {got['text'][:400]!r}")
    return out


def check_model_tab(pg, sample):
    """Model tab (John, 2026-10-30: "A column needs to be added for the Candidate"): the
    settings table shows the candidate beside the settings in use and the baseline,
    every value at a precision that shows the difference, the changed values marked,
    the last cycle's scores for all three, and when the candidate was proposed."""
    m = sample["model"]
    pg.click('#tabs button[data-tab="model"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(MODEL_JS)
    if not got:
        return ["model: no settings table"]
    out = []
    if got["heads"] != [["Setting", True], ["In use", True], ["Candidate", True], ["Baseline", True]]:
        out.append(f"model: settings table headings {got['heads']}")
    u, c, b = m["settings_in_use"], m["candidate"], m["baseline"]
    want = [["Home ice (rating points)", f"{u['h']:.3f}", f"{c['h']:.3f}", f"{b['h']:.3f}"],
            ["Slope K", f"{u['k']:.5f}", f"{c['k']:.5f}", f"{b['k']:.5f}"]]
    names = ["P1 Form", "P2 Absence", "P3 Motivation", "P4 Goalie", "P5 Friction"]
    want += [[f"{n} weight", f"{u['w'][i]:.3f}", f"{c['w'][i]:.3f}", f"{b['w'][i]:.3f}"] for i, n in enumerate(names)]
    sc = m["learning"]["scores"]
    want += [["Log loss, this season (lower is better)"] + [f"{sc[k]['log_loss']:.4f}" for k in ("in_use", "candidate", "baseline")],
             ["Picks right, this season"] + [f"{sc[k]['accuracy'] * 100:.1f}%" for k in ("in_use", "candidate", "baseline")]]
    if got["rows"] != want:
        out.append(f"model: settings rows {got['rows']} (want {want})")
    # marked only where the value shown differs (P3 at 1.0003 shows as 1.000, unmarked)
    nchg = sum(1 for a, z, d in [(u["h"], c["h"], 3), (u["k"], c["k"], 5)] + [(x, y, 3) for x, y in zip(u["w"], c["w"])]
               if f"{a:.{d}f}" != f"{z:.{d}f}")
    if got["chg"] != nchg:
        out.append(f"model: {got['chg']} candidate values marked as changed, want {nchg}")
    L = m["learning"]
    if f"cycle {L['last']['cycle']}" not in got["note"] or f"{L['candidate_from']} settled games" not in got["note"]:
        out.append(f"model: the candidate note does not say when it was proposed ({got['note'][:120]!r})")
    return out


LINES_SRC_JS = """(ab) => { const c = [...document.querySelectorAll('main section.card')].find(s => (s.querySelector('h2 .tm') || {textContent: ''}).textContent.trim() === ab);
  if (!c) return null; const w = c.querySelector('.lines-src');
  return {warn: !!(w && w.classList.contains('warn')), text: w ? w.textContent.replace(/\\s+/g, ' ').trim() : '',
    note: !!document.querySelector('main .note.warn')}; }"""


def check_lines_source(pg, ab, kind):
    """Where a team's lines came from, said where the lines are (John, 2026-10-30: the
    Panthers lines were wrong after Daily Faceoff refused the 4:45 PM update and the app
    quietly showed a shift-chart rebuild). kind: daily_faceoff, cached or shift_chart."""
    pg.click('#tabs button[data-tab="lines"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(LINES_SRC_JS, ab)
    if not got:
        return [f"lines source: no card for {ab}"]
    want = {"daily_faceoff": (False, "Combinations from Daily Faceoff"),
            "cached": (True, "Daily Faceoff did not answer the latest update"),
            "shift_chart": (True, "Daily Faceoff could not be reached")}[kind]
    out = []
    if got["warn"] != want[0] or want[1] not in got["text"]:
        out.append(f"lines source {kind}: warn {got['warn']}, text {got['text'][:160]!r}")
    if kind == "shift_chart" and "numbered by their points" not in got["text"]:
        out.append(f"lines source {kind}: does not say how rebuilt lines are numbered ({got['text'][:160]!r})")
    return out


LEADER_JS = """(ab) => { const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  if (!c) return null;
  const rows = [...c.querySelectorAll('table tbody tr')].filter(r => !r.classList.contains('tot') && r.querySelector('a.plink'));
  return rows.map(r => { const a = r.querySelector('a.plink');
    return [a.childNodes[0].textContent.trim(), [...r.querySelectorAll('.pill')].filter(p => /points leader/i.test(p.textContent)).map(p => [p.textContent.trim(), p.dataset.tip || '', p.tabIndex])]; }); }"""


def check_points_leaders(pg, sample, ab):
    """My Teams (John, 2026-10-31: "add a badge for the top points leader for both
    Offense and Defense"): the forward with the most points and the defenseman with the
    most points each carry a Points leader badge, in the window shown (Last 10 or Season);
    tied players share it. 1.14.1 (John: "remove the F and D from Point Leader. The hover
    explanation is sufficient"): the badge reads Points leader with no F or D, and its
    definition (hover, tap or keyboard) says forward or defenseman."""
    L = sample["lines"][ab]
    out = []
    pg.click('#tabs button[data-tab="myteams"]')
    for win in ("last10", "season"):
        pg.click(f'main button[data-act="win"][data-arg="{win}"]')
        pg.wait_for_timeout(40)
        got = dict((n, tags) for n, tags in pg.evaluate(LEADER_JS, ab) or [])
        want = {}
        for grp, label in (("lines", "forward"), ("pairs", "defenseman")):
            ps = [p for x in L[grp] for p in x["players"]]
            top = max((p[win]["p"] for p in ps), default=0)
            lead = [p["name"] for p in ps if top > 0 and p[win]["p"] == top]
            for n in lead:
                want[n] = ("Points leader" + (" (tied)" if len(lead) > 1 else ""), label, len(lead) > 1)
        seen = {n: tags[0][0] for n, tags in got.items() if tags}
        if seen != {n: w[0] for n, w in want.items()}:
            out.append(f"my teams {ab} {win}: points leaders {seen} (want {[(n, w[0]) for n, w in want.items()]})")
        for n, tags in got.items():
            for text, tip, tab in tags:
                grp, tied = want.get(n, ("", "?", False))[1:]
                low = tip.lower()
                if "most points" not in low or f"the {grp} with" not in low or (tied and "tied" not in low):
                    out.append(f"my teams {ab} {win}: {n}'s badge definition does not name the {grp}: {tip!r}")
                if tab < 0:
                    out.append(f"my teams {ab} {win}: {n}'s badge cannot be reached by keyboard")
    pg.click('main button[data-act="win"][data-arg="last10"]')
    return out


TODAY_CARD_JS = """(ab) => { const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  if (!c) return null;
  const line = c.querySelector('.today-line'), due = c.querySelector('.due-final'), lg = c.querySelector('details.lastgame > summary');
  return {line: line ? line.textContent.replace(/\\s+/g, ' ').trim() : '', due: due ? due.textContent.trim() : '',
          pills: line ? [...line.querySelectorAll('.pill')].map(p => [p.textContent.trim(), p.dataset.tip || '']) : [],
          last: lg ? lg.textContent.replace(/\\s+/g, ' ').trim() : '', pending: (c.querySelector('.gs-pending') || {}).textContent || '',
          goalie: [...c.querySelectorAll('.gs-goalies .gs-gk-txt')].map(x => x.textContent.trim()),
          tonight: /Tonight:/.test(c.textContent)}; }"""
GAME_CARDS_JS = """() => [...document.querySelectorAll('main article.game')].map(a => [a.querySelector('.match').textContent.replace(/\\s+/g, ' ').trim(),
  (a.querySelector('.due-final') || {}).textContent || '', !!a.querySelector('.finalbar')])"""


def check_game_final(pg, data, g, ab, last_label):
    """1.15.0 (John, 2026-10-31: "Today and my teams was not updated to reflect that the
    Tampa Bay Lightning had been completed and with the results"): a final game shows
    its score and the pick's result on My Teams, and is the team's Last game at once,
    scored on production with a note while MoneyPuck's shot values are on their way."""
    out, r = [], g["result"]
    pg.click('#tabs button[data-tab="myteams"]')
    c = pg.evaluate(TODAY_CARD_JS, ab)
    if not c:
        return [f"my teams {ab}: card missing"]
    want = f"final: {g['away']} {r['away_score']}, {g['home']} {r['home_score']}"
    if want not in c["line"] or f"Projected winner {g['projected']}" not in c["line"] or c["tonight"] or c["due"]:
        out.append(f"my teams {ab}: today's line is not the final ({c['line']!r}, due {c['due']!r})")
    res = "Win" if r["pick"] == "win" else "Loss"
    if not any(t.lower() == res.lower() and "my pick" in tip.lower() for t, tip in c["pills"]):
        out.append(f"my teams {ab}: no {res} tag with its definition on today's line ({c['pills']})")
    if last_label not in c["last"] or "MoneyPuck has not posted" not in c["pending"]:
        out.append(f"my teams {ab}: last game is not today's game with the pending note ({c['last']!r}, {c['pending']!r})")
    if not c["goalie"] or not all("comes with MoneyPuck's shot values" in x for x in c["goalie"]):
        out.append(f"my teams {ab}: the goalie row does not say goals saved above expected is on its way ({c['goalie']})")
    pg.click('#tabs button[data-tab="today"]')
    cards = pg.evaluate(GAME_CARDS_JS)
    card = next((x for x in cards if g["away"] in x[0] and g["home"] in x[0]), None)
    if not card or not card[2] or card[1]:
        out.append(f"today: {g['away']} @ {g['home']} final strip missing or a pending note shown ({card})")
    return out


def check_final_due(pg, since, live, ab):
    """A game that started after the data was built, or was under way when it was built,
    says on Today and My Teams that its final score comes with a later update."""
    out = []
    pg.click('#tabs button[data-tab="today"]')
    cards = pg.evaluate(GAME_CARDS_JS)
    for g, phrase in ((since, "after this data was built"), (live, "Under way when this data was built")):
        card = next((x for x in cards if g["away"] in x[0] and g["home"] in x[0]), None)
        if not card or phrase not in card[1] or "final score" not in card[1]:
            out.append(f"today: {g['away']} @ {g['home']} does not say when its final score comes ({card})")
    quiet = [x[0] for x in cards if x[1] and not any(g["away"] in x[0] and g["home"] in x[0] for g in (since, live))]
    if quiet:
        out.append(f"today: games that started before the build carry the note: {quiet}")
    pg.click('#tabs button[data-tab="myteams"]')
    c = pg.evaluate(TODAY_CARD_JS, ab) or {}
    if "Started at" not in c.get("due", "") or "Today:" not in c.get("line", ""):
        out.append(f"my teams {ab}: today's line does not say when the final score comes ({c})")
    return out


LAST_GAME_JS = """(ab) => {
  const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  if (!c) return {card: false};
  const lg = c.querySelector('details.lastgame');
  if (!lg) return {card: true, last: false};
  const rows = [...lg.querySelectorAll('.gs-chart .gs-row, .gs-goalies .gs-row')];
  const segs = [...lg.querySelectorAll('.gs-seg')];
  const pill = lg.querySelector('.finalbar .pill') || {dataset: {}};
  return {card: true, last: true, open: lg.open, narrow: innerWidth <= 640,
    names: rows.map(r => { const a = r.querySelector('.gs-name a'); return (a ? a.childNodes[0] : r.querySelector('.gs-name')).textContent.trim(); }),
    vals: rows.map(r => r.querySelector('.gs-val').textContent.trim()),
    segs: segs.length, segTips: segs.every(x => !!x.dataset.tip),
    keys: [...lg.querySelectorAll('.gs-legend .gs-key')].map(k => [k.textContent.trim(), !!k.dataset.tip]),
    result: [pill.textContent, !!pill.dataset.tip],
    scores: [...lg.querySelectorAll('.finalbar .fs-team')].map(t => t.textContent.replace(/\\s+/g, ' ').trim()),
    tableRows: lg.querySelectorAll('table.gs-table tbody tr').length,
    heads: [...lg.querySelectorAll('table.gs-table th')].every(h => !!h.dataset.tip),
    credit: !!lg.querySelector('a[href="https://moneypuck.com"]'),
    head: (() => { const h = lg.querySelector('.gs-chart > .gs-head'); if (!h) return null;
      const v = h.querySelector('.gs-val'); return [h.querySelector('.gs-name').textContent.trim(), v.textContent.trim(), !!v.dataset.tip,
        h.querySelector('.hurt').textContent.trim(), h.querySelector('.helped').textContent.trim()]; })(),
    valTips: rows.every(r => !!r.querySelector('.gs-val').dataset.tip),
    // Hurt sits just left of the zero line and Helped just right of it, both inside the chart
    sides: (() => { const s = lg.querySelector('.gs-head .gs-sides'); if (!s) return false;
      const r = s.getBoundingClientRect(), z = parseFloat(s.style.getPropertyValue('--z')), x = r.left + r.width * z / 100;
      const h = s.querySelector('.hurt').getBoundingClientRect(), p = s.querySelector('.helped').getBoundingClientRect();
      return h.right <= x && x - h.right <= 10 && p.left >= x && p.left - x <= 10 && h.left >= r.left - 1 && p.right <= r.right + 1
        && !!s.querySelector('.hurt').dataset.tip && !!s.querySelector('.helped').dataset.tip; })(),
    tableScore: [...lg.querySelectorAll('table.gs-table th')].some(h => h.textContent.trim() === 'Game Score'),
    ticks: lg.querySelectorAll('.gs-ticks, .gs-axis').length,
    goalieBars: lg.querySelectorAll('.gs-goalies .gs-bars, .gs-chart .gs-row.gk').length,
    goalieText: [...lg.querySelectorAll('.gs-goalies .gs-gk-txt')].map(x => x.textContent.trim()),
    labels: [...lg.querySelectorAll('.gs-bars')].every(b => (b.getAttribute('aria-label') || '').length > 10),
    // no Offense or Defense label on the rows (John, 2026-10-30: the hover description is
    // enough); every part of each bar says on hover which bar it is part of
    odLabels: lg.querySelectorAll('.gs-od').length === 0
      && [...lg.querySelectorAll('.gs-chart .gs-row')].every(r =>
        [...r.querySelectorAll('.gs-trk.o .gs-seg')].every(x => /^Offense \\(top bar\\), /.test(x.dataset.tip || ''))
        && [...r.querySelectorAll('.gs-trk.d .gs-seg')].every(x => /^Defense \\(bottom bar\\), /.test(x.dataset.tip || ''))),
    // the zero line of every row sits under the header's zero line
    zeroAligned: (() => { const s = lg.querySelector('.gs-head .gs-sides'); if (!s) return false;
      const r = s.getBoundingClientRect(), zx = r.left + r.width * parseFloat(s.style.getPropertyValue('--z')) / 100;
      const plots = [...lg.querySelectorAll('.gs-chart .gs-row .gs-plot')];
      return plots.length > 0 && plots.every(p => { const q = p.getBoundingClientRect(); return Math.abs(q.left + q.width * parseFloat(p.style.getPropertyValue('--z')) / 100 - zx) <= 1.5; }); })(),
    how: (lg.querySelector('.gs-how') || {textContent: ''}).textContent,
    // 1.19.0: each skater's trend over his team's last games, its heading, the dragging summary
    trends: [...lg.querySelectorAll('.gs-chart .gs-row')].map(r => { const t = r.querySelector('.gs-trend'); if (!t) return null;
      const q = t.getBoundingClientRect(), row = r.getBoundingClientRect(), dot = t.querySelector('.tr-dot');
      return [(t.querySelector('.tr-num') || t.querySelector('.tr-avg') || {textContent: ''}).textContent.trim(), [...r.querySelectorAll('.pill.bad')].some(x => x.textContent.trim() === 'Dragging'), !!t.dataset.tip,
        !!t.querySelector('polyline.tr-line') || !!t.querySelector('svg.cols'), !!t.querySelector('line.tr-zero'), !!dot || !!t.querySelector('svg.cols rect.last'), q.right <= row.right + 0.5 && q.left >= row.left - 0.5,
        (t.getAttribute('aria-label') || '').length > 10]; }),
    trendHead: (() => { const h = lg.querySelector('.gs-chart > .gs-head .gs-trend-h'); return h ? [h.textContent.trim(), !!h.dataset.tip] : null; })(),
    dragLine: (() => { const d = lg.querySelector('.gs-dragline'); if (!d) return '';
      const c = d.cloneNode(true); c.querySelectorAll('a.plink').forEach(a => a.replaceWith(a.childNodes[0].textContent));
      return c.textContent.replace(/\\s+/g, ' ').trim(); })(),
    dragRows: [...lg.querySelectorAll('.gs-chart .gs-row.drag')].length,
    // 1.20.0: skaters of the last ten games who missed the last one, under the chart
    others: [...lg.querySelectorAll('.gs-others .gs-row')].map(r => { const a = r.querySelector('.gs-name a.plink'), t = r.querySelector('.gs-trend'), v = r.querySelector('.gs-val');
      return [a ? a.childNodes[0].textContent.trim() : null, v.textContent.trim(), !!v.dataset.tip, (r.querySelector('.gs-out-txt') || {textContent: ''}).textContent.replace(/\\s+/g, ' ').trim(),
        t ? (t.querySelector('.tr-num') || t.querySelector('.tr-avg') || {textContent: ''}).textContent.trim() : null, t ? !!t.querySelector('polyline.tr-line') || !!t.querySelector('svg.cols') : false,
        [...r.querySelectorAll('.pill.bad')].some(x => x.textContent.trim() === 'Dragging'), r.classList.contains('drag'), !r.querySelector('.gs-bars'),
        (() => { const q = r.getBoundingClientRect(), w = t ? t.getBoundingClientRect() : q; return w.right <= q.right + 0.5 && w.left >= q.left - 0.5; })()]; }),
    othersHead: (() => { const g = lg.querySelector('.gs-others > .gs-grp'); return g ? g.textContent.trim() : null; })(),
    othersHow: (lg.querySelector('.gs-others-how') || {textContent: ''}).textContent.trim(),
    tableOut: [lg.querySelectorAll('table.gs-table tbody tr.grp').length, lg.querySelectorAll('table.gs-table tbody tr.out').length,
      [...lg.querySelectorAll('table.gs-table tbody tr.out')].every(r => r.children.length === lg.querySelectorAll('table.gs-table thead th').length)]};
}"""


BOX_JS = """(ab) => {
  const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  const t = c && c.querySelector('details.lastgame table.gs-box');
  if (!t) return null;
  const rgb = s => { const m = s.match(/[\\d.]+/g).map(Number); return s.startsWith('color(') ? m.slice(0, 3).map(v => v * 255) : m.slice(0, 3); };
  const lum = s => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; const [r, g, b] = rgb(s); return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const ratio = el => { const cs = getComputedStyle(el), a = lum(cs.color), b = lum(cs.backgroundColor); return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); };
  const cells = [...t.querySelectorAll('td.bx.pos, td.bx.neg')];
  return {
    heads: [...t.querySelectorAll('thead th')].map(h => [h.textContent.trim(), !!h.dataset.tip]),
    groups: [...t.querySelectorAll('tbody tr.grp')].map(r => r.textContent.trim()),
    rows: [...t.querySelectorAll('tbody tr:not(.grp)')].map(r => [...r.children].map(td => td.textContent.trim())),
    classes: [...t.querySelectorAll('tbody tr:not(.grp)')].map(r => [...r.querySelectorAll('td.bx')].map(td => td.classList.contains('pos') ? 'pos' : td.classList.contains('neg') ? 'neg' : '')),
    worst: cells.length ? Math.min(...cells.map(ratio)) : null,
    title: (c.querySelector('.gs-boxwrap > .gs-grp') || {textContent: ''}).textContent.trim(),
    // 1.21.1: the explanation above the table
    how: [...c.querySelectorAll('.gs-boxwrap .gs-box-how > p')].map(p => p.textContent.replace(/\\s+/g, ' ').trim()),
    key: [...c.querySelectorAll('.gs-boxwrap .gs-box-key dt')].map(d => [d.textContent.trim(), (d.nextElementSibling && d.nextElementSibling.tagName === 'DD') ? d.nextElementSibling.textContent.trim().length > 20 : false]),
    ex: (c.querySelector('.gs-boxwrap .gs-box-ex') || {textContent: ''}).textContent.trim(),
    // 1.21.2: on a phone the Game Score column is on screen without scrolling, and the
    // player's name stays on screen when the parts are scrolled to the end
    view: (() => { const w = t.closest('.tablewrap'), inside = (el, r) => { const q = el.getBoundingClientRect(); return q.left >= r.left - 0.5 && q.right <= r.right + 0.5; };
      const before = w.scrollLeft; w.scrollLeft = 0; const r = w.getBoundingClientRect();
      const gs = [t.querySelector('thead th:last-child'), ...t.querySelectorAll('td.bx-gs')];
      const first = gs.every(el => inside(el, r)) && r.right <= innerWidth + 0.5;
      w.scrollLeft = w.scrollWidth; const r2 = w.getBoundingClientRect();
      const names = [...t.querySelectorAll('tbody tr:not(.grp) td:first-child')].every(el => inside(el, r2));
      const gsEnd = gs.every(el => inside(el, r2)); w.scrollLeft = before;
      return {scrolls: w.scrollWidth > w.clientWidth + 1, gsAtStart: first, namesAtEnd: names, gsAtEnd: gsEnd}; })()};
}"""


TREND_COLS_JS = """(ab) => {
  const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  const lg = c && c.querySelector('details.lastgame');
  if (!lg) return null;
  return [...lg.querySelectorAll('.gs-chart .gs-row .gs-trend, .gs-others .gs-row .gs-trend')].filter(t => !t.classList.contains('none')).map(t => {
    const svg = t.querySelector('svg'), r = svg.getBoundingClientRect();
    return {cols: svg.classList.contains('cols'), line: !!svg.querySelector('polyline.tr-line'), w: Math.round(r.width), h: Math.round(r.height),
      rects: [...svg.querySelectorAll('rect')].map(x => x.classList.contains('tr-up') ? 'up' : x.classList.contains('tr-dn') ? 'dn' : x.classList.contains('tr-out') ? 'out' : '?'),
      last: [...svg.querySelectorAll('rect')].map(x => x.classList.contains('last')).lastIndexOf(true), nLast: svg.querySelectorAll('rect.last').length,
      label: (t.querySelector('.tr-avl') || {textContent: ''}).textContent.trim(), num: (t.querySelector('.tr-num') || {textContent: ''}).textContent.trim(),
      arrow: (t.querySelector('.tr-ar') || {className: ''}).className.replace('tr-ar', '').trim()};
  });
}"""


def check_trend_columns(pg, sample, ab):
    """1.22.1 (John, 2026-11-25: on the 1.21.2 chart "the last 10 games graph did not show
    well on the phone"; he chose up and down columns): on a phone each of the last ten
    games is a column across the row (up for a Game Score of 0 or more, down below 0, a
    small hollow dash for a game he missed, the last one brightest) and the number reads AVG with
    the trend arrow; wider screens keep the line."""
    t = sample["gamescore"]["teams"][ab]
    pg.click('#tabs button[data-tab="myteams"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(TREND_COLS_JS, ab)
    if got is None:
        return [f"trend columns {ab}: no last game"]
    narrow = pg.evaluate("innerWidth <= 640")
    sign = lambda v: ("+" if v > 0 else "") + f"{v:.2f}"
    order = [p for p in t["skaters"] if p["pos"] != "D"] + [p for p in t["skaters"] if p["pos"] == "D"]
    players = [p for p in order if (p.get("trend") or {}).get("n")] + [p for p in t.get("trend_others") or [] if p["trend"]["n"]]
    if len(got) != len(players):
        return [f"trend columns {ab}: {len(got)} trends for {len(players)} players"]
    out = []
    for g, p in zip(got, players):
        tr = p["trend"]
        if not narrow:
            if g["cols"] or not g["line"] or g["label"] or g["arrow"]:
                out.append(f"trend {p['name']} at desktop width: {g}")
            continue
        sl = tr.get("slope")
        want = {"cols": True, "line": False, "rects": ["out" if v is None else "up" if v >= 0 else "dn" for v in tr["g"]],
                "last": len(tr["g"]) - 1, "nLast": 1, "label": "Avg", "num": sign(tr["avg"]),
                "arrow": "" if sl is None else "rising" if sl > 0.02 else "falling" if sl < -0.02 else "flat"}
        bad = {k: (g[k], v) for k, v in want.items() if g[k] != v}
        if g["w"] < 140 or g["h"] < 36:          # across the row, not the old 110 by 28
            bad["size"] = (g["w"], g["h"])
        if bad:
            out.append(f"trend columns {ab} {p['name']}: {bad}")
    return out[:4]


JERSEY_JS = """(ab) => {
  const c = [...document.querySelectorAll('main section.teamcard')].find(s => s.querySelector('.tc-head .tm').textContent.trim() === ab);
  if (!c) return null;
  const num = el => { const j = el && el.querySelector('.jno'); return j ? [j.textContent.trim(), j.dataset.tip || '', !!(j.nextElementSibling && j.nextElementSibling.matches('a.plink')) || j.parentElement.matches('td')] : null; };
  const nm = el => { const a = el.querySelector('a.plink'); return a ? a.childNodes[0].textContent.trim() : el.textContent.replace(/^#\\d+\\s*/, '').trim(); };
  const lg = c.querySelector('details.lastgame');
  return {
    chart: [...lg.querySelectorAll('.gs-chart .gs-row .gs-name, .gs-goalies .gs-row .gs-name, .gs-others .gs-row .gs-name')].map(e => [nm(e), num(e)]),
    box: [...lg.querySelectorAll('table.gs-box tbody tr:not(.grp) td:first-child')].map(e => [nm(e), num(e)]),
    numbers: [...lg.querySelectorAll('table.gs-table tbody tr:not(.grp) td:first-child')].map(e => [nm(e), num(e)]),
    lines: [...c.querySelectorAll(':scope > .tablewrap table tbody tr:not(.tot) td:nth-child(3)')].map(e => [nm(e), num(e)])};
}"""


def check_jersey_numbers(pg, sample, ab):
    """1.23.0 (John, 2026-11-27: "On my teams add the jersey numbers for all players"):
    every player on a My Teams card shows "#<number>" before his name, with a
    definition, wherever the data has his number (the chart, the goalies, Not in the last
    game, Game Score by part, Numbers and the lines); the Lines tab is unchanged."""
    t = sample["gamescore"]["teams"][ab]
    pg.click('#tabs button[data-tab="myteams"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(JERSEY_JS, ab)
    if not got:
        return [f"jersey numbers {ab}: no card"]
    def want(p):
        return None if p.get("num") is None else [f"#{p['num']}", f"Jersey number {p['num']}.", True]
    order = [p for p in t["skaters"] if p["pos"] != "D"] + [p for p in t["skaters"] if p["pos"] == "D"]
    others = [p for p in t.get("trend_others") or [] if p["trend"]["n"]]
    lines = [p for grp in ("lines", "pairs") for ln in sample["lines"][ab][grp] for p in ln["players"]]
    exp = {"chart": [[p["name"], want(p)] for p in order + t["goalies"] + others],
           "box": [[p["name"], want(p)] for p in order if p.get("cols")],
           "numbers": [[p["name"], want(p)] for p in order + others],
           "lines": [[p["name"], want(p)] for p in lines]}
    out = []
    for k, v in exp.items():
        if got[k] != v:
            bad = [(g, w) for g, w in zip(got[k], v) if g != w][:2]
            out.append(f"jersey numbers {ab} {k}: {len(got[k])} rows for {len(v)}; first differences {bad}")
    if not any(w for _, w in exp["chart"]) or not any(w is None for _, w in exp["chart"] + exp["lines"]):
        out.append("jersey numbers: the sample needs players with and without a number")
    pg.click('#tabs button[data-tab="lines"]')
    if pg.locator("main .jno").count():
        out.append("jersey numbers: the Lines tab shows them too (My Teams only)")
    return out


UPDATE_JS = """() => {
  const sub = document.querySelector('main p.sub'), b = sub && sub.querySelector('button.upd-no');
  const f = document.getElementById('dver'), w = document.getElementById('dver-w');
  return {sub: b ? b.textContent.trim() : null, act: b ? b.dataset.act : null, foot: f ? f.textContent.trim() : null, footShown: !!w && !w.hidden};
}"""


def check_update_number(pg, sample):
    """1.22.0 (John, 2026-11-25: "We need to add version numbers so we can track when
    things are updated"; he chose numbered data updates shown in the app)."""
    u, log = sample["update"], sample["update_log"]
    out = []
    pg.click('#tabs button[data-tab="today"]')
    got = pg.evaluate(UPDATE_JS)
    if got != {"sub": f"(data update {u['id']})", "act": "updates", "foot": u["id"], "footShown": True}:
        out.append(f"update number: {got}")
    pg.click('#tabs button[data-tab="settings"]')
    dd = pg.evaluate("(() => { const t = [...document.querySelectorAll('main dl.kv dt')].find(d => d.textContent.trim() === 'Data update'); return t ? [t.nextElementSibling.textContent.trim(), !!t.dataset.tip] : null; })()")
    if not dd or not dd[0].startswith(f"{u['id']}, the {u['n']}") or not dd[1]:
        out.append(f"update number in Settings: {dd}")
    pg.locator("#dver").click()
    pg.wait_for_timeout(80)
    h = pg.evaluate("""(() => { const s = document.getElementById('updates'); if (!s) return null;
      return {tab: document.querySelector('#tabs [aria-selected=true]').dataset.tab, top: Math.round(s.getBoundingClientRect().top),
        ids: [...s.querySelectorAll('.upd-log > li .upd-h b')].map(b => b.textContent.trim()),
        cur: [...s.querySelectorAll('.upd-log > li.cur .upd-h b')].map(b => b.textContent.trim()),
        why: [...s.querySelectorAll('.upd-log > li .upd-why')].map(p => p.textContent.trim()),
        changes: [...s.querySelectorAll('.upd-log > li .upd-ch')].map(l => [...l.children].map(x => x.textContent.trim()))}; })()""")
    want = {"tab": "help", "ids": [x["id"] for x in log], "cur": [u["id"]], "why": [x["why"] for x in log], "changes": [x["changes"] for x in log]}
    if not h or any(h[k] != v for k, v in want.items()) or not (-2 <= h["top"] <= 120):
        out.append(f"Help data updates: {h}")
    return out


def check_box_table(pg, sample, ab):
    """1.21.0 (John, 2026-11-25: a HockeyStats.com-style box table for My Teams, "build it
    without the Goals Above Replacement"): every skater's Game Score in six columns that
    add up to it, colored by sign, readable in both themes."""
    t = sample["gamescore"]["teams"][ab]
    sk = [p for p in t["skaters"] if p.get("cols")]
    if not sk:
        return []
    sign = lambda v: ("+" if v > 0 else "") + f"{v:.2f}"
    keys = ["gc", "on_o", "on_d", "pp", "pen", "other"]
    order = [p for p in sk if p["pos"] != "D"] + [p for p in sk if p["pos"] == "D"]
    pg.click('#tabs button[data-tab="myteams"]')
    out = []
    for scheme in ("light", "dark"):
        pg.emulate_media(color_scheme=scheme)
        got = pg.evaluate(BOX_JS, ab)
        if not got:
            return [f"box table {ab}: missing"]
        want = {"title": "Game Score by part",
                "heads": [[h, True] for h in ("Player", "Goal Creation", "On-Ice Offense", "On-Ice Defense", "PP", "Penalties", "Other", "Game Score")],
                "groups": [g for g, rows in (("Forwards", [p for p in sk if p["pos"] != "D"]), ("Defense", [p for p in sk if p["pos"] == "D"])) if rows],
                "rows": [[(f"#{p['num']}\xa0" if p.get("num") is not None else "") + p["name"]] + ["" if abs(p["cols"][k]) < 0.005 else sign(p["cols"][k]) for k in keys] + [sign(p["gs"])] for p in order],
                "classes": [["" if abs(p["cols"][k]) < 0.005 else "pos" if p["cols"][k] > 0 else "neg" for k in keys] for p in order]}
        out += [f"box table {ab} ({scheme}) {k}: {str(got.get(k))[:160]} (want {str(v)[:160]})" for k, v in want.items() if got.get(k) != v]
        if got.get("worst") is None or got["worst"] < 4.5:
            out.append(f"box table {ab} ({scheme}): a colored cell's text reads at {got.get('worst')} to 1 (want 4.5)")
        # 1.21.1 (John: "a clear explanation needs to be also included so users know exactly
        # what it is or does"): what it shows, how to read it, an example, every column in words
        names = ["Goal Creation", "On-Ice Offense", "On-Ice Defense", "PP", "Penalties", "Other"]
        top = max(sk, key=lambda p: p["gs"])
        ex = "For example, {}'s {} is {}.".format(top["name"], sign(top["gs"]), ", ".join(
            f"{sign(top['cols'][k])} {n.replace('PP', 'power play').lower()}" for k, n in zip(keys, names) if abs(top["cols"][k]) >= 0.005))
        how = got.get("how") or []
        if len(how) != 2 or not how[0].startswith("What it shows: where each skater's Game Score") \
                or not how[1].startswith("How to read it: read across a row.") or not how[1].endswith(ex):
            out.append(f"box table {ab} ({scheme}): explanation {[h[:70] for h in how]} (want what it shows, how to read it, ending {ex!r})")
        v = got.get("view") or {}
        if not (v.get("gsAtStart") and v.get("gsAtEnd") and v.get("namesAtEnd")):
            out.append(f"box table {ab} ({scheme}): Game Score column or names not kept in view {v}")
        if got.get("key") != [[n, True] for n in names] or got.get("ex") != ex:
            out.append(f"box table {ab} ({scheme}): column key {got.get('key')} or example {got.get('ex')!r}")
    pg.emulate_media(color_scheme="light")
    bad = [p["name"] for p in sk if abs(sum(p["cols"][k] for k in keys) - p["gs"]) > 0.011]
    if bad:
        out.append(f"box table {ab}: the columns do not add up to the Game Score for {bad[:3]}")
    return out


def check_now_team(b, site_dir, sample):
    """1.20.0: a skater who missed the last game and is on another team's roster today
    says which team, and a file without trend_others (1.19.0 data) still draws the
    chart without the group. A fresh page each time, no reload."""
    out = []
    for label, change, want in (("now on another team", "now", "Now with the Seattle Kraken"), ("1.19.0 file", "old", None)):
        alt = json.loads(json.dumps(sample))
        t = alt["gamescore"]["teams"]["FLA"]
        if change == "now":
            t["trend_others"][-1].update(on_roster=False, now_team="SEA")
        else:
            for tt in alt["gamescore"]["teams"].values():
                tt.pop("trend_others", None)
        with open(os.path.join(site_dir, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(alt) + ";\n")
        ctx = new_ctx(b, viewport={"width": 1280, "height": 900})
        ctx.add_init_script("try { localStorage.setItem('nda:v1', JSON.stringify({teams: ['FLA'], tab: 'myteams'})); } catch (e) {}")
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto("file://" + os.path.join(site_dir, "index.html"))
        pg.wait_for_selector("main details.lastgame .gs-chart")
        rows = pg.evaluate("[...document.querySelectorAll('main details.lastgame .gs-others .gs-row')].map(r => [r.querySelector('.gs-name a').childNodes[0].textContent.trim(), r.querySelector('.gs-out-txt').textContent.trim(), !!r.querySelector('.gs-out-txt [data-tip]')])")
        if want:
            last = t["trend_others"][-1]["name"]
            if not rows or rows[-1] != [last, want, True]:
                out.append(f"{label}: {rows[-1] if rows else rows} (want {[last, want, True]})")
        elif rows or pg.locator("main details.lastgame .gs-row .gs-trend").count() == 0:
            out.append(f"{label}: {len(rows)} rows in Not in the last game, or the trend is gone")
        if errs:
            out.append(f"{label}: script errors {errs[:2]}")
        ctx.close()
    return out


def check_last_game(pg, sample, ab):
    """My Teams: a followed team's card shows its last game, the final score and its
    result, then every player's Game Score (offense and defense bars with a definition
    on every part), the goalie, a numbers table and the MoneyPuck credit."""
    t = sample["gamescore"]["teams"][ab]
    pg.click('#tabs button[data-tab="myteams"]')
    pg.wait_for_timeout(40)
    got = pg.evaluate(LAST_GAME_JS, ab)
    if not got.get("last"):
        return [f"my teams {ab}: no last game ({got})"]
    sign = lambda v: ("+" if v > 0 else "") + f"{v:.2f}"
    order = [p for p in t["skaters"] if p["pos"] != "D"] + [p for p in t["skaters"] if p["pos"] == "D"]
    nseg = sum(1 for p in t["skaters"] for v in p["o"] + p["d"] if abs(v) >= 0.005)
    away, home = (t["opp"], ab) if t["home"] else (ab, t["opp"])
    sc = {ab: t["for"], t["opp"]: t["against"]}
    others = [p for p in t.get("trend_others") or [] if p["trend"]["n"]] if t.get("trend_games") else []
    want = {"names": [p["name"] for p in order] + [g["name"] for g in t["goalies"]],
            "vals": [sign(p["gs"]) for p in order] + [sign(g["gsax"]) for g in t["goalies"]],
            "segs": nseg, "segTips": True,
            "keys": [["Production", True], ["Play driving", True], ["Special teams", True], ["Usage", True]],
            "result": [{"W": "Won", "L": "Lost", "OTL": "OT loss"}[t["result"]], True],
            "scores": [f"{away} {sc[away]}", f"{home} {sc[home]}"], "tableRows": len(t["skaters"]) + (len(others) + 1 if others else 0), "heads": True, "credit": True, "labels": True,
            # the number beside each name is labeled and defined (John, 2026-10-26)
            "head": ["Player", "Game Score", True, "Hurt", "Helped"], "sides": True,
            "ticks": 0, "goalieBars": 0, "odLabels": True, "zeroAligned": True,
            "goalieText": [f"Allowed {g['ga']} goal{'' if g['ga'] == 1 else 's'} on {g['shots']} shots. An average goalie would have allowed {g['xga']:.2f} on those shots, so he {'saved' if g['gsax'] >= 0 else 'allowed'} {abs(g['gsax']):.2f} goals more than expected." for g in t["goalies"]], "valTips": True, "tableScore": True}
    # 1.19.0 (John, 2026-11-05: a trend line to identify players dragging the team down)
    if t.get("trend_games"):
        n = len(t["trend_games"])
        drag = sorted([p for p in order + others if p["trend"]["drag"]], key=lambda p: p["trend"]["avg"])
        want["trends"] = [[sign(p["trend"]["avg"]), p["trend"]["drag"], True, True, True, True, True, True]
                          if p["trend"]["n"] else None for p in order]
        for i, p in enumerate(order):
            if not p["trend"]["n"]:
                want["trends"][i] = got.get("trends", [None] * len(order))[i]   # a dash, no line
        want["trendHead"] = [f"Last {n}", True]
        want["dragRows"] = sum(1 for p in order if p["trend"]["drag"])
        want["dragLine"] = (f"Dragging the team down over its last {n} games: "
                            + ", ".join(f"{p['name']} ({sign(p['trend']['avg'])} a game{', not in the last game' if p in others else ''})" for p in drag) + "."
                            if drag else f"No skater is dragging the team down over its last {n} games.")
        # 1.20.0 (John, 2026-11-09: "Update the Dragging the team down over its last 10
        # games graph to include all players for My Team not just the one that played the
        # last game"): every other skater of the ten games, with the reason he was out
        inj = {str(x["player_id"]): x for x in sample["injuries"]["players"] if x.get("team") in (None, ab)}
        def why(p):
            if str(p["id"]) in inj:
                return f"{inj[str(p['id'])]['status']} {inj[str(p['id'])]['injury']}"
            if p.get("now_team"):
                return f"Now with the {sample['teams'][p['now_team']]['name']}"
            return "Not on the roster today" if p.get("on_roster") is False else "Did not play the last game"
        want["others"] = [[p["name"], "-", True, why(p), sign(p["trend"]["avg"]), True, p["trend"]["drag"], p["trend"]["drag"], True, True] for p in others]
        want["othersHead"] = "Not in the last game" if others else None
        want["tableOut"] = [1 if others else 0, len(others), True]
        want["othersHow"] = (f"They played for the {sample['teams'][ab]['name']} in some of its last {n} games but not in the last "
                             f"one, so they have no bars. Their trend covers the same {n} games as above.") if others else ""
    out = [f"my teams {ab} last game {k}: {got.get(k)} (want {v})" for k, v in want.items() if got.get(k) != v]
    if not got.get("how", "").startswith("Two bars per player"):
        out.append(f"my teams {ab} last game: the text above the chart does not open by explaining the two bars ({got.get('how', '')[:60]!r})")
    # the arena palette (John, 2026-10-26): scoreboard gold, blue-line blue, goal-light rose,
    # slate, and a navy goalie bar; lighter steps on the dark theme. Validated with the
    # data-viz checks (all pairs, both themes).
    swatch = "() => ['prod', 'drive', 'st', 'use'].map(k => getComputedStyle(document.querySelector('main .gs-legend .gs-sw.gs-' + k)).backgroundColor)"
    for scheme, cols in (("light", ["rgb(217, 154, 11)", "rgb(46, 111, 216)", "rgb(201, 71, 142)", "rgb(127, 138, 156)"]),
                         ("dark", ["rgb(191, 138, 16)", "rgb(74, 139, 232)", "rgb(204, 85, 144)", "rgb(141, 152, 170)"])):
        pg.emulate_media(color_scheme=scheme)
        seen = pg.evaluate(swatch)
        if seen != cols:
            out.append(f"my teams {ab} last game colors ({scheme}): {seen} (want {cols})")
    pg.emulate_media(color_scheme="light")
    if not got.get("open"):
        out.append(f"my teams {ab}: the last game starts closed")
    return out


WIN_MARKER_JS = """() => [...document.querySelectorAll('main .winbar')].map(w => {
  const p = w.querySelector('.puck'), bg = getComputedStyle(p).backgroundImage;
  const rgb = h => [1, 3, 5].map(i => parseInt(h.trim().slice(i, i + 2), 16));
  const gold = h => { const [r, g, b] = rgb(h); return r > 190 && g > 140 && b < 110; };
  const ca = w.style.getPropertyValue('--ca'), cb = w.style.getPropertyValue('--cb');
  return {sides: [ca.trim(), cb.trim()], white: p.classList.contains('lt'), wantWhite: gold(ca) || gold(cb),
          yellow: bg.includes('rgb(255, 210, 31)'), whiteFill: bg.includes('rgb(255, 255, 255)')};
})"""


def check_win_marker(pg):
    """Today: the win marker is yellow, or white where a side is a gold club color, so it
    stands out on every pair of team colors (John, 2026-10-23)."""
    pg.click('#tabs button[data-tab="today"]')
    pg.wait_for_timeout(40)
    out = []
    for m in pg.evaluate(WIN_MARKER_JS):
        if m["white"] != m["wantWhite"] or not (m["whiteFill"] if m["white"] else m["yellow"]):
            out.append(f"win marker on {m['sides']}: white={m['white']} yellow={m['yellow']}")
    return out[:3]


GOALIE_ROWS_JS = """() => [...document.querySelectorAll('main article.game')].map(card => {
  const c = card.getBoundingClientRect(), g = card.querySelector('.gks');
  if (!g) return {missing: true};
  const n = [...g.querySelectorAll('.gk-n')].map(e => e.getBoundingClientRect());
  const s = [...g.querySelectorAll('.gk-s')].map(e => (e.querySelector('.pill') || e).getBoundingClientRect());
  return {missing: n.length !== 2 || s.length !== 2,
          sameRow: s.every((r, i) => !r.height || (r.top < n[i].bottom && r.bottom > n[i].top)),
          separate: n.length === 2 && n[1].top >= n[0].bottom - 1,
          apart: s.every((r, i) => !r.width || r.left >= n[i].right - 0.5),
          inside: n.concat(s).every(r => r.right <= c.right + 0.5)};
})"""


MKT_JS = """() => [...document.querySelectorAll('main article.game')].map(a => {
  const f = a.querySelector('.pill.mkt');
  return [a.querySelector('.match').textContent.replace(/\\s+/g, ' ').trim(), f ? f.textContent.trim() : null, f ? (f.dataset.tip || '') : null, f ? f.tabIndex : null]; })"""


def check_market_flag(pg, data, follow):
    """1.18.0 (John, 2026-11-02: "There is no way Detroit is favored over the Florida
    Panthers"): a game whose sportsbook line favors the other team says so on its card,
    with the market's number in the definition, and on My Teams; a game where the market
    agrees has no flag."""
    out = []
    pg.click('#tabs button[data-tab="today"]')
    got = {m: (t, tip, tab) for m, t, tip, tab in pg.evaluate(MKT_JS)}
    for g in data["slate"]["games"]:
        mk, fav = g.get("market"), g.get("projected")
        key = next((m for m in got if g["away"] in m and g["home"] in m), None)
        if key is None:
            continue
        other = g["away"] if fav == g["home"] else g["home"]
        q = (mk or {}).get("home_prob" if other == g["home"] else "away_prob")
        text, tip, tab = got[key]
        if mk and q is not None and q > 0.5:
            want = f"Market favors {other} {q * 100:.1f}%"
            if text != want or f"{q * 100:.1f}%" not in (tip or "") or tab is None or tab < 0:
                out.append(f"today {key}: flag {text!r} (want {want!r}), definition {tip!r}, tab {tab}")
        elif text:
            out.append(f"today {key}: a market flag {text!r} where the market agrees or has no line")
    if follow:
        pg.click('#tabs button[data-tab="myteams"]')
        line = pg.evaluate(TODAY_CARD_JS, follow) or {}
        if "Market favors" not in line.get("line", ""):
            out.append(f"my teams {follow}: no market flag on today's line ({line.get('line')!r})")
    return out


BLEND_JS = """() => { const c = [...document.querySelectorAll('main section.card')].find(s => (s.querySelector('h2') || {}).textContent === 'Market blend test');
  if (!c) return null; return {state: (c.querySelector('.why') || {}).dataset.state, verdict: (c.querySelector('.why-verdict') || {}).textContent || '',
    marks: [...c.querySelectorAll('.why-tests .why-mark')].map(m => m.textContent.trim()), text: c.textContent.replace(/\\s+/g, ' ')}; }"""


def check_blend_panel(pg, blend, state):
    """The Model tab's Market blend test: its state, the two tests and the verdict."""
    pg.click('#tabs button[data-tab="model"]')
    got = pg.evaluate(BLEND_JS)
    if not got:
        return ["model: no Market blend test section"]
    out = []
    want_verdict = {"testing": "still being tested", "behind": "predicts worse", "small": "too small to trust", "passed": "In use since"}[state]
    if got["state"] != state or want_verdict not in got["verdict"]:
        out.append(f"model blend {state}: state {got['state']!r}, verdict {got['verdict']!r}")
    want_marks = ["Met", "Met"] if state == "passed" else (["Not yet", "Not yet"] if state == "testing" else ["Met", "Not yet"])
    if got["marks"] != want_marks:
        out.append(f"model blend {state}: tests {got['marks']} (want {want_marks})")
    if "50% model, 50% market" not in got["text"] or "40 such games" not in got["text"]:
        out.append(f"model blend {state}: the rule is not explained")
    return out


def check_form_panel(pg, comp):
    """1.24.0: the Model tab compares the form weights in use with the earlier ones."""
    pg.click('#tabs button[data-tab="model"]')
    text = " ".join((pg.locator("section.form-compare").text_content() or "").split()) if pg.locator("section.form-compare").count() else ""
    want = (["No game picked with the new weights has been settled yet"] if not comp["games"] else
            [f"{comp['correct']} of {comp['games']}", f"{comp['previous_correct']} of {comp['games']}",
             f"{comp['log_loss']:.4f}", f"{comp['previous_log_loss']:.4f}", f"disagreed on {comp['disagree']}"])
    return [f"model form weights: missing {w!r} in {text[:300]!r}" for w in want if w not in text]


def check_strong_picks(pg, s):
    """1.25.0: the Results tab counts the picks of 60 percent or more apart."""
    pg.click('#tabs button[data-tab="results"]')
    rows = pg.evaluate("() => [...document.querySelectorAll('section.strong-picks tbody tr')].map(r => [...r.cells].map(c => c.textContent.trim()))")
    want = [["60% or more", str(s["games"]), str(s["correct"]), f"{s['correct'] / s['games'] * 100:.1f}%"],
            ["Below 60%", str(s["rest_games"]), str(s["rest_correct"]), "-"]]
    return [] if rows == want else [f"results strong picks: {rows} (want {want})"]


CONTRAST_JS = """() => {
  const rgb = s => (s.match(/[\\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.5)) return c.slice(0, 3); } return [255, 255, 255]; };
  return [...document.querySelectorAll('main .pill')].filter(p => p.offsetWidth).map(p => {
    const fg = rgb(getComputedStyle(p).color).slice(0, 3), bg = bgOf(p), a = lum(fg), b = lum(bg);
    return [[...p.classList].filter(c => c !== 'pill' && c !== 'has-tip').join('.'), p.textContent.trim().slice(0, 30),
            Math.round((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) * 10) / 10]; }); }"""


def check_pill_contrast(b, url):
    """1.18.1 (John, 2026-11-02, a phone screenshot: "The note does not work on a dark
    background"): every tag's text stands out from what is behind it, in the light and
    dark themes and with Dark chosen in Settings. The dark theme turned all tag text
    near-black for the filled tags, and the Market favors tag, which has no fill, came
    out at 1.1 to 1 on the dark card. 1.18.2 (John: "Go ahead and fix the item found"):
    the LOSS tag's white text was 3.9 to 1 in the light theme. Every tag now needs
    4.5 to 1, the level for normal-size text, and a LOSS tag must be among them."""
    out = []
    for label, scheme, theme in (("light", "light", None), ("dark", "dark", None), ("Dark in Settings", "light", "dark")):
        ctx = new_ctx(b, viewport={"width": 1280, "height": 900}, color_scheme=scheme)
        pg = ctx.new_page()
        pg.goto(url)
        pg.evaluate(f"localStorage.setItem('nda:v1', JSON.stringify({{teams: ['FLA'], tab: 'today'{', theme: ' + repr(theme) if theme else ''}}}))")
        reload(pg)
        seen = set()
        for tab in ("today", "myteams", "standings", "injuries", "goalies"):
            pg.click(f'#tabs button[data-tab="{tab}"]')
            pg.wait_for_timeout(80)
            for cls, text, ratio in pg.evaluate(CONTRAST_JS):
                seen.add(cls.split(".")[0])
                need = 4.5
                if ratio < need:
                    out.append(f"{label} {tab}: tag {text!r} ({cls}) contrast {ratio} to 1 (want {need})")
        if not {"mkt", "clinch", "loss", "win"} <= seen:
            out.append(f"{label}: the outline, WIN and LOSS tags were not all on the page to measure ({sorted(seen)})")
        ctx.close()
    return out[:8]


REPORT_JS = """() => [...document.querySelectorAll('main article.game')].flatMap(card => {
  const g = card.querySelector('.gks'); if (!g) return [];
  const names = [...g.querySelectorAll('.gk-n')].map(e => e.textContent.replace(/\\s+/g, ' ').trim());
  return [...g.querySelectorAll('.gk-r')].map((r, i) => { const a = r.querySelector('a');
    return {name: names[i], text: r.textContent.replace(/\\s+/g, ' ').trim(), href: a ? a.getAttribute('href') : null,
            target: a ? a.getAttribute('target') : null, full: getComputedStyle(r).gridColumnStart === '1' && getComputedStyle(r).gridColumnEnd === '-1'}; }); })"""


def check_goalie_reports(pg, data):
    """1.17.0 (John, 2026-11-02: "Social media is the most updated"): under every
    starter on Today, who reported the start and when, linked to the post Daily Faceoff
    relays; a projection or rotation guess says no report yet."""
    pg.click('#tabs button[data-tab="today"]')
    got = pg.evaluate(REPORT_JS)
    want = []
    for g in data["slate"]["games"]:
        for side in ("away_side", "home_side"):
            gk = g[side].get("goalie") or {}
            if gk.get("name"):
                want.append(gk)
    out = []
    if len(got) != len(want):
        return [f"today: {len(got)} report lines for {len(want)} starters"]
    by_name = {}
    for r in got:
        by_name.setdefault(r["name"].split(" (")[0].replace("\u00a0", " ").strip(), []).append(r)
    for gk in want:
        r = (by_name.get(gk["name"]) or [None]).pop(0) if by_name.get(gk["name"]) else None
        if not r:
            out.append(f"today: no report line for {gk['name']}")
            continue
        if not r["full"]:
            out.append(f"today: {gk['name']}'s report line does not span its row")
        if gk.get("reported_by"):
            verb = "Confirmed by" if gk.get("source") == "DFO_CONFIRMED" else "Likely, per" if gk.get("report_strength") == "Likely" else "Reported by"
            if not r["text"].startswith(f"{verb} {gk['reported_by']}"):
                out.append(f"today: {gk['name']}: {r['text']!r} does not credit {gk['reported_by']}")
            if gk.get("source_url") and (r["href"] != gk["source_url"] or r["target"] != "_blank"):
                out.append(f"today: {gk['name']}: the reporter does not link to the post in a new tab ({r['href']})")
            if gk.get("reported_at") and not re.search(r"\d{1,2}:\d{2}\s?[AP]M", r["text"]):
                out.append(f"today: {gk['name']}: no time on {r['text']!r}")
        else:
            want_t = "Daily Faceoff's projection; no report yet" if gk.get("source") == "DFO_PROJECTED" else "The model's rotation guess; no report yet"
            if r["text"] != want_t:
                out.append(f"today: {gk['name']}: {r['text']!r} (want {want_t!r})")
    pg.click('#tabs button[data-tab="goalies"]')
    head = pg.locator("main th", has_text="Report")
    if head.count() != 1 or "beat writer" not in (head.first.get_attribute("data-tip") or ""):
        out.append("goalies: the Report column has no definition")
    return out[:6]


def check_goalie_rows(pg, n_games):
    """Today: each game's two goalies sit on their own rows and each status tag stays on
    its goalie's row, inside the card (John, 2026-10-23)."""
    pg.click('#tabs button[data-tab="today"]')
    pg.wait_for_timeout(40)
    rows = pg.evaluate(GOALIE_ROWS_JS)
    if len(rows) != n_games:
        return [f"today: {len(rows)} game cards with goalie rows, expected {n_games}"]
    out = []
    for i, r in enumerate(rows):
        bad = [k for k in ("sameRow", "separate", "apart", "inside") if not r.get(k)] if not r.get("missing") else ["missing"]
        if bad:
            out.append(f"today card {i + 1}: goalie rows {bad}")
    return out[:3]


DFS_GOALIES_JS = """() => {
  const t = [...document.querySelectorAll('main section.card')].find(c => /Goalies/.test(c.querySelector('h2').textContent));
  if (!t) return null;
  const col = [...t.querySelectorAll('thead th')].findIndex(h => h.textContent.trim() === 'Win %');
  return [...t.querySelectorAll('tbody tr')].map(r => parseFloat(r.children[col].textContent));
}"""


def check_dfs_goalies(pg, n):
    """The DFS goalie board lists every probable starter, highest win % first (John, 2026-10-23)."""
    pg.click('#tabs button[data-tab="dfs"]')
    pg.wait_for_timeout(40)
    wp = pg.evaluate(DFS_GOALIES_JS)
    if wp is None or len(wp) != n:
        return [f"dfs: {None if wp is None else len(wp)} goalie rows, expected {n}"]
    if wp != sorted(wp, reverse=True):
        return [f"dfs: goalies not sorted by win % {wp}"]
    return []


PICK_JS = """() => [...document.querySelectorAll('main article.game')].map(c => {
  const p = c.querySelector('.pickline');
  if (!p) return null;
  const mp = p.querySelector('.pill.mypick') || {dataset: {}}, star = p.querySelector('.pk-star svg use');
  const sb = p.querySelector('.pk-star'), r = sb ? sb.getBoundingClientRect() : {width: 0};
  return {n: c.querySelectorAll('.pickline').length, pill: mp.textContent || '', tip: !!mp.dataset.tip,
    team: (p.querySelector('.tm') || {}).textContent || '', name: (p.querySelector('.pick') || {}).textContent || '',
    pct: (p.querySelector('.pick-pct > b') || {}).textContent || '',
    star: !!star && star.getAttribute('href') === '#i-star' && r.width >= 30,
    gold: getComputedStyle(p, '::before').backgroundImage.includes('rgb(255, 204, 31)'),
    ink: getComputedStyle(p.querySelector('.pick') || p).color};
})"""


def check_my_pick(pg, sample):
    """Every game card shows the pick on a gold banner with a star crest: a MY PICK
    tag (with its definition), the team's badge, its name and the win probability,
    in the same dark ink on gold in the light and the dark theme."""
    pg.click('#tabs button[data-tab="today"]')
    fails = []
    for scheme in ("light", "dark"):
        pg.emulate_media(color_scheme=scheme)
        got = pg.evaluate(PICK_JS)
        for g, c in zip(sample["slate"]["games"], got):
            if not g.get("projected"):
                continue
            want = {"n": 1, "pill": "My pick", "tip": True, "team": g["projected"], "name": sample["teams"][g["projected"]]["name"],
                    "pct": f"{g['win_prob'] * 100:.1f}%", "star": True, "gold": True, "ink": "rgb(15, 26, 43)"}
            if c != want:
                fails.append(f"pick banner on {g['matchup']} ({scheme}): {c} (want {want})")
                break
    pg.emulate_media(color_scheme="light")   # the contexts use the default, light
    return fails


FINAL_JS = """() => [...document.querySelectorAll('main article.game')].map(c => {
  const f = c.querySelector('.finalbar');
  if (!f) return null;
  const p = f.querySelector('.pill') || {dataset: {}, classList: []};
  return {after_banner: !!(f.previousElementSibling && f.previousElementSibling.classList.contains('pickline')),
    label: f.querySelector('.fs-lab').textContent, scores: [...f.querySelectorAll('.fs-team')].map(t => t.textContent.replace(/\\s+/g, ' ').trim()),
    winner: (f.querySelector('.fs-team.w > span') || {}).textContent || '', tag: p.textContent, tip: !!p.dataset.tip};
})"""


def check_final_results(pg, sample):
    """A finished game shows its final score on a scoreboard strip right under the
    pick banner, the winner lit, and WIN or LOSS for the pick (with a definition);
    a game not yet over shows no strip."""
    pg.click('#tabs button[data-tab="today"]')
    got, fails, seen = pg.evaluate(FINAL_JS), [], set()
    for g, c in zip(sample["slate"]["games"], got):
        r = g.get("result")
        if not r:
            if c is not None:
                fails.append(f"final strip on unfinished {g['matchup']}: {c}")
            continue
        per = "" if r["last_period"] == "REG" else "/" + r["last_period"]
        want = {"after_banner": True, "label": "Final" + per,
                "scores": [f"{g['away']} {r['away_score']}", f"{g['home']} {r['home_score']}"],
                "winner": r["winner"], "tag": "Win" if r["pick"] == "win" else "Loss", "tip": True}
        if c != want:
            fails.append(f"final strip on {g['matchup']}: {c} (want {want})")
        seen.add(r["pick"])
    if seen != {"win", "loss"}:
        fails.append(f"the sample should show a won and a lost pick, saw {sorted(seen)}")
    return fails


INJ_JS = """() => {
  const main = document.querySelector('main');
  return {
    pressed: [...main.querySelectorAll('.seg.inj button[aria-pressed="true"]')].map(b => b.dataset.arg),
    teams: [...main.querySelectorAll('section.card[data-team]')].map(s => s.dataset.team),
    rows: main.querySelectorAll('table.inj tbody tr').length,
    links: main.querySelectorAll('table.inj tbody a.plink').length,
    pills: [...main.querySelectorAll('table.inj .pill.inj')].map(p => [p.textContent.trim(), !!p.dataset.tip]),
    lineup: [...main.querySelectorAll('table.inj .pill.ok')].map(p => { const td = p.closest('td'), a = td.querySelector('a.plink');
      return [(a ? a.childNodes[0] : td.childNodes[0]).textContent.trim(), !!p.dataset.tip]; }),
    statusTip: (main.querySelector('table.inj th:nth-child(3)') || {dataset: {}}).dataset.tip || '',
    tiles: [...main.querySelectorAll('.tile b')].map(b => +b.textContent),
    empty: (main.querySelector('.card.empty') || {}).textContent || ''
  };
}"""


def check_injuries_tab(pg, sample, mob):
    """The Injuries tab lists every injured player by team with a status tag and
    its definition, links players with an NHL id, marks the one Daily Faceoff has
    in today's lineup, filters to today's games and to My Teams (FLA is followed
    by now), and remembers the filter."""
    rows, fails = sample["injuries"]["players"], []
    today = {t for g in sample["slate"]["games"] for t in (g["away"], g["home"])}
    pg.click('#tabs button[data-tab="injuries"]')
    pg.click('main .seg.inj button[data-arg="all"]')
    a = pg.evaluate(INJ_JS)
    ids = sum(1 for r in rows if r.get("player_id"))
    if a["rows"] != len(rows) or a["links"] != ids:
        fails.append(f"injuries, all teams: {a['rows']} rows and {a['links']} links (want {len(rows)} and {ids})")
    if a["tiles"][:1] != [len(rows)] or sum(a["tiles"][1:]) != len(rows):
        fails.append(f"injury tiles {a['tiles']} do not add up to {len(rows)}")
    if not all(t for _, t in a["pills"]) or len(a["pills"]) != len(rows):
        fails.append("an injury status tag has no definition")
    if "LTIR long-term injured reserve" not in a["statusTip"]:
        fails.append(f"Status heading on Injuries has the wrong definition: {a['statusTip'][:60]!r}")
    lineup = [r["name"] for r in rows if r.get("in_lineup")]
    if [n for n, _ in a["lineup"]] != lineup or not all(t for _, t in a["lineup"]):
        fails.append(f"IN LINEUP tags {a['lineup']} (want {lineup}, each with a definition)")
    pg.click('main .seg.inj button[data-arg="today"]')
    b = pg.evaluate(INJ_JS)
    want = sum(1 for r in rows if r["team"] in today)
    if b["pressed"] != ["today"] or not set(b["teams"]) <= today or b["rows"] != want:
        fails.append(f"injuries, today's games: teams {b['teams']} with {b['rows']} rows (want {want})")
    pg.click('main .seg.inj button[data-arg="mine"]')
    c = pg.evaluate(INJ_JS)
    fla = sum(1 for r in rows if r["team"] == "FLA")
    if c["teams"] != (["FLA"] if fla else []) or c["rows"] != fla:
        fails.append(f"injuries, My Teams: teams {c['teams']} with {c['rows']} rows (want FLA with {fla})")
    reload(pg)
    if pg.evaluate(INJ_JS)["pressed"] != ["mine"]:
        fails.append("the injuries filter is not remembered after a reload")
    pg.click('#tabs button[data-tab="injuries"]')
    pg.click('main .seg.inj button[data-arg="all"]')
    return fails


UPD_JS = "() => [...document.querySelectorAll('main [data-upd]')].map(e => [e.className, e.textContent.trim()])"


def check_update_status(b, http_url, file_url, sample):
    """The line under each title says when the next scheduled update is (9:00 AM and
    4:45 PM US Central, all year), counts down, turns into 'due' once a scheduled time passes without
    newer data, checks for the file on its own while due (every 5 minutes, every 15
    once late), loads newer data when it appears, and a saved copy says it does not
    update. The fixture was built at 2026-10-23T22:28:41Z; the clock is set around it."""
    from datetime import datetime, timezone
    fails = []
    built = sample["generated_utc"]
    newer = dict(sample, generated_utc="2026-10-24T14:31:00Z")
    hits = []

    def serve(state):
        def handler(route):
            hits.append(route.request.url)
            body = json.dumps(newer if state["new"] else sample)
            route.fulfill(status=200, content_type="application/json", body=body)
        return handler

    def opened(when, url=http_url, tz="America/Chicago"):
        ctx = new_ctx(b, viewport={"width": 1280, "height": 900}, timezone_id=tz,
                            locale="en-US", service_workers="block")
        state = {"new": False}
        ctx.route("**/data/latest.json*", serve(state))
        pg = ctx.new_page()
        pg.clock.install(time=datetime.fromisoformat(when.replace("Z", "+00:00")))
        hits.clear()
        pg.goto(url)
        pg.wait_for_timeout(300)
        return ctx, pg, state

    def lines(pg):
        return pg.evaluate(UPD_JS)

    def advance(pg, minutes):
        for _ in range(int(minutes * 3)):                 # the page ticks every 20 seconds
            pg.clock.run_for(20000)
        pg.wait_for_timeout(300)                          # let a started fetch finish

    # 1. an hour after the evening build: the next run is 14:00 UTC, 9:00 AM in Chicago
    ctx, pg, _ = opened("2026-10-23T23:28:00Z")
    got = lines(pg)
    want = "Next scheduled update about 9:00 AM CDT, in 14 h 32 min."
    if not got or got[0] != ["upd fresh", want]:
        fails.append(f"fresh status wrong: {got[:1]} (want {want})")
    advance(pg, 30)
    got = lines(pg)
    if not got or "in 14 h 2 min." not in got[0][1]:
        fails.append(f"status does not count down: {got[:1]}")
    if len(hits) != 1:
        fails.append(f"fresh data: the page should not keep checking ({len(hits)} requests)")
    pg.click("main button[data-act=refresh]")
    pg.wait_for_timeout(300)
    toast = pg.inner_text("#toast")
    if "Next scheduled update about 9:00 AM CDT" not in toast:
        fails.append(f"the check button does not say when the next update is: {toast!r}")
    for t in ("lines", "standings"):
        pg.click(f'#tabs button[data-tab="{t}"]')
        if not lines(pg):
            fails.append(f"no update status on the {t} tab")
    pg.click('#tabs button[data-tab="settings"]')
    txt = pg.inner_text("main")
    if "Twice a day, about 9:00 AM CDT and 4:45 PM CDT your time." not in txt:
        fails.append("Settings does not show the schedule in local time")
    for term in ("Schedule", "Next update"):
        el = pg.locator("main dl.kv dt", has_text=term)
        if el.count() != 1 or not el.first.get_attribute("data-tip"):
            fails.append(f"Settings row {term!r} missing or without its definition")
    ctx.close()

    # 2. 20 minutes after the 14:00 UTC (9:00 AM CDT) run was due, with no newer file yet
    ctx, pg, state = opened("2026-10-24T14:20:00Z")
    got = lines(pg)
    if not got or got[0][0] != "upd due" or "New data is due: the 9:00 AM CDT update has not posted yet." not in got[0][1]:
        fails.append(f"due status wrong: {got[:1]}")
    advance(pg, 5)
    if len(hits) != 2:
        fails.append(f"while due the page should check every 5 minutes ({len(hits)} requests after 5 minutes)")
    state["new"] = True                                 # the run posts its file
    advance(pg, 5)
    got = lines(pg)
    if len(hits) != 3 or not got or got[0] != ["upd fresh", "Next scheduled update about 4:45 PM CDT, in 7 h 15 min."]:
        fails.append(f"newer data not picked up on its own: {len(hits)} requests, {got[:1]}")
    if "Updated to the latest data" not in pg.inner_text("#toast"):
        fails.append("no toast when newer data loads")
    ctx.close()

    # 3. more than three hours late: say so, and check less often
    ctx, pg, _ = opened("2026-10-24T17:10:00Z")
    got = lines(pg)
    want = "The 9:00 AM CDT update is 3 h 10 min late; GitHub may have skipped it."
    if not got or got[0][0] != "upd late" or want not in got[0][1] or "about 4:45 PM CDT" not in got[0][1]:
        fails.append(f"late status wrong: {got[:1]}")
    advance(pg, 10)
    n10 = len(hits)
    advance(pg, 5)
    if n10 != 1 or len(hits) != 2:
        fails.append(f"once late the page should check every 15 minutes ({n10} then {len(hits)} requests)")
    ctx.close()

    # 4a. standard time: the same 9:00 AM Central is 15:00 UTC after 2026-11-01
    ctx, pg, _ = opened("2026-11-02T15:20:00Z")
    got = lines(pg)
    if not got or got[0][0] != "upd due" or "the 9:00 AM CST update has not posted yet" not in got[0][1]:
        fails.append(f"standard-time status wrong: {got[:1]}")
    pg.click('#tabs button[data-tab="settings"]')
    if "Twice a day, about 9:00 AM CST and 4:45 PM CST your time." not in pg.inner_text("main"):
        fails.append("Settings schedule wrong in standard time")
    ctx.close()
    # 4b. a viewer in another time zone sees the same moment in their own time
    ctx, pg, _ = opened("2026-10-23T23:28:00Z", tz="America/New_York")
    got = lines(pg)
    if not got or got[0] != ["upd fresh", "Next scheduled update about 10:00 AM EDT, in 14 h 32 min."]:
        fails.append(f"Eastern-time viewer status wrong: {got[:1]}")
    ctx.close()

    # 4. a downloaded copy never updates, and says so
    ctx, pg, _ = opened("2026-10-24T14:20:00Z", file_url)
    got = lines(pg)
    if not got or got[0][0] != "upd copy" or "does not update" not in got[0][1]:
        fails.append(f"saved copy status wrong: {got[:1]}")
    ctx.close()
    if built != "2026-10-23T22:28:41Z":
        fails.append(f"fixture build time changed to {built}: update the times in check_update_status")
    return [f"update status: {m}" for m in fails]


SW_JS = """async () => {
  const keys = [];
  for (const name of await caches.keys()) for (const r of await (await caches.open(name)).keys()) keys.push(r.url);
  return keys.filter(u => u.includes('/data/latest.json'));
}"""


LOGO_HOST = "https://assets.nhle.com/**"
# a stand-in logo: a plain circle, served in place of the NHL's image so the test
# never leaves this machine (no NHL logo is stored in this repository)
STUB_LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5" fill="#123456"/></svg>'


def new_ctx(b, **kw):
    """A browser context that cannot reach the NHL's image server, so every badge
    keeps its color swatch (the fallback); check_logos serves a stand-in instead."""
    ctx = b.new_context(**kw)
    ctx.route(LOGO_HOST, lambda r: r.abort())
    return ctx


LOGO_JS = """() => ({
  big: [...document.querySelectorAll('main article.game .match .tm')].map(t => [t.textContent.trim(), t.classList.contains('logo-on'),
    !!t.querySelector('img.tm-logo') && t.querySelector('img.tm-logo').naturalWidth > 0, getComputedStyle(t).backgroundColor]),
  pick: [...document.querySelectorAll('main .pickline .tm')].map(t => [t.classList.contains('logo-on'), !!t.querySelector('source')]),
  src: (document.querySelector('main article.game .match img.tm-logo') || {}).src || ''})"""


def check_logos(b, url, sample):
    """Official logos (John, 2026-10-26): every badge whose logo loads shows the logo
    and keeps its abbreviation in the page; the gold pick banner always uses the light
    logo; a logo that fails leaves the color badge; Badges only in Settings asks for
    no logo at all and is remembered."""
    out = []
    asked = []
    ctx = b.new_context(viewport={"width": 1280, "height": 900})
    def serve(route):
        asked.append(route.request.url)
        ab = route.request.url.rsplit("/", 1)[-1].split("_")[0]
        if ab == "NYR":                      # one team's logo is missing: its badge must stay
            route.fulfill(status=404, body="")
        else:
            route.fulfill(status=200, content_type="image/svg+xml", body=STUB_LOGO)
    ctx.route(LOGO_HOST, serve)
    pg = ctx.new_page()
    pg.goto(url)
    pg.wait_for_timeout(600)
    got = pg.evaluate(LOGO_JS)
    games = sample["slate"]["games"]
    want_teams = [ab for g in games for ab in (g["away"], g["home"])]
    if [x[0] for x in got["big"]] != want_teams:
        out.append(f"logos: game badges lost their abbreviations {[x[0] for x in got['big']]}")
    for ab, on, img, bg in got["big"]:
        if ab == "NYR":
            if on or img or bg in ("rgba(0, 0, 0, 0)", "transparent"):
                out.append(f"logos: NYR's missing logo did not fall back to its badge ({on}, {img}, {bg})")
        elif not (on and img):
            out.append(f"logos: {ab} shows no logo ({on}, {img})")
    bad = [p for p in got["pick"] if not p[0] or p[1]]
    if bad or not got["pick"]:
        out.append(f"logos: pick banner logos {got['pick']} (want the light logo, loaded)")
    if "assets.nhle.com/logos/nhl/svg/" not in got["src"] or not got["src"].endswith("_light.svg"):
        out.append(f"logos: unexpected logo address {got['src']}")
    # a dark theme asks for the dark logo on the cards
    pg.emulate_media(color_scheme="dark")
    reload(pg); pg.wait_for_timeout(600)
    dark = pg.evaluate("() => (document.querySelector('main article.game .match img.tm-logo') || {}).currentSrc || ''")
    if not dark.endswith("_dark.svg"):
        out.append(f"logos: dark theme loaded {dark}, want the _dark.svg logo")
    pg.emulate_media(color_scheme="light")
    # Badges only: no logo requested, badges shown, the choice remembered
    pg.click('#tabs button[data-tab="settings"]')
    if not pg.locator('main button[data-act="logos"][data-arg="off"]').count():
        ctx.close()
        return out + ["logos: Settings has no Badges only choice"]
    pg.click('main button[data-act="logos"][data-arg="off"]')
    asked.clear()
    reload(pg); pg.wait_for_timeout(400)
    pg.click('#tabs button[data-tab="today"]'); pg.wait_for_timeout(300)
    off = pg.evaluate("() => [document.querySelectorAll('main img.tm-logo').length, document.querySelectorAll('main .tm.logo-on').length]")
    if off != [0, 0] or asked:
        out.append(f"logos: Badges only still shows or asks for logos ({off}, {len(asked)} requests)")
    ctx.close()
    return out


# Install app (1.12.0). A real install prompt from the test browser is held back so
# each case is the same every run; FAKE_BIP plays Android's prompt.
BLOCK_BIP = "window.addEventListener('beforeinstallprompt', e => { if (!e.ndaFake) e.stopImmediatePropagation(); }, true);"
FAKE_BIP = """() => { window.__prompted = 0; const e = new Event('beforeinstallprompt', {cancelable: true}); e.ndaFake = true;
  e.prompt = () => { window.__prompted++; return Promise.resolve(); };
  e.userChoice = Promise.resolve({outcome: 'accepted', platform: 'web'});
  window.dispatchEvent(e); return e.defaultPrevented; }"""
STANDALONE = "Object.defineProperty(Navigator.prototype, 'standalone', {configurable: true, get: () => true});"
IPHONE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/18.6 Mobile/15E148 Safari/604.1")
ANDROID_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36")
INSTALL_JS = """() => { const btn = document.getElementById('getapp-btn'), dlg = document.getElementById('getapp'), ban = document.getElementById('install');
  const vis = el => !!el && !el.hidden && el.getClientRects().length > 0, open = !!dlg && dlg.open;
  const first = open ? dlg.querySelector('.howto') : null, r = open ? dlg.getBoundingClientRect() : null;
  return {btn: vis(btn), btnText: btn ? btn.textContent.trim() : '', banner: vis(ban), bannerText: ban ? ban.textContent.trim() : '',
    open: open, first: first ? first.dataset.os : '', text: open ? dlg.innerText : '',
    share: open ? dlg.querySelectorAll('.howto[data-os="ios"] use[href="#i-share"]').length : 0,
    box: r ? [r.left, r.right, r.top, r.bottom] : null, vw: document.documentElement.clientWidth, vh: innerHeight,
    sw: document.documentElement.scrollWidth,
    tab: (document.querySelector('#tabs [aria-selected="true"]') || {dataset: {}}).dataset.tab,
    hint: localStorage.getItem('nda:installHint')}; }"""
DAY_MS = 86400000


def _until(hint):
    try:
        return float(hint)
    except (TypeError, ValueError):
        return 0.0


def check_install(b, http_url, file_url):
    """Install app (John, 2026-10-27): a header button stays until the app runs from
    the home screen; Android's own install prompt opens in one tap; an iPhone gets the
    steps in place (Share icon drawn, Safari on iOS 26 and Chrome); no install banner beside the
    header button (one prompt, John 2026-11-01); a downloaded copy (file://) offers no install."""
    out, errs = [], []

    def opened(url, ua=None, w=390, h=844, mob=True, init=()):
        kw = dict(viewport={"width": w, "height": h}, is_mobile=mob, has_touch=mob)
        if ua:
            kw["user_agent"] = ua
        ctx = new_ctx(b, **kw)
        ctx.add_init_script(BLOCK_BIP)
        for js in init:
            ctx.add_init_script(js)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url)
        pg.wait_for_timeout(150)
        return ctx, pg

    def state(pg):
        return pg.evaluate(INSTALL_JS)

    # Android: the browser's own install prompt, one tap from the header button
    ctx, pg = opened(http_url, ANDROID_UA, 412, 915)
    if not pg.evaluate(FAKE_BIP):
        out.append("install: the app did not keep Android's install prompt for its own button")
    pg.wait_for_timeout(50)
    s = state(pg)
    if not s["btn"] or "Install" not in s["btnText"]:
        out.append(f"install: Android has no Install app button in the header ({s['btn']}, {s['btnText']!r})")
    elif s["banner"]:
        out.append("install: a second install prompt (the banner) shows beside the header button; one prompt only (John, 2026-11-01)")
    else:
        pg.tap("#getapp-btn")
        pg.wait_for_timeout(80)
        if pg.evaluate("window.__prompted") != 1:
            out.append("install: the Android header button did not open the browser's install prompt")
        pg.evaluate("window.dispatchEvent(new Event('appinstalled'))")
        pg.wait_for_timeout(50)
        s = state(pg)
        if s["btn"] or s["banner"]:
            out.append(f"install: button or banner still shown after the install ({s['btn']}, {s['banner']})")
    ctx.close()

    # iPhone: no install prompt exists, so the steps open in place
    ctx, pg = opened(http_url, IPHONE_UA)
    s = state(pg)
    if not s["btn"]:
        out.append("install: iPhone has no Install app button in the header")
    else:
        pg.tap("#getapp-btn")
        pg.wait_for_timeout(80)
        s = state(pg)
        if not s["open"] or s["first"] != "ios":
            out.append(f"install: the iPhone button did not open the iPhone steps ({s['open']}, {s['first']!r})")
        else:
            for need in ("Add to Home Screen", "Share", "•••", "Open as Web App", "Chrome", "16.4"):
                if need not in s["text"]:
                    out.append(f"install: the iPhone steps miss {need!r}")
            if s["share"] < 1:
                out.append("install: the iPhone steps do not draw the Share icon")
            left, right, top, bottom = s["box"]
            if left < 0 or right > s["vw"] or top < 0 or bottom > s["vh"] + 1:
                out.append(f"install: the steps run off the screen {s['box']} ({s['vw']}x{s['vh']})")
            pg.tap("#getapp [data-act=closeApp]")
            pg.wait_for_timeout(50)
            if state(pg)["open"]:
                out.append("install: Close did not close the steps")
    s = state(pg)
    if s["banner"]:
        out.append("install: the iPhone banner duplicates the header button; one prompt only (John, 2026-11-01)")
    pg.click('#tabs button[data-tab="settings"]')
    txt = pg.inner_text("main")
    if "Add to Home Screen" not in txt or "Chrome" not in txt or not pg.locator('main use[href="#i-share"]').count():
        out.append("install: Settings > Get the app lacks the new iPhone steps")
    ctx.close()

    # the narrowest phones: the header button must not push the page sideways
    ctx, pg = opened(http_url, IPHONE_UA, 320, 640)
    s = state(pg)
    if not s["btn"] or s["sw"] > s["vw"] + 1:
        out.append(f"install: 320 px phone: button {s['btn']}, page width {s['sw']} > {s['vw']}")
    ctx.close()

    # running from the home screen: nothing left to install
    ctx, pg = opened(http_url, IPHONE_UA, init=[STANDALONE])
    s = state(pg)
    if s["btn"] or s["banner"]:
        out.append(f"install: the installed app still offers an install ({s['btn']}, {s['banner']})")
    ctx.close()

    # a computer without an install prompt (Safari, Firefox): the computer steps first
    ctx, pg = opened(http_url, None, 1280, 900, False)
    s = state(pg)
    if not s["btn"]:
        out.append("install: a computer has no Install app button")
    else:
        pg.click("#getapp-btn")
        pg.wait_for_timeout(80)
        s = state(pg)
        if not s["open"] or s["first"] != "computer" or "Add to Dock" not in s["text"]:
            out.append(f"install: the computer steps did not open first ({s['open']}, {s['first']!r})")
        pg.mouse.click(4, 450)                 # outside the steps
        pg.wait_for_timeout(50)
        if state(pg)["open"]:
            out.append("install: a click outside the steps did not close them")
    ctx.close()

    # a downloaded copy cannot be installed
    ctx, pg = opened(file_url, None, 1280, 900, False)
    if state(pg)["btn"]:
        out.append("install: a downloaded copy (file://) offers an install it cannot do")
    ctx.close()
    return out + [f"install: script error {e}" for e in errs[:3]]


def check_sw_cache(b, http_url):
    """The offline copy keeps one entry per file: checking for newer data (which adds
    ?ts= to the address) must not leave a new 300 KB copy behind every time."""
    ctx = new_ctx(b, viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    pg.goto(http_url)
    pg.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.controller", timeout=15000)
    for _ in range(3):
        pg.click("main button[data-act=refresh]")
        pg.wait_for_timeout(400)
    keys = pg.evaluate(SW_JS)
    ctx.close()
    return [] if len(keys) == 1 else [f"offline cache holds {len(keys)} copies of the data file: {keys}"]


def main():
    tmp = tempfile.mkdtemp(prefix="nda_ui_")
    site = os.path.join(tmp, "app")
    shutil.copytree(os.path.join(ROOT, "app"), site)
    sample = json.load(open(os.path.join(HERE, "fixtures", "sample_latest.json"), encoding="utf-8"))
    open(os.path.join(site, "data", "latest.js"), "w", encoding="utf-8").write("window.NDA_DATA=" + json.dumps(sample) + ";\n")
    shutil.copy(os.path.join(HERE, "fixtures", "sample_latest.json"), os.path.join(site, "data", "latest.json"))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=site)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    urls = [f"http://127.0.0.1:{httpd.server_address[1]}/index.html", "file://" + os.path.join(site, "index.html")]
    fails = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for url in urls:
            for name, w, h, mob in SIZES:
                ctx = new_ctx(b, viewport={"width": w, "height": h}, is_mobile=mob, has_touch=mob)
                # player pages are stubbed: the test never leaves this machine
                ctx.route("https://www.nhl.com/**", lambda r: r.fulfill(status=200, content_type="text/html", body="<title>NHL.com stub</title>"))
                pg = ctx.new_page()
                errs = []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                # a logo the browser cannot fetch is the badge fallback working, not a script error
                pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "assets.nhle.com" not in (m.location or {}).get("url", "") else None)
                pg.goto(url)
                pg.click('#tabs button[data-tab="myteams"]')
                pg.click('button.chip[data-arg="FLA"]')
                for t in TABS:
                    pg.click(f'#tabs button[data-tab="{t}"]')
                    pg.wait_for_timeout(60)
                    sw, cw = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
                    if sw > cw + 1:
                        fails.append(f"{name} {t}: page scrolls sideways ({sw} > {cw})")
                    teams = list(sample["teams"])
                    for miss in pg.evaluate(COVERAGE_JS, [sorted(ABBREV_HEADS), TOKENS + teams]):
                        fails.append(f"{name} {t}: {miss}")
                    text = pg.inner_text("main").lower()
                    for word in BANNED:
                        if word in text:
                            fails.append(f"{name} {t}: banned wording '{word}'")
                n_cards = pg.evaluate("0")
                pg.click('#tabs button[data-tab="today"]')
                n_cards = pg.locator("article.game").count()
                if n_cards != len(sample["slate"]["games"]):
                    fails.append(f"{name}: {n_cards} game cards for {len(sample['slate']['games'])} games")
                labels = pg.evaluate("[...document.querySelectorAll('.winbar > span')].map(e => e.innerText.trim())")
                if len(labels) != 2 * n_cards or not all(re.match(r"^[A-Z]{3} \d", x) for x in labels):
                    fails.append(f"{name}: win bar labels broken {labels}")
                pg.click('#tabs button[data-tab="goalies"]')
                svs = [c.inner_text() for c in pg.locator("table tbody tr td:nth-child(3)").all()]
                vals = [float(v) for v in svs if v.strip().startswith(".")]
                if vals != sorted(vals, reverse=True):
                    fails.append(f"{name}: goalies not sorted by SV% {vals}")
                fails.extend(f"{name}: {m}" for m in check_standings(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_goalie_rows(pg, len(sample["slate"]["games"])))
                fails.extend(f"{name}: {m}" for m in check_goalie_reports(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_win_marker(pg))
                fails.extend(f"{name}: {m}" for m in check_team_places(pg, sample, "FLA", mob))
                fails.extend(f"{name}: {m}" for m in check_last_game(pg, sample, "FLA"))
                fails.extend(f"{name}: {m}" for m in check_box_table(pg, sample, "FLA"))
                fails.extend(f"{name}: {m}" for m in check_trend_columns(pg, sample, "FLA"))
                fails.extend(f"{name}: {m}" for m in check_update_number(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_jersey_numbers(pg, sample, "FLA"))
                fails.extend(f"{name}: {m}" for m in check_points_leaders(pg, sample, "FLA"))
                pg.click('#tabs button[data-tab="today"]')
                if pg.locator("main .due-final").count():
                    fails.append(f"{name}: a final-score note on an old data file")
                fails.extend(f"{name}: {m}" for m in check_lines_tab(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_lines_source(pg, sample["slate"]["games"][0]["projected"], "daily_faceoff"))
                fails.extend(f"{name}: {m}" for m in check_dfs_goalies(pg, len(sample["dfs"]["goalies"])))
                fails.extend(f"{name}: {m}" for m in check_my_pick(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_final_results(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_injuries_tab(pg, sample, mob))
                fails.extend(f"{name}: {m}" for m in check_model_tab(pg, sample))
                fails.extend(f"{name}: {m}" for m in check_model_why(pg, sample["model"]["learning"], "small"))
                pg.click('#tabs button[data-tab="today"]')
                tile = pg.locator(".tile").nth(2)
                if mob:
                    tile.tap()
                else:
                    tile.hover()
                pg.wait_for_timeout(80)
                box = pg.evaluate("(() => { const b = document.getElementById('tipbox'); const r = b.getBoundingClientRect(); return {shown: !b.hidden, text: b.textContent, left: r.left, right: r.right, vw: document.documentElement.clientWidth}; })()")
                if not box["shown"] or "gate" not in box["text"].lower():
                    fails.append(f"{name}: tile definition did not show ({box})")
                elif box["left"] < 0 or box["right"] > box["vw"]:
                    fails.append(f"{name}: definition box runs off the screen ({box})")
                if mob:
                    pg.locator("h1").tap()
                    pg.wait_for_timeout(50)
                    if pg.evaluate("!document.getElementById('tipbox').hidden"):
                        fails.append(f"{name}: definition stayed open after tapping elsewhere")
                pill = pg.locator("article.game .pill").first
                (pill.tap() if mob else pill.hover())
                try:   # wait for it rather than a fixed 60 ms (a busy machine missed it once, 2026-10-31)
                    pg.wait_for_function("!document.getElementById('tipbox').hidden", timeout=1500)
                except Exception:  # noqa: BLE001 - reported below
                    pass
                if pg.evaluate("document.getElementById('tipbox').hidden"):
                    fails.append(f"{name}: tag definition did not show")
                if not mob:
                    pg.locator("h1").hover()
                    pg.keyboard.press("Escape")
                    pg.click('#tabs button[data-tab="dfs"]')
                    pg.keyboard.press("Shift")           # a key press marks the next focus as keyboard focus
                    pg.locator("th.has-tip").first.focus()
                    pg.wait_for_timeout(50)
                    if pg.evaluate("document.getElementById('tipbox').hidden"):
                        fails.append(f"{name}: keyboard focus did not show the definition")
                    # a heading below the fold: focusing it scrolls the page, and the
                    # definition must stay open and sit on screen next to it
                    pg.evaluate("window.scrollTo(0, 0)")
                    pg.locator("th.has-tip").last.focus()
                    pg.wait_for_timeout(80)
                    box = pg.evaluate("(() => { const b = document.getElementById('tipbox'); const r = b.getBoundingClientRect(); return {hidden: b.hidden, top: r.top, bottom: r.bottom, vh: innerHeight, sy: scrollY}; })()")
                    if box["hidden"] or box["top"] < 0 or box["bottom"] > box["vh"]:
                        fails.append(f"{name}: definition lost after focus scrolled the page ({box})")
                pg.click('#tabs button[data-tab="myteams"]')
                links = pg.evaluate("[...document.querySelectorAll('main a.plink')].map(a => [a.getAttribute('href'), a.target, a.rel, a.childNodes[0].textContent])")
                want = sum(1 for grp in ("lines", "pairs") for ln in sample["lines"]["FLA"][grp] for p in ln["players"] if p.get("nhl_id"))
                lg = sample["gamescore"]["teams"]["FLA"]
                want += len(lg["skaters"]) + len(lg["goalies"])        # the last game's chart links each player once
                want += sum(1 for p in lg["skaters"] if (p.get("trend") or {}).get("drag"))   # 1.19.0: and the dragging summary
                outs = [p for p in lg.get("trend_others") or [] if p["trend"]["n"]]
                want += len(outs) + sum(1 for p in outs if p["trend"]["drag"])                 # 1.20.0: players not in the last game
                if len(links) != want or want < 15:
                    fails.append(f"{name}: {len(links)} player links on My Teams, expected {want}")
                bad = [l for l in links if not re.match(r"^https://www\.nhl\.com/player/\d{6,8}$", l[0] or "") or l[1] != "_blank" or "noopener" not in (l[2] or "")]
                if bad:
                    fails.append(f"{name}: bad player links {bad[:2]}")
                first = pg.locator("main a.plink:visible").first
                with ctx.expect_page() as info:
                    (first.tap() if mob else first.click())
                player_page = info.value
                player_page.wait_for_load_state()
                if not player_page.url.startswith("https://www.nhl.com/player/"):
                    fails.append(f"{name}: player name opened {player_page.url}")
                if not mob and player_page.evaluate("window.name") != "nhl-player":
                    fails.append(f"{name}: player page did not open in its own window")
                if not pg.url.endswith("index.html"):
                    fails.append(f"{name}: the app itself navigated away to {pg.url}")
                player_page.close()
                for t2, sel in (("goalies", "main table tbody a.plink"), ("dfs", "main table tbody a.plink"), ("today", "article.game a.plink")):
                    pg.click(f'#tabs button[data-tab="{t2}"]')
                    if pg.locator(sel).count() == 0:
                        fails.append(f"{name} {t2}: no player links")
                pg.click('#tabs button[data-tab="myteams"]')
                n_before = pg.evaluate("(JSON.parse(localStorage.getItem('nda:v1')||'{}').teams||[]).length")
                pg.click('button.chip[data-arg="TBL"]')
                pg.click('button.chip[data-arg="TBL"]')
                if pg.evaluate("(JSON.parse(localStorage.getItem('nda:v1')||'{}').teams||[]).length") != n_before:
                    fails.append(f"{name}: team chips stopped toggling")
                reload(pg)
                pg.wait_for_timeout(100)
                kept = pg.evaluate("(JSON.parse(localStorage.getItem('nda:v1')||'{}').teams||[])")
                if kept != ["FLA"]:
                    fails.append(f"{name}: My Teams not remembered ({kept})")
                if errs:
                    fails.append(f"{name} {url[:4]}: script errors {errs[:3]}")
                ctx.close()
        fails.extend(check_update_status(b, urls[0], urls[1], sample))
        fails.extend(check_sw_cache(b, urls[0]))
        fails.extend(check_install(b, urls[0], urls[1]))
        # a build note (here: the injury report fell back to Daily Faceoff) shows on
        # Today and Matchups, and Settings names the source actually used
        noted = os.path.join(tmp, "noted")
        shutil.copytree(site, noted)
        alt = json.loads(json.dumps(sample))
        alt["problems"] = ["ESPN's injury report could not be reached this run, so injuries come from "
                           "the injured lists on Daily Faceoff's team pages."]
        alt["sources"]["injuries"] = {"loaded": True, "source": "daily_faceoff", "sources": ["daily_faceoff"], "rows": 11}
        alt["standings"]["teams"][0]["clinch"] = "x"
        alt["dfs"]["goalies"] = list(reversed(alt["dfs"]["goalies"]))   # the app sorts, whatever the file order
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(alt) + ";\n")
        ctx = new_ctx(b, viewport={"width": 1280, "height": 900})
        pg = ctx.new_page()
        pg.goto("file://" + os.path.join(noted, "index.html"))
        for t in ("today", "matchups"):
            pg.click(f'#tabs button[data-tab="{t}"]')
            note = pg.locator("main .note.warn")
            if note.count() != 1 or "Daily Faceoff" not in note.inner_text():
                fails.append(f"build note missing on {t}")
        # two forwards level on points share the badge, marked tied
        tie = json.loads(json.dumps(alt))
        fwds = [p for x in tie["lines"]["FLA"]["lines"] for p in x["players"]]
        best = max(fwds, key=lambda p: p["last10"]["p"])
        other = next(p for p in fwds if p is not best)
        other["last10"]["p"] = best["last10"]["p"]
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(tie) + ";\n")
        reload(pg)
        pg.click('#tabs button[data-tab="myteams"]')
        added = not pg.locator('button.chip[data-arg="FLA"][aria-pressed="true"]').count()
        if added:
            pg.click('button.chip[data-arg="FLA"]')
        fails.extend(f"tied leaders: {m}" for m in check_points_leaders(pg, tie, "FLA"))
        if added:  # leave My Teams as the later checks expect it
            pg.click('button.chip[data-arg="FLA"]')
        # the market flag and the blend test (John, 2026-11-02)
        mkd = json.loads(json.dumps(alt))
        g_dis, g_agree = mkd["slate"]["games"][1], mkd["slate"]["games"][2]
        fav = g_dis["projected"]
        g_dis["market"] = ({"home_prob": 0.3787, "away_prob": 0.6213, "books": 6} if fav == g_dis["home"]
                           else {"home_prob": 0.6213, "away_prob": 0.3787, "books": 6})
        g_agree["market"] = ({"home_prob": 0.58, "away_prob": 0.42, "books": 5} if g_agree["projected"] == g_agree["home"]
                             else {"home_prob": 0.42, "away_prob": 0.58, "books": 5})
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(mkd) + ";\n")
        reload(pg)
        pg.click('#tabs button[data-tab="myteams"]')
        added = not pg.locator(f'button.chip[data-arg="{fav}"][aria-pressed="true"]').count()
        if added:
            pg.click(f'button.chip[data-arg="{fav}"]')
        fails.extend(f"market: {m}" for m in check_market_flag(pg, mkd, fav))
        if added:
            pg.click('#tabs button[data-tab="myteams"]')
            pg.click(f'button.chip[data-arg="{fav}"]')
        for st_name, mb in (("testing", {"games": 12, "mean_gain": 0.004, "t": -0.9}),
                            ("behind", {"games": 52, "mean_gain": -0.003, "t": 1.1}),
                            ("small", {"games": 61, "mean_gain": 0.004, "t": -1.4}),
                            ("passed", {"games": 64, "mean_gain": 0.011, "t": -2.3, "in_use": True, "adopted_utc": "2026-11-20 15:01"})):
            var = json.loads(json.dumps(mkd))
            var["model"]["market_blend"].update(mb)
            with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
                fh.write("window.NDA_DATA=" + json.dumps(var) + ";\n")
            reload(pg)
            fails.extend(f"blend: {m}" for m in check_blend_panel(pg, var["model"]["market_blend"], st_name))
        for comp in ({"games": 0}, {"games": 24, "since": "2026-12-29", "correct": 15, "previous_correct": 13, "log_loss": 0.6612,
                                    "previous_log_loss": 0.6704, "disagree": 6, "disagree_correct": 4}):
            var = json.loads(json.dumps(mkd))
            var["model"]["form_comparison"] = comp
            var["model"]["learning"]["form_model"] = "v2"
            with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
                fh.write("window.NDA_DATA=" + json.dumps(var) + ";\n")
            reload(pg)
            fails.extend(check_form_panel(pg, comp))
        var["results"]["season"]["strong"] = {"floor": 0.6, "games": 210, "correct": 149, "rest_games": 0, "rest_correct": 0}
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(var) + ";\n")
        reload(pg)
        fails.extend(check_strong_picks(pg, var["results"]["season"]["strong"]))
        # outline tags stay readable in every theme (John, 2026-11-02)
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(mkd) + ";\n")
        fails.extend(f"contrast: {m}" for m in check_pill_contrast(b, "file://" + os.path.join(noted, "index.html")))
        # who reported each starter and when (John, 2026-11-02)
        rep = json.loads(json.dumps(alt))
        g0 = rep["slate"]["games"][1]
        g0["away_side"]["goalie"].update(source="DFO_CONFIRMED", reported_by="Jordan McPherson",
                                         source_url="https://x.com/J_McPherson1126/status/2117283256357748768",
                                         reported_at=rep["date"] + "T15:51:50.102Z", report_strength="Confirmed")
        g0["home_side"]["goalie"].update(source="DFO_PROJECTED", reported_by="Charlie Roumeliotis", source_url=None,
                                         reported_at=rep["date"] + "T16:27:19.873Z", report_strength="Likely")
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(rep) + ";\n")
        reload(pg)
        fails.extend(f"reports: {m}" for m in check_goalie_reports(pg, rep))
        # a finished game on My Teams and Today (John, 2026-10-31)
        fin = json.loads(json.dumps(alt))
        g = next(x for x in fin["slate"]["games"] if x["away"] == "LAK" and x["home"] == "NJD")
        r = g["result"]
        lg = fin["gamescore"]["teams"]["NJD"]
        lg.update(date=fin["date"], opp="LAK", home=True, **{"for": r["home_score"], "against": r["away_score"]},
                  result="W" if r["winner"] == "NJD" else ("OTL" if r["last_period"] != "REG" else "L"),
                  last_period=r["last_period"], inputs="estimated", pending=True)
        for gk in lg.get("goalies") or []:
            gk.update(xga=None, gsax=None)
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(fin) + ";\n")
        reload(pg)
        pg.click('#tabs button[data-tab="myteams"]')
        added = not pg.locator('button.chip[data-arg="NJD"][aria-pressed="true"]').count()
        if added:
            pg.click('button.chip[data-arg="NJD"]')
        fails.extend(f"final game: {m}" for m in check_game_final(pg, fin, g, "NJD", "vs LAK"))
        # games that started after the build, or were under way at it, on today's date
        due = json.loads(json.dumps(alt))
        now = dt.datetime.now(dt.timezone.utc)
        due["date"] = now.astimezone(ZoneInfo("America/Chicago")).date().isoformat()
        due["generated_utc"] = (now - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        since = next(x for x in due["slate"]["games"] if x["home"] == "NJD")
        since.update(state="FUT", result=None, start_utc=(now - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        since.pop("result")
        live = next(x for x in due["slate"]["games"] if x["away"] == "CAR")
        live.update(state="LIVE", start_utc=(now - dt.timedelta(hours=3, minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(due) + ";\n")
        reload(pg)
        fails.extend(f"final due: {m}" for m in check_final_due(pg, since, live, "NJD"))
        if added:  # leave My Teams as the later checks expect it
            pg.click('#tabs button[data-tab="myteams"]')
            pg.click('button.chip[data-arg="NJD"]')
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(alt) + ";\n")
        reload(pg)
        top = alt["slate"]["games"][0]["projected"]
        for kind in ("cached", "shift_chart"):
            var = json.loads(json.dumps(alt))
            L = var["lines"][top]
            if kind == "cached":
                L["cached_utc"] = "2026-10-24T14:53:00Z"
            else:
                L.update(source="shift_chart", url=None, source_name="Last game (2026-10-22), NHL shift chart")
            with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
                fh.write("window.NDA_DATA=" + json.dumps(var) + ";\n")
            reload(pg)
            fails.extend(f"lines {kind}: {m}" for m in check_lines_source(pg, top, kind))
        for st_name, fw in (("behind", {"games": 120, "mean_gain": -0.0011, "t": 1.3, "passed": False}),
                            ("testing", {"games": 25, "mean_gain": 0.00093, "t": -0.8, "passed": False}),
                            ("passed", {"games": 260, "mean_gain": 0.004, "t": -2.4, "passed": True})):
            var = json.loads(json.dumps(alt))
            var["model"]["learning"]["forward"] = fw
            if st_name == "behind":            # 1.23.2: games the learning leaves out are named
                var["model"]["learning"]["left_out"] = {"games": 50, "from": "2026-12-17", "to": "2026-12-22"}
            with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
                fh.write("window.NDA_DATA=" + json.dumps(var) + ";\n")
            reload(pg)
            fails.extend(f"model {st_name}: {m}" for m in check_model_why(pg, var["model"]["learning"], st_name))
            named = "not counting 50 from Dec 17 to Dec 22" in pg.inner_text("main")
            if named != (st_name == "behind"):
                fails.append(f"model {st_name}: games left out of the learning {'named' if named else 'not named'}")
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(alt) + ";\n")
        reload(pg)
        pg.click('#tabs button[data-tab="settings"]')
        if "11 players from Daily Faceoff's injured lists" not in pg.inner_text("main"):
            fails.append("Settings does not name the injury source")
        fails.extend(check_logos(b, urls[0], sample))
        fails.extend(check_logos(b, urls[1], sample))
        fails.extend(f"file order reversed: {m}" for m in check_dfs_goalies(pg, len(alt["dfs"]["goalies"])))
        # a team in a division spot shows Top 3 on My Teams
        pg.click('#tabs button[data-tab="myteams"]')
        pg.click('button.chip[data-arg="TBL"]')
        fails.extend(check_team_places(pg, alt, "TBL", False))
        # a clinch mark gets its definition; a file without standings says so
        pg.click('#tabs button[data-tab="standings"]')
        clinch = pg.locator("main .pill.clinch")
        if clinch.count() != 1 or "playoff spot" not in (clinch.first.get_attribute("data-tip") or ""):
            fails.append("clinch mark missing or without its definition")
        alt.pop("standings")
        with open(os.path.join(noted, "data", "latest.js"), "w", encoding="utf-8") as fh:
            fh.write("window.NDA_DATA=" + json.dumps(alt) + ";\n")
        reload(pg)
        pg.click('#tabs button[data-tab="standings"]')
        if "not in this data file yet" not in pg.inner_text("main"):
            fails.append("missing standings not explained")
        pg.click('#tabs button[data-tab="myteams"]')
        if pg.locator("main .splaces").count() or pg.locator("main section.teamcard").count() != 1:
            fails.append("My Teams without standings: places shown or card missing")
        ctx.close()
        fails.extend(check_now_team(b, noted, sample))
        b.close()
    httpd.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    for f in fails:
        print("FAIL", f)
    print("ui smoke:", "ok" if not fails else f"{len(fails)} problems")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
