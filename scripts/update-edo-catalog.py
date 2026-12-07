#!/usr/bin/env python3
"""Refresh the UI's emission-terms snapshot from official issue letters (Python 3.9+ and pdftotext)."""

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src/main/resources/web/series.json"
BASE = "https://www.obligacjeskarbowe.pl"
ISSUE_API = f"{BASE}/api/modules/treasury-bond-issue"
MONTH_NAMES = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
               "lipca", "sierpnia", "września", "października", "listopada", "grudnia")
# Exact, reviewed errata only; evidence and original PDFs are in fixtures/edo-catalog.
# Scope each correction to the issued series, official document URL and full clause.
ISSUE_TEXT_CORRECTIONS = {
    "EDO0728": (
        f"{BASE}/api/public/b3b255d2-3d45-43c4-9ebd-d28fc4eb29cb.pdf",
        "Obligacje są oferowane do sprzedaży w dniach od 1 do 30 31 lipca 2018 r.",
        "Obligacje są oferowane do sprzedaży w dniach od 1 do 31 lipca 2018 r.",
    ),
    "EDO0134": (
        f"{BASE}/api/public/7b85cc3f-c585-4b76-8491-636f8fa0475d.pdf",
        "W pierwszym okresie odsetkowym stopa procentowa wynos 6,90% w skali roku.",
        "W pierwszym okresie odsetkowym stopa procentowa wynosi 6,90% w skali roku.",
    ),
}


class CatalogRefreshError(RuntimeError):
    pass


def series_code(year, month):
    return f"EDO{month:02}{(year + 10) % 100:02}"


def download(url):
    request = Request(url, headers={"User-Agent": "EDO-Calculator-Catalog/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                return response.read()
        except OSError as error:
            retryable = not isinstance(error, HTTPError) or error.code == 429 or error.code >= 500
            if not retryable or attempt == 2:
                raise
            time.sleep(attempt + 1)


def emission_ids():
    # IDs are not always lower-case symbols (e.g. EDO0829 has id edo07829).
    # Include matured bonds so the historical control continues to work after maturity.
    result = {}
    for archive in ("false", "true"):
        url = f"{ISSUE_API}-filter-options?archive={archive}"
        try:
            payload = json.loads(download(url))
            if not isinstance(payload, dict) or not isinstance(payload.get("edo"), list):
                raise ValueError("EDO issue index missing")
            for entry in payload["edo"]:
                if (not isinstance(entry, dict)
                        or not isinstance(entry.get("name"), str)
                        or not re.fullmatch(r"EDO\d{4}", entry["name"])
                        or not isinstance(entry.get("id"), str)
                        or not re.fullmatch(r"edo\d+", entry["id"])):
                    raise ValueError("invalid EDO issue index entry")
                code, issue_id = entry["name"], entry["id"]
                if code in result and result[code] != issue_id:
                    raise ValueError(f"ambiguous issue id for {code}")
                result[code] = issue_id
        except (OSError, ValueError) as error:
            raise CatalogRefreshError(f"Cannot load official issue index: {error} ({url}). "
                                      "Existing snapshot left unchanged.") from error
    return result


def pdf_text(document):
    if not document.startswith(b"%PDF-"):
        raise ValueError("issue letter response is not a PDF")
    try:
        result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
                                input=document, capture_output=True, timeout=30, check=True)
    except FileNotFoundError as error:
        raise ValueError("pdftotext is required; install poppler-utils (Linux) or poppler (macOS)") from error
    except (subprocess.SubprocessError, OSError) as error:
        raise ValueError("cannot extract text from issue letter PDF") from error
    return result.stdout.decode("utf-8")


def parse_terms(text, year, month, source_url):
    """Read explicit terms from the issue letter, never from redemption examples."""
    code = series_code(year, month)
    text = re.sub(r"\s+", " ", text)
    issued = re.search(r"emituje emerytalne dziesięcioletnie oszczędnościowe obligacje skarbowe,"
                       r".{0,300}?o nazwie skróconej (EDO\d{4}), zwane dalej", text)
    if issued is None or issued.group(1) != code:
        raise ValueError("issue letter is not the requested series")

    correction = ISSUE_TEXT_CORRECTIONS.get(code)
    if correction is not None:
        expected_url, original, corrected = correction
        if source_url == expected_url and text.count(original) == 1:
            text = text.replace(original, corrected)

    sale_clause = "Obligacje są oferowane do sprzedaży w dniach od "
    sale = re.findall(re.escape(sale_clause) + r"(\d{1,2}) do (\d{1,2}) (\w+) (\d{4}) r\.", text)
    if len(sale) != 1 or text.count(sale_clause) != 1:
        raise ValueError("sale dates missing or ambiguous")
    first_day, last_day, month_name, sale_year = sale[0]
    if (month_name, sale_year) != (MONTH_NAMES[month - 1], str(year)):
        raise ValueError("sale dates do not match the requested month")
    # Read the actual range: EDO0230 and EDO0234 end on February 28 in leap years.
    start = date(year, month, int(first_day))
    end = date(year, month, int(last_day))
    if start > end:
        raise ValueError("sale dates are reversed")
    number = r"([0-9]+(?:[,.][0-9]+)?)\s*%"
    rates = re.findall(r"W pierwszym (?:rocznym )?okresie odsetkowym stopa procentowa wynosi "
                       + number + r" w skali roku", text)
    margins = re.findall(r"(?:w następnych rocznych okresach odsetkowych|"
                         r"Stopa procentowa od drugiego do dziesiątego okresu odsetkowego)"
                         r"[^%]{0,600}?stałą marżę w wysokości " + number, text)
    if len(rates) != 1 or len(margins) != 1:
        raise ValueError("explicit first-period rate or subsequent-period margin missing or ambiguous")
    values = [Decimal(value.replace(",", ".")) for value in (rates[0], margins[0])]
    if any(not value.is_finite() or not 0 <= value <= 1000 for value in values):
        raise ValueError("rate outside supported bounds")
    return dict(code=code, saleStart=start.isoformat(), saleEnd=end.isoformat(),
                firstPeriodRate=f"{values[0]:.2f}", margin=f"{values[1]:.2f}", sourceUrl=source_url)


def fetch_month(month, issue_id):
    year, month_number = month
    code = series_code(year, month_number)
    url = f"{ISSUE_API}-search?{urlencode({'issue_id': issue_id})}"
    try:
        if issue_id is None:
            raise ValueError("series missing from official issue index")
        metadata = json.loads(download(url))
        if not isinstance(metadata, dict) or metadata.get("name") != code:
            raise ValueError("issue metadata is not the requested series")
        path = metadata.get("file_url")
        if not isinstance(path, str) or not re.fullmatch(r"/api/public/[A-Za-z0-9-]+\.pdf", path):
            raise ValueError("official issue PDF URL missing or invalid")
        url = BASE + path
        text = pdf_text(download(url))
        return parse_terms(text, year, month_number, url), None
    except (OSError, ValueError) as error:
        return None, f"{code}: {error} ({url})"


def series_month(entry):
    return tuple(map(int, entry["saleStart"].split("-")[:2]))


def emission_months(previous, today, from_year, daily):
    current = (today.year, today.month)
    if daily:
        preceding = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        known = [series_month(entry) for entry in previous["series"] if series_month(entry) <= current]
        # Keep a previously verified historical issue as a control for older letter formats.
        months = {current, preceding, min(known) if known else preceding}
        if known:
            latest_year, latest_month = max(known)
            for index in range(latest_year * 12 + latest_month, today.year * 12 + today.month):
                year, month = divmod(index, 12)
                months.add((year, month + 1))
        return sorted(months)
    return [(year, month) for year in range(from_year, today.year + 1)
            for month in range(1, 13) if (year, month) <= current]


def terms(entry):
    return {key: value for key, value in entry.items() if key != "verifiedAt"}


def refresh_catalog(output, today, from_year=2017, daily=False, fetcher=None):
    previous = json.loads(output.read_text()) if output.exists() else {"series": []}
    months = emission_months(previous, today, from_year, daily)
    required = set(months) if daily else {
        (today.year, today.month), *(series_month(entry) for entry in previous["series"])
    }
    if fetcher is None:
        issue_ids = emission_ids()

        def fetcher(month):
            return fetch_month(month, issue_ids.get(series_code(*month)))

    series = {entry["code"]: entry for entry in previous["series"]}
    refreshed = 0
    failures = []
    required_failures = []
    changed = False
    with ThreadPoolExecutor(max_workers=2) as pool:
        for month, (entry, error) in zip(months, pool.map(fetcher, months)):
            if entry is not None:
                old = series.get(entry["code"])
                if old is None or terms(old) != terms(entry):
                    series[entry["code"]] = dict(entry, verifiedAt=today.isoformat())
                    changed = True
                refreshed += 1
            else:
                failures.append(error)
                print(error, file=sys.stderr, flush=True)
                if month in required:
                    required_failures.append(error)
    if required_failures or refreshed == 0:
        raise CatalogRefreshError(
            f"Catalog refresh failed ({len(required_failures)} required series unavailable). "
            "Existing snapshot left unchanged. See the series errors above."
        )
    if changed:
        catalog = dict(updatedAt=today.isoformat(),
                       series=sorted(series.values(), key=lambda item: item["saleStart"], reverse=True))
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
    print(f"Verified {refreshed} series; {len(failures)} unavailable; "
          f"catalog {'updated' if changed else 'unchanged'} ({len(series)} total).")
    return changed


def main():
    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-year", type=int, default=2017)
    parser.add_argument("--daily", action="store_true", help="Check current, previous and historical control series")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if not 2000 <= args.from_year <= today.year:
        parser.error("--from-year must be between 2000 and the current year")
    try:
        refresh_catalog(args.output, today, args.from_year, args.daily)
    except CatalogRefreshError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
