@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================
echo   FOOTBALL ANALYTICS - aktualizacja danych
echo ========================================================
python run_pipeline.py
if errorlevel 1 (
  echo.
  echo [BLAD] Pipeline zakonczyl sie bledem - sprawdz komunikaty powyzej.
) else (
  echo.
  echo [OK] Dane zaktualizowane. Odswiez karte dashboardu w Chrome.
)
timeout /t 15
