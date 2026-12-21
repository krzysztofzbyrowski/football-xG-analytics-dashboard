"""Glowny przebieg: pobranie -> normalizacja -> walidacja druzyn -> fazy sezonu -> model -> eksport."""
import datetime as dt
import json
import sqlite3
import sys

from . import fetch, parse, teams, model
from .config import (DB_PATH, EXPORT_DIR, METRICS, load_leagues, previous_season_id, season_id,
                     season_label)


def log(msg):
    print(msg, flush=True)


def assign_phases(league, matches):
    """Oznacza mecze: R = faza zasadnicza, S = po podziale na grupy, P = baraze/dodatkowe mecze.
    Mecz jest poza faza zasadnicza, gdy ktorakolwiek druzyna rozegrala juz regular_rounds meczow."""
    fmt = league.get("format", {})
    rounds = fmt.get("regular_rounds")
    if not rounds:
        return
    played = {}
    for m in matches:
        nh = played.get(m["h"], 0) + 1
        na = played.get(m["a"], 0) + 1
        played[m["h"]], played[m["a"]] = nh, na
        if max(nh, na) <= rounds:
            m["p"] = "R"
        else:
            m["p"] = "S" if fmt.get("type") == "split" else "P"


def load_main(leagues, sid, errors):
    """Ligi glowne: pliki mmz4281/<sezon>/<kod>.csv + fixtures.csv."""
    data = {}
    for lg in leagues:
        used_sid = sid
        text = fetch.fetch_text(f"mmz4281/{sid}/{lg['code']}.csv", f"{sid}/{lg['code']}.csv")
        if text is None:
            # Na przelomie sezonow nowy plik moze jeszcze nie istniec
            prev = previous_season_id(sid)
            text = fetch.fetch_text(f"mmz4281/{prev}/{lg['code']}.csv", f"{prev}/{lg['code']}.csv")
            if text is None:
                errors.append(f"{lg['code']}: brak pliku dla sezonu {sid} i {prev}")
                continue
            used_sid = prev
        data[lg["code"]] = {"season": season_label(used_sid),
                            "matches": parse.parse_main_results(text), "fixtures": []}
    fx_text = fetch.fetch_text("fixtures.csv", "fixtures.csv")
    if fx_text:
        for code, fx in parse.parse_main_fixtures(fx_text).items():
            if code in data:
                data[code]["fixtures"] = fx
    else:
        errors.append("Brak pliku fixtures.csv")
    return data


def load_extra(leagues, errors):
    """Ligi dodatkowe: new/<KOD>.csv (cala historia) + new_league_fixtures.csv."""
    data, ident_to_code = {}, {}
    for lg in leagues:
        text = fetch.fetch_text(f"new/{lg['code']}.csv", f"new/{lg['code']}.csv")
        if text is None:
            errors.append(f"{lg['code']}: brak pliku new/{lg['code']}.csv")
            continue
        season, ident, matches = parse.parse_extra_results(text)
        if ident:
            ident_to_code[ident] = lg["code"]
        data[lg["code"]] = {"season": season, "matches": matches, "fixtures": []}
    fx_text = fetch.fetch_text("new_league_fixtures.csv", "new_league_fixtures.csv")
    if fx_text:
        for ident, fx in parse.parse_extra_fixtures(fx_text).items():
            code = ident_to_code.get(ident)
            if code:
                data[code]["fixtures"] = fx
            else:
                errors.append(f"Terminarz dla nieznanej ligi: {ident[0]} / {ident[1]}")
    return data


def write_sqlite(all_data, leagues_by_code):
    cols = ["league", "season", "d", "t", "h", "a", "p"] + sorted(
        {f for mt in METRICS for f in (mt["h"], mt["a"])}) + ["ref", "o1", "ox", "o2", "oo25", "ou25"]
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute("DROP TABLE IF EXISTS matches")
        con.execute("DROP TABLE IF EXISTS fixtures")
        coldef = ", ".join(f'"{c}"' for c in cols)
        con.execute(f"CREATE TABLE matches ({coldef})")
        con.execute(f"CREATE TABLE fixtures ({coldef})")
        q = ", ".join("?" for _ in cols)
        for code, d in all_data.items():
            for table, rows in (("matches", d["matches"]), ("fixtures", d["fixtures"])):
                con.executemany(
                    f"INSERT INTO {table} VALUES ({q})",
                    [[code, d["season"]] + [r.get(c) for c in cols[2:]] for r in rows])
        con.commit()
    finally:
        con.close()


def run():
    today = dt.date.today()
    sid = season_id(today)
    leagues = load_leagues()
    by_code = {lg["code"]: lg for lg in leagues}
    errors = []

    log(f"[1/5] Pobieranie danych (sezon {season_label(sid)})...")
    all_data = {}
    all_data.update(load_main([l for l in leagues if l["source"] == "main"], sid, errors))
    all_data.update(load_extra([l for l in leagues if l["source"] == "extra"], errors))

    log("[2/5] Nazwy druzyn i wykrywanie zmian w ligach...")
    reg = teams.load_registry()
    alerts = []
    for code, d in all_data.items():
        lg = by_code[code]
        teams.apply_aliases(reg.get(code), d["matches"], d["fixtures"])
        played = {(m["d"], m["h"], m["a"]) for m in d["matches"]}
        d["fixtures"] = [f for f in d["fixtures"]
                         if (f["d"], f["h"], f["a"]) not in played and f["d"] >= today.isoformat()]
        d["fixtures"].sort(key=lambda f: (f["d"], f["t"] or ""))
        alerts += teams.validate_league(lg, d["season"], d["matches"], d["fixtures"], reg)
    teams.save_registry(reg)
    for e in errors:
        alerts.append({"id": f"err{abs(hash(e)) % 10**8}", "league": "", "league_name": "Pobieranie danych",
                       "level": "error", "type": "fetch_error", "title": e, "details": "", "suggestion": ""})
    alerts = teams.merge_alert_state(alerts, today)

    log("[3/5] Fazy sezonu...")
    for code, d in all_data.items():
        assign_phases(by_code[code], d["matches"])

    log("[4/5] Model predykcji i backtest...")
    backtests = []
    for code, d in all_data.items():
        preds, bt = model.run_league(d["matches"], d["fixtures"])
        for f, p in zip(d["fixtures"], preds):
            if p:
                f["pred"] = p
        d["backtest"] = bt
        backtests.append(bt)

    log("[5/5] Eksport JSON i SQLite...")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    summaries = []
    for lg in leagues:
        d = all_data.get(lg["code"])
        if not d:
            continue
        has_stats = any("hst" in m for m in d["matches"])
        has_xg = any("hxg" in m for m in d["matches"])
        played_teams = sorted({m["h"] for m in d["matches"]} | {m["a"] for m in d["matches"]}
                              | {m["h"] for m in d["fixtures"]} | {m["a"] for m in d["fixtures"]})
        display = {t: info.get("display", t) for t, info in reg.get(lg["code"], {}).get("teams", {}).items()
                   if info.get("display") and info.get("display") != t}
        payload = {
            "code": lg["code"], "country": lg["country"], "name": lg["name"], "tier": lg["tier"],
            "season": d["season"], "format": lg["format"], "has_stats": has_stats, "has_xg": has_xg,
            "teams": played_teams, "display": display,
            "matches": d["matches"], "fixtures": d["fixtures"], "backtest": d["backtest"],
        }
        with open(EXPORT_DIR / f"league_{lg['code']}.json", "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        summaries.append({
            "code": lg["code"], "country": lg["country"], "name": lg["name"], "tier": lg["tier"],
            "source": lg["source"], "season": d["season"], "format": lg["format"],
            "has_stats": has_stats, "has_xg": has_xg, "teams": len(played_teams),
            "matches": len(d["matches"]), "fixtures": len(d["fixtures"]),
            "next_date": d["fixtures"][0]["d"] if d["fixtures"] else None,
            "last_date": d["matches"][-1]["d"] if d["matches"] else None,
        })
    index = {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "season": season_label(sid),
        "metrics": METRICS,
        "bins": model.BINS[:-1],
        "leagues": summaries,
        "alerts": alerts,
        "backtest_all": model.merge_backtests(backtests),
    }
    with open(EXPORT_DIR / "index.json", "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    write_sqlite(all_data, by_code)

    n_m = sum(len(d["matches"]) for d in all_data.values())
    n_f = sum(len(d["fixtures"]) for d in all_data.values())
    log("-" * 60)
    log(f"Ligi: {len(all_data)}/{len(leagues)} | mecze: {n_m} | nadchodzace: {n_f} | alerty: {len(alerts)}")
    for a in alerts:
        log(f"  [{a['level'].upper()}] {a['league']}: {a['title']}")
    log(f"Dane dla rozszerzenia: {EXPORT_DIR}")
    if not all_data:
        log("BLAD: nie pobrano zadnych danych.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
