# Football Analytics – statystyki sezonowe, nadchodzące mecze i tryb AI

Pipeline pobiera dane 38 lig z [football-data.co.uk](https://www.football-data.co.uk/): 22 ligi z pełnymi statystykami (w 17 z nich również xG) oraz 16 lig z wynikami i kursami. Na tej podstawie liczy statystyki i przewidywania, a wyniki pokazuje rozszerzenie Chrome.

## Struktura

| Ścieżka | Opis |
|---|---|
| `run_pipeline.py` / `run_pipeline.bat` | Uruchomienie całego procesu |
| `config/leagues.json` | Ligi: liczba drużyn, format sezonu (liga / podział na grupy / baraże) |
| `config/teams.json` | Rejestr drużyn i aliasy nazw (tworzony automatycznie, można edytować) |
| `src/fta/` | Kod: pobieranie, parsowanie, walidacja drużyn, model, eksport |
| `extension/` | Rozszerzenie Chrome (dashboard + tryb AI) |
| `extension/data/` | Dane wygenerowane przez pipeline (JSON) |
| `data/football.db` | SQLite z tabelami `matches` i `fixtures` – do własnych analiz |

## Uruchomienie

```
python run_pipeline.py
```

Wymagany jest Python 3.10+. Nie trzeba instalować dodatkowych bibliotek.

## Automatyczna aktualizacja (GitHub Actions)

Workflow `.github/workflows/update-data.yml` uruchamia pipeline codziennie o 06:30 i 17:30 (czas polski) na serwerach GitHuba. Jeśli pojawiły się nowe dane, zapisuje je w repozytorium. Rozszerzenie pobiera dane z `raw.githubusercontent.com`, a gdy GitHub jest niedostępny, korzysta z kopii w folderze `extension/data`.

Ręczne uruchomienie: zakładka **Actions** → **Aktualizacja danych** → **Run workflow**.

## Alerty o drużynach

Po każdym pobraniu lista drużyn w każdej lidze jest porównywana z `config/teams.json`. Alert w dashboardzie pojawia się, gdy:

- zaczyna się nowy sezon (pokazane są drużyny, które awansowały i spadły);
- w danych pojawia się nieznana nazwa drużyny (z podpowiedzią aliasu);
- drużyna nie ma meczów, choć pozostałe już je rozegrały;
- liczba drużyn różni się od oczekiwanej;
- ta sama drużyna występuje pod dwiema nazwami.

Aby połączyć dwie nazwy jednej drużyny, dopisz alias w `config/teams.json`:

```json
"E0": { "teams": { "Nott'm Forest": { "aliases": ["Nottingham Forest"], "display": "Nottingham Forest" } } }
```

## Model (tryb AI)

Oczekiwana wartość wskaźnika w meczu A–B łączy siłę „za” A u siebie z tym, ile B traci na wyjeździe, i odwrotnie. Średnie przy małej liczbie meczów są ściągane do średniej drużyny i ligi. Prawdopodobieństwa linii pochodzą z rozkładu Poissona albo ujemnego dwumianowego.

Backtest przewiduje każdy rozegrany mecz wyłącznie na podstawie meczów wcześniejszych. Dashboard pokazuje na tej podstawie, jak często typy o danej pewności faktycznie trafiały.
