"""Rejestr drużyn (config/teams.json), aliasy nazw i wykrywanie zmian składu lig.

teams.json:
{
  "E0": {
    "season": "2026/2027",
    "teams": {"Arsenal": {"aliases": ["Arsenal FC"], "display": "Arsenal"}, ...},
    "previous_season": {"season": "...", "teams": [...]}
  }
}
Aliasy podpinają inne pisownie (zmiany nazw, inne źródła) pod jedną nazwę kanoniczną.
"display" (opcjonalnie) to nazwa pokazywana w dashboardzie, np. "Nottingham Forest" zamiast "Nott'm Forest".
"""
import datetime as dt
import difflib
import hashlib
import json

from .config import CONFIG_DIR, DATA_DIR

REGISTRY_PATH = CONFIG_DIR / "teams.json"
ALERT_STATE_PATH = DATA_DIR / "alerts_state.json"
SEASON_ALERT_DAYS = 21  # jak długo pokazywać alert o zmianie składu po starcie sezonu


def _load(path, default):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)


def load_registry():
    return _load(REGISTRY_PATH, {})


def save_registry(reg):
    _save(REGISTRY_PATH, reg)


def _norm(s):
    return s.lower().replace(".", "").replace("'", "").replace("-", " ").strip()


def similarity(a, b):
    na, nb = _norm(a), _norm(b)
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    # Skróty typu "Nott'm Forest" / "Nottingham Forest": te same słowa-początki
    wa, wb = na.split(), nb.split()
    if len(wa) == len(wb) and all(x.startswith(y[:3]) or y.startswith(x[:3]) for x, y in zip(wa, wb)):
        ratio = max(ratio, 0.8)
    return ratio


def best_match(name, candidates):
    best, score = None, 0.0
    for c in candidates:
        s = similarity(name, c)
        if s > score:
            best, score = c, s
    return best, score


def apply_aliases(entry, matches, fixtures):
    """Zamienia aliasy na nazwy kanoniczne (w miejscu)."""
    if not entry:
        return
    amap = {}
    for name, info in entry.get("teams", {}).items():
        for al in info.get("aliases", []):
            amap[al] = name
    if not amap:
        return
    for m in list(matches) + list(fixtures):
        m["h"] = amap.get(m["h"], m["h"])
        m["a"] = amap.get(m["a"], m["a"])


def _alert(league, level, kind, title, details="", suggestion="", key_extra=""):
    raw = f"{league['code']}|{kind}|{key_extra or title}"
    return {
        "id": hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12],
        "league": league["code"],
        "league_name": f"{league['country']} – {league['name']}",
        "level": level,  # info | warning | error
        "type": kind,
        "title": title,
        "details": details,
        "suggestion": suggestion,
    }


def _core_teams(matches, fixtures):
    """Drużyny ligi bez "gości" z baraży (np. drużyna z niższej ligi grająca 2 mecze barażowe)."""
    counts = {}
    for m in matches:
        counts[m["h"]] = counts.get(m["h"], 0) + 1
        counts[m["a"]] = counts.get(m["a"], 0) + 1
    fx = {m["h"] for m in fixtures} | {m["a"] for m in fixtures}
    if not counts:
        return fx, counts, 0
    median = sorted(counts.values())[len(counts) // 2]
    need = min(3, median)
    core = {t for t, c in counts.items() if c >= need}
    if median < 3:
        core |= fx
    else:
        core |= {t for t in fx if counts.get(t, 0) >= need or t not in counts}
    return core, counts, median


def validate_league(league, season, matches, fixtures, reg):
    """Porównuje drużyny w danych z rejestrem, aktualizuje rejestr i zwraca listę alertów."""
    code = league["code"]
    alerts = []
    core, counts, median = _core_teams(matches, fixtures)
    played_core = {t for t in core if counts.get(t)}
    entry = reg.get(code)

    if entry is None:
        reg[code] = {"season": season, "teams": {t: {"aliases": []} for t in sorted(core)}}
        entry = reg[code]
    elif entry.get("season") != season:
        prev = set(entry.get("teams", {}))
        new = sorted(core - prev)
        gone = sorted(prev - core)
        renames = []
        for n in new:
            cand, score = best_match(n, gone)
            if cand and score >= 0.75:
                renames.append((cand, n))
        lines = []
        if new:
            lines.append("Nowe drużyny (awans?): " + ", ".join(new))
        if gone:
            lines.append("Nie występują już (spadek?): " + ", ".join(gone))
        if lines:
            alerts.append(_alert(
                league, "info", "season_change",
                f"Nowy sezon {season}: zmiana składu ligi",
                "\n".join(lines),
                "Jeśli to tylko zmiana nazwy, dodaj starą nazwę jako alias w config/teams.json." if renames else "",
                key_extra=season))
        for old, newname in renames:
            alerts.append(_alert(
                league, "warning", "possible_rename",
                f"Możliwa zmiana nazwy: {old} → {newname}",
                "Ta sama drużyna może występować pod nową nazwą.",
                f'W config/teams.json → {code} → "{newname}" → aliases dopisz "{old}".',
                key_extra=f"{season}|{old}|{newname}"))
        old_teams = entry.get("teams", {})
        reg[code] = {
            "season": season,
            "teams": {t: old_teams.get(t, {"aliases": []}) for t in sorted(core)},
            "previous_season": {"season": entry.get("season"), "teams": sorted(prev)},
        }
        entry = reg[code]
    else:
        registered = set(entry.get("teams", {}))
        for name in sorted(core - registered):
            cand, score = best_match(name, registered - core)
            if cand and score >= 0.75:
                alerts.append(_alert(
                    league, "warning", "unknown_name",
                    f"Nieznana nazwa drużyny: {name}",
                    f"Prawdopodobnie to {cand} pod nową nazwą (podobieństwo {score:.0%}).",
                    f'W config/teams.json → {code} → "{cand}" → aliases dopisz "{name}".',
                    key_extra=name))
            else:
                alerts.append(_alert(
                    league, "info", "new_team",
                    f"Nowa drużyna w trakcie sezonu: {name}",
                    "Dodano ją do listy drużyn ligi.", key_extra=name))
            entry["teams"][name] = {"aliases": []}

    # Zarejestrowane drużyny bez meczów, gdy reszta ma ich już kilka
    if median >= 3:
        for t in sorted(set(entry["teams"]) - set(counts)):
            alerts.append(_alert(
                league, "warning", "no_matches",
                f"Brak meczów drużyny: {t}",
                f"Pozostałe drużyny mają po ok. {median} meczów, a ta żadnego. Źródło mogło zmienić jej nazwę.",
                "Sprawdź, czy drużyna nie występuje pod inną nazwą, i dopisz alias.", key_extra=t))

    # Liczba drużyn a oczekiwana
    expected = league.get("teams")
    if expected and median >= 3 and len(played_core) != expected:
        diff = expected - len(played_core)
        if diff > 0:
            title = f"Brakuje drużyn: oczekiwano {expected}, w danych {len(played_core)}"
        else:
            title = f"Za dużo drużyn: oczekiwano {expected}, w danych {len(played_core)}"
        alerts.append(_alert(
            league, "warning", "team_count", title,
            "Drużyny w danych: " + ", ".join(sorted(played_core)),
            "Jeśli liga zmieniła format, popraw 'teams' w config/leagues.json. "
            "Jeśli dwie nazwy oznaczają tę samą drużynę, dopisz alias.",
            key_extra=f"{season}|{len(played_core)}"))

    # Ta sama drużyna pod dwiema nazwami: podobne nazwy, nigdy nie grały ze sobą,
    # a okresy ich meczów się nie pokrywają (jedna nazwa "zastąpiła" drugą).
    span, opp = {}, {}
    for m in matches:
        for t, o in ((m["h"], m["a"]), (m["a"], m["h"])):
            lo, hi = span.get(t, (m["d"], m["d"]))
            span[t] = (min(lo, m["d"]), max(hi, m["d"]))
            opp.setdefault(t, set()).add(o)
    names = sorted(span)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if b in opp.get(a, ()):
                continue
            if span[a][1] < span[b][0] or span[b][1] < span[a][0]:
                if similarity(a, b) >= 0.6:
                    alerts.append(_alert(
                        league, "warning", "duplicate",
                        f"Możliwy duplikat: {a} / {b}",
                        "Podobne nazwy, nigdy nie grały ze sobą, a ich mecze nie pokrywają się w czasie.",
                        "Jeśli to ta sama drużyna, dopisz jedną nazwę jako alias drugiej w config/teams.json.",
                        key_extra=f"{a}|{b}"))
    return alerts


def merge_alert_state(current, today=None):
    """Zachowuje datę pierwszego wystąpienia alertu. Alerty o zmianie sezonu są pokazywane przez
    SEASON_ALERT_DAYS dni, pozostałe - dopóki problem występuje w danych."""
    today = (today or dt.date.today()).isoformat()
    state = _load(ALERT_STATE_PATH, {})
    new_state = {}
    for a in current:
        prev = state.get(a["id"])
        a["first_seen"] = prev["first_seen"] if prev else today
        new_state[a["id"]] = a
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=SEASON_ALERT_DAYS)).isoformat()
    for aid, a in state.items():
        if aid not in new_state and a["type"] in ("season_change", "possible_rename", "new_team") \
                and a["first_seen"] >= cutoff:
            new_state[aid] = a
    _save(ALERT_STATE_PATH, new_state)
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(new_state.values(), key=lambda a: (order.get(a["level"], 3), a["league"], a["title"]))
