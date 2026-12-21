"""Tryb AI: model oczekiwanych wartosci wskaznikow i prawdopodobienstw linii (over/under) + backtest.

Dla meczu A (dom) - B (wyjazd) i wskaznika X:
  oczekiwane X gospodarza = (sila "za" A u siebie) x (slabosc "przeciw" B na wyjezdzie) / srednia ligi
  oczekiwane X goscia     = (sila "za" B na wyjezdzie) x (slabosc "przeciw" A u siebie) / srednia ligi
Srednie druzyn sa "sciagane" do srednich (najpierw druzyny, potem ligi), gdy probka jest mala.
Rozklad: Poisson albo ujemny dwumianowy (gdy dane maja wieksza wariancje niz srednia).
Backtest przechodzi mecze chronologicznie i przewiduje kazdy wylacznie na podstawie wczesniejszych meczow.
"""
import math

from .config import METRICS

# Sila "sciagania" srednich (dobrana backtestem na sezonie 2026/27: wieksze wartosci = mniejszy blad).
K_VENUE = 12.0     # srednia u siebie/na wyjezdzie -> srednia ogolna druzyny
K_TEAM = 25.0      # srednia druzyny -> srednia ligi
MIN_LEAGUE_MATCHES = 12
MIN_TEAM_MATCHES_PRED = 3
MIN_TEAM_MATCHES_BACKTEST = 5
BINS = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0001]


class MetricState:
    """Biezace sumy dla jednego wskaznika w jednej lidze (aktualizowane mecz po meczu)."""

    def __init__(self):
        self.team = {}  # team -> {"H": [for, against, n], "A": [...]}
        self.n = 0
        self.home_sum = 0.0
        self.away_sum = 0.0
        self.tot = [0.0, 0.0]   # suma, suma kwadratow sum meczowych
        self.side = [0.0, 0.0, 0]  # suma, suma kwadratow, liczba wartosci pojedynczej druzyny

    def _t(self, team):
        return self.team.setdefault(team, {"H": [0.0, 0.0, 0], "A": [0.0, 0.0, 0]})

    def update(self, home, away, hv, av):
        th, ta = self._t(home)["H"], self._t(away)["A"]
        th[0] += hv; th[1] += av; th[2] += 1
        ta[0] += av; ta[1] += hv; ta[2] += 1
        self.n += 1
        self.home_sum += hv
        self.away_sum += av
        t = hv + av
        self.tot[0] += t; self.tot[1] += t * t
        self.side[0] += hv + av; self.side[1] += hv * hv + av * av; self.side[2] += 2

    def team_n(self, team):
        t = self.team.get(team)
        return 0 if not t else t["H"][2] + t["A"][2]

    def dispersion(self):
        """Stosunek wariancji do sredniej (1 = Poisson) dla sumy meczowej i dla pojedynczej druzyny."""
        def ratio(s, sq, n):
            if n < 10 or s <= 0:
                return 1.0
            mean = s / n
            var = sq / n - mean * mean
            return max(1.0, min(3.0, var / mean))
        return ratio(self.tot[0], self.tot[1], self.n), ratio(self.side[0], self.side[1], self.side[2])

    def expected(self, home, away):
        if self.n < MIN_LEAGUE_MATCHES:
            return None
        lh = self.home_sum / self.n
        la = self.away_sum / self.n
        lall = (lh + la) / 2
        th, ta = self.team.get(home), self.team.get(away)
        if not th or not ta:
            return None

        def overall(t, idx):  # idx 0 = za, 1 = przeciw
            s = t["H"][idx] + t["A"][idx]
            n = t["H"][2] + t["A"][2]
            return (s + K_TEAM * lall) / (n + K_TEAM)

        def venue(t, v, idx, factor):
            s, n = t[v][idx], t[v][2]
            prior = overall(t, idx) * factor
            return (s + K_VENUE * prior) / (n + K_VENUE)

        fh = lh / lall if lall > 0 else 1.0
        fa = la / lall if lall > 0 else 1.0
        h_for = venue(th, "H", 0, fh)       # A strzela u siebie
        a_against = venue(ta, "A", 1, fh)   # B traci na wyjezdzie
        a_for = venue(ta, "A", 0, fa)       # B strzela na wyjezdzie
        h_against = venue(th, "H", 1, fa)   # A traci u siebie
        lam_h = h_for * a_against / lh if lh > 0 else (h_for + a_against) / 2
        lam_a = a_for * h_against / la if la > 0 else (a_for + h_against) / 2
        return lam_h, lam_a, lh + la


def _cdf(lam, ratio, kmax):
    """Lista P(X<=k) dla k=0..kmax; Poisson (ratio~1) albo ujemny dwumianowy o wariancji lam*ratio."""
    lam = max(lam, 1e-6)
    out = []
    if ratio <= 1.05:
        p = math.exp(-lam)
        c = 0.0
        for k in range(kmax + 1):
            c += p
            out.append(min(c, 1.0))
            p = p * lam / (k + 1)
        return out
    r = lam / (ratio - 1.0)          # parametr "liczby sukcesow"
    q = 1.0 / ratio                  # prawdopodobienstwo sukcesu
    p = math.exp(r * math.log(q))    # P(X=0)
    c = 0.0
    for k in range(kmax + 1):
        c += p
        out.append(min(c, 1.0))
        p = p * (k + r) / (k + 1) * (1 - q)
    return out


def lines_for(lam, ratio, base=None):
    """Linie x.5 wokol wartosci oczekiwanej: [linia, P(powyzej)] albo [linia, P(powyzej), P(powyzej) dla
    przecietnego meczu ligi] gdy podano base (srednia ligi) - pozwala odroznic typy wyjatkowe od banalnych."""
    centre = int(round(lam))
    lines = [centre + d - 0.5 for d in range(-2, 4)]
    lines = [l for l in lines if l > 0]
    kmax = int(max(lines)) + 1
    cdf = _cdf(lam, ratio, kmax)
    if base is None:
        return [[l, round(1.0 - cdf[int(l)], 4)] for l in lines]
    bcdf = _cdf(base, ratio, kmax)
    return [[l, round(1.0 - cdf[int(l)], 4), round(1.0 - bcdf[int(l)], 4)] for l in lines]


def goal_markets(lh, la):
    """1X2 i obie strzela (BTTS) z niezaleznych rozkladow Poissona."""
    ph = [math.exp(-lh) * lh ** k / math.factorial(k) for k in range(11)]
    pa = [math.exp(-la) * la ** k / math.factorial(k) for k in range(11)]
    w = d = l = 0.0
    for i in range(11):
        for j in range(11):
            p = ph[i] * pa[j]
            if i > j:
                w += p
            elif i == j:
                d += p
            else:
                l += p
    btts = (1 - ph[0]) * (1 - pa[0])
    return {"1": round(w, 4), "X": round(d, 4), "2": round(l, 4), "btts": round(btts, 4)}


def _metric_values(m, metric):
    hv, av = m.get(metric["h"]), m.get(metric["a"])
    if hv is None or av is None:
        return None
    return hv, av


def predict_one(state, metric, home, away):
    exp = state.expected(home, away)
    if exp is None:
        return None
    lam_h, lam_a, _ = exp
    lh, la = state.home_sum / state.n, state.away_sum / state.n
    out = {
        "exp": {"total": round(lam_h + lam_a, 2), "home": round(lam_h, 2), "away": round(lam_a, 2)},
        "avg": {"total": round(lh + la, 2), "home": round(lh, 2), "away": round(la, 2)},
        "n": [state.team_n(home), state.team_n(away)],
    }
    if metric["count"]:
        r_tot, r_side = state.dispersion()
        out["lines"] = {
            "total": lines_for(lam_h + lam_a, r_tot, lh + la),
            "home": lines_for(lam_h, r_side, lh),
            "away": lines_for(lam_a, r_side, la),
        }
        if metric["key"] == "goals":
            out["markets"] = goal_markets(lam_h, lam_a)
    return out


def run_league(matches, fixtures):
    """Zwraca (predykcje dla terminarza, wyniki backtestu) dla jednej ligi."""
    states = {mt["key"]: MetricState() for mt in METRICS}
    bt = {mt["key"]: {t: _bt_empty() for t in ("total", "home", "away")} for mt in METRICS}

    for m in matches:  # chronologicznie
        for mt in METRICS:
            vals = _metric_values(m, mt)
            if vals is None:
                continue
            st = states[mt["key"]]
            hv, av = vals
            if (st.team_n(m["h"]) >= MIN_TEAM_MATCHES_BACKTEST and st.team_n(m["a"]) >= MIN_TEAM_MATCHES_BACKTEST):
                exp = st.expected(m["h"], m["a"])
                if exp:
                    lam_h, lam_a, base = exp
                    r_tot, r_side = st.dispersion()
                    _bt_add(bt[mt["key"]]["total"], lam_h + lam_a, base, hv + av, r_tot, mt["count"])
                    _bt_add(bt[mt["key"]]["home"], lam_h, st.home_sum / st.n, hv, r_side, mt["count"])
                    _bt_add(bt[mt["key"]]["away"], lam_a, st.away_sum / st.n, av, r_side, mt["count"])
            st.update(m["h"], m["a"], hv, av)

    preds = []
    for f in fixtures:
        p = {}
        for mt in METRICS:
            st = states[mt["key"]]
            if st.n == 0:
                continue
            if st.team_n(f["h"]) < MIN_TEAM_MATCHES_PRED or st.team_n(f["a"]) < MIN_TEAM_MATCHES_PRED:
                continue
            r = predict_one(st, mt, f["h"], f["a"])
            if r:
                p[mt["key"]] = r
        preds.append(p)

    backtest = {}
    for key, targets in bt.items():
        res = {t: _bt_summary(v) for t, v in targets.items() if v["n"]}
        if res:
            backtest[key] = res
    return preds, backtest


def _bt_empty():
    return {"n": 0, "ae": 0.0, "ae_base": 0.0, "brier": 0.0, "nl": 0,
            "bins": [[0, 0] for _ in range(len(BINS) - 1)]}


def _bt_add(acc, lam, base, actual, ratio, is_count):
    acc["n"] += 1
    acc["ae"] += abs(lam - actual)
    acc["ae_base"] += abs(base - actual)
    if not is_count:
        return
    for line, p_over in lines_for(lam, ratio):
        over = 1.0 if actual > line else 0.0
        acc["brier"] += (p_over - over) ** 2
        acc["nl"] += 1
        conf = max(p_over, 1 - p_over)
        hit = (p_over >= 0.5) == (over == 1.0)
        for i in range(len(BINS) - 1):
            if BINS[i] <= conf < BINS[i + 1]:
                acc["bins"][i][0] += 1
                acc["bins"][i][1] += 1 if hit else 0
                break


def _bt_summary(acc):
    n = acc["n"]
    out = {"n": n, "mae": round(acc["ae"] / n, 3), "mae_base": round(acc["ae_base"] / n, 3)}
    if acc["nl"]:
        out["brier"] = round(acc["brier"] / acc["nl"], 4)
        out["bins"] = acc["bins"]
    return out


def merge_backtests(per_league):
    """Laczy wyniki backtestu wszystkich lig (do pokazania ogolnej skutecznosci)."""
    total = {}
    for bt in per_league:
        for key, targets in bt.items():
            for t, s in targets.items():
                a = total.setdefault(key, {}).setdefault(t, {"n": 0, "ae": 0.0, "ae_base": 0.0, "bins": None, "bw": 0.0, "bn": 0})
                a["n"] += s["n"]
                a["ae"] += s["mae"] * s["n"]
                a["ae_base"] += s["mae_base"] * s["n"]
                if "bins" in s:
                    if a["bins"] is None:
                        a["bins"] = [[0, 0] for _ in s["bins"]]
                    for i, (n, h) in enumerate(s["bins"]):
                        a["bins"][i][0] += n
                        a["bins"][i][1] += h
                    nl = sum(b[0] for b in s["bins"])
                    a["bw"] += s["brier"] * nl
                    a["bn"] += nl
    out = {}
    for key, targets in total.items():
        out[key] = {}
        for t, a in targets.items():
            r = {"n": a["n"], "mae": round(a["ae"] / a["n"], 3), "mae_base": round(a["ae_base"] / a["n"], 3)}
            if a["bins"]:
                r["bins"] = a["bins"]
                r["brier"] = round(a["bw"] / a["bn"], 4)
            out[key][t] = r
    return out
