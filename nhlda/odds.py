"""The sportsbook consensus from the NHL score feed. Standard library only: the build and
the game-day watch (which runs before the build's requirements are installed) share it."""
import datetime as dt


def _odds_to_prob(value, provider_format):
    """Implied probability (with the book's margin still in) from one price.
    American when the provider lists American odds, else decimal."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if provider_format == "american":
        if v == 0:
            return None
        return 100.0 / (v + 100.0) if v > 0 else -v / (-v + 100.0)
    return 1.0 / v if v > 1.0 else None


def _provider_format(value):
    """The NHL score feed mixes decimal books (1.83, 2.40) and American books
    (-125, +110). Anything with an absolute value of 100 or more, or a sign, is
    American; a positive number under 100 is decimal."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return "american" if abs(v) >= 100 or str(value).strip().startswith(("+", "-")) else "decimal"


def consensus(data, date, now=None, not_started=False):
    """Each team's moneyline from several sportsbooks, one probability per game. Per book the
    two implied probabilities are normalized to remove the margin; the consensus is the median
    across books. Keyed "AWY_vs_HOM": {"home_prob", "away_prob", "books", "captured_utc",
    "sources"}. None when the feed has no odds. The feed drops a game's odds when it starts."""
    names = {p.get("partnerId", p.get("providerId")): p.get("name")
             for p in data.get("oddsPartners") or [] if isinstance(p, dict)}
    out = {}
    captured = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d %H:%M")
    for g in data.get("games", []):
        if g.get("gameDate") and g["gameDate"] != date:
            continue
        if not_started and g.get("gameState") not in ("FUT", "PRE"):
            continue
        away, home = g.get("awayTeam") or {}, g.get("homeTeam") or {}
        a, h = (away.get("abbrev") or "").upper(), (home.get("abbrev") or "").upper()
        ao = {o.get("providerId"): o.get("value") for o in away.get("odds") or [] if isinstance(o, dict)}
        ho = {o.get("providerId"): o.get("value") for o in home.get("odds") or [] if isinstance(o, dict)}
        probs, books = [], []
        for pid in ho:
            if pid not in ao:
                continue
            fmt = _provider_format(ho[pid])
            ph, pa = _odds_to_prob(ho[pid], fmt), _odds_to_prob(ao[pid], fmt)
            if not ph or not pa or ph + pa <= 0:
                continue
            probs.append(ph / (ph + pa))
            books.append(names.get(pid) or str(pid))
        if not a or not h or not probs:
            continue
        probs.sort()
        mid = len(probs) // 2
        hp = probs[mid] if len(probs) % 2 else (probs[mid - 1] + probs[mid]) / 2.0
        out[f"{a}_vs_{h}"] = {"home_prob": round(hp, 4), "away_prob": round(1.0 - hp, 4),
                              "books": len(probs), "sources": books, "captured_utc": captured}
    return out or None
