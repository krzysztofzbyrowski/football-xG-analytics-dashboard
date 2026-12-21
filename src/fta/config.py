import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
EXPORT_DIR = ROOT / "extension" / "data"
DB_PATH = DATA_DIR / "football.db"

BASE_URL = "https://www.football-data.co.uk/"

# Wskazniki wspolne dla pipeline'u i rozszerzenia (eksportowane do index.json).
# h/a = pole gospodarza/goscia w rekordzie meczu, count = wartosc calkowita (mozna liczyc prawdopodobienstwa linii).
METRICS = [
    {"key": "goals",    "label": "Gole",                 "h": "hg",   "a": "ag",   "count": True},
    {"key": "ht_goals", "label": "Gole do przerwy",      "h": "hthg", "a": "htag", "count": True},
    {"key": "xg",       "label": "xG",                   "h": "hxg",  "a": "axg",  "count": False},
    {"key": "shots",    "label": "Strzały",              "h": "hs",   "a": "as",   "count": True},
    {"key": "sot",      "label": "Strzały celne",        "h": "hst",  "a": "ast",  "count": True},
    {"key": "corners",  "label": "Rzuty rożne",          "h": "hc",   "a": "ac",   "count": True},
    {"key": "fouls",    "label": "Faule",                "h": "hf",   "a": "af",   "count": True},
    {"key": "yellow",   "label": "Żółte kartki",         "h": "hy",   "a": "ay",   "count": True},
    {"key": "red",      "label": "Czerwone kartki",      "h": "hr",   "a": "ar",   "count": True},
]


def season_id(today=None):
    """Identyfikator sezonu football-data, np. '2627' dla 2026/27 (sezon startuje w lipcu)."""
    today = today or dt.date.today()
    start = today.year if today.month >= 7 else today.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def previous_season_id(sid):
    a = int(sid[:2]) - 1
    return f"{a % 100:02d}{(a + 1) % 100:02d}"


def season_label(sid):
    return f"20{sid[:2]}/20{sid[2:]}"


def load_leagues():
    with open(CONFIG_DIR / "leagues.json", encoding="utf-8") as f:
        return json.load(f)["leagues"]
