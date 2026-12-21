# Football Analytics – plan przebudowy

Stan na: 2026-12-21

## 1. Analiza obecnego repozytorium

| Plik | Co robi | Problemy |
|---|---|---|
| `src/scraper/football_data_scraper.py` | Pobiera CSV z football-data.co.uk dla 8 lig | `SEASON_ID = "2526"` – **pobiera poprzedni sezon** (bieżący to `2627`); dla PL/SUI pobiera cały plik historyczny od 2012 r. |
| `src/scraper/xg_scraper.py` | Selenium + Understat, xG dla 5 lig | Ręczne mapowanie ~100 drużyn, które co sezon się dezaktualizuje; Understat ma tylko 6 lig |
| `src/database/data_loader.py` | Łączy CSV + xG do SQLite | Złączenie po dokładnej dacie i nazwie – mecze z inną datą/nazwą tracą xG bez ostrzeżenia; baza kasowana przy każdym uruchomieniu |
| `run_pipeline.bat` | Uruchamia 3 kroki | Brak obsługi błędów, zawsze pisze „SUCCESS” |
| `requirements.txt.txt`, `.gitignore.txt` | – | Podwójne rozszerzenia (Windows ukrywa `.txt`) – pip i git ich nie widzą |

Brak: terminarza nadchodzących meczów, konfiguracji formatu sezonu, wykrywania brakujących drużyn, dashboardu.

## 2. Co ustaliłem o źródłach danych

### football-data.co.uk (sezon 2026/27)
- **22 ligi „główne”** (pełne statystyki: strzały, celne, rożne, faule, kartki, sędzia, kursy):
  E0 E1 E2 E3 EC, SC0 SC1 SC2 SC3, D1 D2, I1 I2, SP1 SP2, F1 F2, N1, B1, P1, T1, G1.
- **Nowość: kolumny `HxG` / `AxG` (xG) są wypełnione w 17 z 22 lig** (brak tylko w EC, SC1, SC2, SC3).
  Do xG nie jest już potrzebne osobne źródło – odpada Understat, Selenium i mapowanie nazw dla xG.
- **16 lig „dodatkowych”** (`new/XXX.csv`: ARG AUT BRA CHN DNK FIN IRL JPN MEX NOR POL ROU RUS SWE SWZ USA)
  – tylko wynik + kursy, **bez strzałów i rożnych**.
- **Terminarze**: `fixtures.csv` (ligi główne) i `new_league_fixtures.csv` (dodatkowe) – mecze na najbliższe ~7 dni.
  To jest źródło „najbliższej kolejki” do dashboardu.

### flashscore.pl
- Strona jest renderowana JavaScriptem; statystyki przychodzą z wewnętrznego, niepublicznego API podpisywanego nagłówkiem.
- Regulamin Flashscore zabrania automatycznego pobierania danych, a ich API może się zmienić bez ostrzeżenia.
  Pipeline oparty na nim byłby kruchy i niezgodny z regulaminem.
- Alternatywy z legalnym API i szerokim zakresem danych (składy, posiadanie piłki, spalone, statystyki zawodników, kolejki):
  **API-Football** (api-sports.io; darmowy plan 100 zapytań/dzień, płatne od ~19 USD/mies.), **Sportmonks**, **football-data.org**.

## 3. Docelowa architektura

```
[Harmonogram: GitHub Actions codziennie 06:00]          (albo Harmonogram zadań Windows)
        │
        ▼
 pipeline (Python)
   1. fetch     – wszystkie ligi + terminarze z football-data.co.uk  (+ opcjonalnie API-Football)
   2. normalize – kanoniczne ID drużyn (teams.yaml), alias-y nazw ze wszystkich źródeł
   3. season    – leagues.yaml: liczba drużyn, kolejek, format (liga / podział / play-off)
   4. validate  – brakujące / nowe drużyny, niezmapowane nazwy, niekompletne ligi → alerty
   5. aggregate – średnie per drużyna: ogółem / dom / wyjazd, sezon i ostatnie N meczów
   6. predict   – model AI: prawdopodobieństwa zdarzeń dla nadchodzących meczów
   7. export    – data/*.json (małe pliki per liga) + SQLite (do własnych analiz)
        │
        ▼
 JSON-y opublikowane w repozytorium (GitHub Pages / raw)
        │
        ▼
 Rozszerzenie Chrome (panel boczny / nowa karta)
   • wybór ligi → najbliższa kolejka → mecz → porównanie statystyk w stylu Flashscore
   • tryb porównania: ogółem / gospodarz u siebie vs gość na wyjeździe
   • Tryb AI: wybór lig i wskaźników → lista meczów z prawdopodobieństwami
   • baner alertów (brakujące drużyny itd.)
```

### Format sezonu (`config/leagues.yaml`)
Dla każdej ligi: liczba drużyn, liczba kolejek fazy zasadniczej, typ formatu:
- `round_robin` – zwykła liga (np. E0, D1, I1, SP1, F1)
- `split` – podział na grupę mistrzowską/spadkową po N kolejkach (np. SC0 po 33, B1, G1, AUT, DNK, SWZ, ROU, POL jeśli wróci)
- `playoffs` – baraże po sezonie zasadniczym (np. E1–E3, B1, D2 baraż o awans)

Statystyki domyślnie z całego sezonu; po podziale można filtrować „tylko faza grupowa” i oznaczać mecze barażowe,
żeby nie mieszać ich ze średnimi sezonu zasadniczego.

### Wykrywanie zmian w składzie ligi
Po każdym pobraniu porównujemy listę drużyn w danych z `teams.yaml` dla tej ligi i sezonu:
- **nowa nazwa** (beniaminek albo inna pisownia) → próba dopasowania przybliżonego (np. „Nott'm Forest” ~ „Nottingham Forest”),
  przy dopasowaniu ≥ 90% alias dodaje się automatycznie, inaczej trafia do alertu;
- **drużyna z konfiguracji nie występuje** (spadła) → alert informacyjny;
- **liczba drużyn ≠ oczekiwana** → alert ostrzegawczy.
Kanały powiadomień (do wyboru): Telegram (bot, natychmiast na telefon), e-mail, GitHub Issue (automatycznie przy
GitHub Actions), baner w rozszerzeniu. Alert zawiera gotową propozycję wpisu do `teams.yaml` do zatwierdzenia jednym kliknięciem/komendą.

### Tryb AI
- Rdzeń: model statystyczny liczony w pipeline (bez kosztów, powtarzalny):
  dla wskaźnika X (gole, celne strzały, rożne, kartki, xG…) oczekiwana wartość meczu =
  f(śr. „za” gospodarza u siebie, śr. „przeciw” gościa na wyjeździe, i odwrotnie, ważone świeżością),
  rozkład Poissona / ujemny dwumianowy → P(> linia) dla linii, np. 8.5 / 9.5 / 10.5 celnych strzałów.
  Do tego trafność historyczna (backtest na rozegranych meczach), żeby było widać, którym przewidywaniom ufać.
- Opcjonalnie: komentarz słowny generowany przez Claude API dla wybranego meczu (wymaga Twojego klucza API, płatne za użycie).

## Postęp (2026-12-21)

- Decyzje: xG z football-data.co.uk ✔, wszystkie 38 lig ✔, alerty tylko jako baner w rozszerzeniu ✔, model statystyczny ✔. Miejsce działania automatyzacji (GitHub Actions czy komputer) – do potwierdzenia.
- Etapy 1–5 zrobione: pipeline (`run_pipeline.py`), `config/leagues.json`, `config/teams.json`, alerty, eksport JSON + SQLite, rozszerzenie `extension/` z trybem AI.
- Backtest sezonu 2026/27: typy z prawdopodobieństwem 70–80% trafiały w ok. 73–75%, 80–90% w ok. 81–85%.
- Do zrobienia: instalacja rozszerzenia (Ty), etap 6 – automatyzacja.

## 4. Etapy prac

| # | Etap | Wynik | Potrzebne od Ciebie |
|---|---|---|---|
| 0 | Decyzje (sekcja 5) | – | **tak** |
| 1 | Nowy pipeline: wszystkie ligi + terminarze, poprawka sezonu, naprawa nazw plików | `data/` z aktualnymi danymi | – |
| 2 | `leagues.yaml` + `teams.yaml` (wygenerowane z danych), walidator, alerty | raport alertów | konfiguracja kanału powiadomień |
| 3 | Agregacje + eksport JSON | `data/json/*.json` | – |
| 4 | Rozszerzenie Chrome – panel lig, kolejka, statystyki meczu, dom/wyjazd | folder `extension/` | instalacja w Chrome (instrukcja) |
| 5 | Tryb AI – model, wybór lig i wskaźników, backtest | zakładka AI | – |
| 6 | Automatyzacja (GitHub Actions lub Harmonogram zadań) | codzienne odświeżanie | instalacja Git, wypchnięcie repo |
| 7 | (opcjonalnie) dodatkowe źródło – API-Football | dodatkowe statystyki | klucz API |

## 5. Decyzje do podjęcia (rekomendacje)

1. **Źródło xG / dodatkowych danych** – rekomendacja: xG z football-data.co.uk (już tam jest), zamiast scrapowania Flashscore;
   jeśli potrzebujesz więcej danych → API-Football w etapie 7.
2. **Zakres lig** – rekomendacja: wszystkie 38 (22 z pełnymi statystykami + 16 z wynikami/kursami; w dashboardzie oznaczone).
3. **Kanał powiadomień** – rekomendacja: Telegram + baner w rozszerzeniu.
4. **Gdzie działa pipeline** – rekomendacja: GitHub Actions (działa bez włączonego komputera, dane hostowane za darmo).
5. **Tryb AI** – rekomendacja: model statystyczny + backtest; komentarz Claude jako opcja później.
