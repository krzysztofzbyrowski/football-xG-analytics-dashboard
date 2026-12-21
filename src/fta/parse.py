"""Zamiana CSV z football-data.co.uk na jednolite rekordy meczow."""
import csv
import datetime as dt
import io

# Pole w rekordzie -> kolumna w CSV lig glownych
MAIN_STATS = {
    "hg": "FTHG", "ag": "FTAG", "hthg": "HTHG", "htag": "HTAG",
    "hxg": "HxG", "axg": "AxG", "hs": "HS", "as": "AS", "hst": "HST", "ast": "AST",
    "hf": "HF", "af": "AF", "hc": "HC", "ac": "AC", "hy": "HY", "ay": "AY", "hr": "HR", "ar": "AR",
}
# Srednie kursy rynkowe (przedmeczowe)
MAIN_ODDS = {"o1": "AvgH", "ox": "AvgD", "o2": "AvgA", "oo25": "Avg>2.5", "ou25": "Avg<2.5"}
EXTRA_RESULT_ODDS = {"o1": "AvgCH", "ox": "AvgCD", "o2": "AvgCA"}
EXTRA_FIXTURE_ODDS = {"o1": "AvgH", "ox": "AvgD", "o2": "AvgA"}


def num(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f.is_integer() and "." not in s else f


def to_pl_time(date_s, time_s):
    """football-data podaje date dd/mm/yyyy i godzine czasu brytyjskiego.
    Wielka Brytania i Polska zmieniaja czas tego samego dnia, wiec czas PL = UK + 1h."""
    date_s = (date_s or "").strip()
    if not date_s:
        return None, None
    fmt = "%d/%m/%Y" if len(date_s.split("/")[-1]) == 4 else "%d/%m/%y"
    d = dt.datetime.strptime(date_s, fmt)
    t = (time_s or "").strip()
    if not t:
        return d.date().isoformat(), None
    hh, mm = t.split(":")[:2]
    full = d.replace(hour=int(hh), minute=int(mm)) + dt.timedelta(hours=1)
    return full.date().isoformat(), full.strftime("%H:%M")


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def _pick(row, mapping):
    out = {}
    for key, col in mapping.items():
        v = num(row.get(col))
        if v is not None:
            out[key] = v
    return out


def _base(row, home_col, away_col):
    d, t = to_pl_time(row.get("Date"), row.get("Time"))
    home = (row.get(home_col) or "").strip()
    away = (row.get(away_col) or "").strip()
    if not d or not home or not away:
        return None
    return {"d": d, "t": t, "h": home, "a": away}


def parse_main_results(text):
    matches = []
    for row in _rows(text):
        m = _base(row, "HomeTeam", "AwayTeam")
        if not m or num(row.get("FTHG")) is None:
            continue
        m.update(_pick(row, MAIN_STATS))
        if (row.get("Referee") or "").strip():
            m["ref"] = row["Referee"].strip()
        m.update(_pick(row, MAIN_ODDS))
        matches.append(m)
    return sorted(matches, key=lambda m: (m["d"], m["t"] or ""))


def parse_main_fixtures(text):
    """Zwraca {kod_ligi: [mecze]} z fixtures.csv."""
    out = {}
    for row in _rows(text):
        code = (row.get("Div") or "").strip()
        m = _base(row, "HomeTeam", "AwayTeam")
        if not code or not m:
            continue
        if (row.get("Referee") or "").strip():
            m["ref"] = row["Referee"].strip()
        m.update(_pick(row, MAIN_ODDS))
        out.setdefault(code, []).append(m)
    return out


def parse_extra_results(text):
    """Pliki new/XXX.csv zawieraja cala historie. Zwraca (etykieta_sezonu, (kraj, liga), mecze biezacego sezonu).
    Biezacy sezon = ten, ktorego ostatni mecz jest najpozniejszy (dziala dla sezonow 2026 i 2026/2027)."""
    by_season = {}
    ident = None
    for row in _rows(text):
        m = _base(row, "Home", "Away")
        if not m or num(row.get("HG")) is None:
            continue
        ident = ((row.get("Country") or "").strip(), (row.get("League") or "").strip())
        m["hg"] = num(row.get("HG"))
        m["ag"] = num(row.get("AG"))
        m.update(_pick(row, EXTRA_RESULT_ODDS))
        by_season.setdefault((row.get("Season") or "").strip(), []).append(m)
    if not by_season:
        return None, ident, []
    season = max(by_season, key=lambda s: max(m["d"] for m in by_season[s]))
    matches = sorted(by_season[season], key=lambda m: (m["d"], m["t"] or ""))
    return season, ident, matches


def parse_extra_fixtures(text):
    """Zwraca {(kraj, liga): [mecze]} z new_league_fixtures.csv."""
    out = {}
    for row in _rows(text):
        m = _base(row, "Home", "Away")
        if not m:
            continue
        m.update(_pick(row, EXTRA_FIXTURE_ODDS))
        key = ((row.get("Country") or "").strip(), (row.get("League") or "").strip())
        out.setdefault(key, []).append(m)
    return out
