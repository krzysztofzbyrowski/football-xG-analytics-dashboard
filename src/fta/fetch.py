"""Pobieranie plikow CSV z football-data.co.uk."""
import time
import urllib.error
import urllib.request

from .config import BASE_URL, RAW_DIR

USER_AGENT = "Mozilla/5.0 (compatible; football-analytics-pipeline/2.0)"


def http_get(url, retries=3):
    """Zwraca bajty odpowiedzi albo None dla 404. Po kilku nieudanych probach rzuca wyjatek."""
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last_err = e
        except Exception as e:  # siec, timeout
            last_err = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Nie udalo sie pobrac {url}: {last_err}")


def decode(data):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def fetch_text(path, cache_name):
    """Pobiera BASE_URL+path, zapisuje kopie w data/raw/<cache_name> i zwraca tekst (lub None dla 404)."""
    data = http_get(BASE_URL + path)
    if data is None:
        return None
    dest = RAW_DIR / cache_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return decode(data)
