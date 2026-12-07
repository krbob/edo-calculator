import calendar
import importlib.util
import json
import subprocess
from io import BytesIO
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location("catalog", Path(__file__).with_name("update-edo-catalog.py"))
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


FIXTURES = Path(__file__).with_name("fixtures") / "edo-catalog"


def metadata(code):
    return json.loads((FIXTURES / f"{code.lower()}.json").read_text())


def source_url(code):
    return catalog.BASE + metadata(code)["file_url"]


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.letters = {code: catalog.pdf_text((FIXTURES / f"{code.lower()}.pdf").read_bytes())
                       for code in ("EDO0127", "EDO1136", "EDO1236", "EDO0728",
                                    "EDO0230", "EDO0234", "EDO0134")}

    def test_real_issue_letters_cover_all_three_series_from_failed_ci(self):
        for year, month, rate, margin in [(2017, 1, "2.70", "1.50"),
                                          (2026, 11, "5.35", "2.00"),
                                          (2026, 12, "5.35", "2.00")]:
            code = catalog.series_code(year, month)
            with self.subTest(code=code):
                result = catalog.parse_terms(self.letters[code], year, month, source_url(code))
                self.assertEqual(result, dict(code=code, saleStart=f"{year}-{month:02}-01",
                    saleEnd=f"{year}-{month:02}-{calendar.monthrange(year, month)[1]}",
                    firstPeriodRate=rate, margin=margin, sourceUrl=source_url(code)))

    def test_historical_issue_letters_preserve_explicit_terms_and_reviewed_errata(self):
        for year, month, last_day, rate, margin in [
            (2018, 7, 31, "2.70", "1.50"),
            (2020, 2, 28, "2.70", "1.50"),
            (2024, 2, 28, "6.80", "1.50"),
            (2024, 1, 31, "6.90", "1.50"),
        ]:
            code = catalog.series_code(year, month)
            with self.subTest(code=code):
                result = catalog.parse_terms(self.letters[code], year, month, source_url(code))
                self.assertEqual(result, dict(code=code, saleStart=f"{year}-{month:02}-01",
                    saleEnd=f"{year}-{month:02}-{last_day}", firstPeriodRate=rate,
                    margin=margin, sourceUrl=source_url(code)))

    def test_sale_range_is_read_from_letter_instead_of_assuming_a_full_month(self):
        text = " ".join(self.letters["EDO1236"].split())
        text = text.replace("od 1 do 31 grudnia 2026", "od 2 do 30 grudnia 2026")
        result = catalog.parse_terms(text, 2026, 12, source_url("EDO1236"))
        self.assertEqual((result["saleStart"], result["saleEnd"]), ("2026-12-02", "2026-12-30"))

    def test_errata_are_not_applied_to_other_series_documents_or_clauses(self):
        for code, year, month, fragment, other_fragment in [
            ("EDO0728", 2018, 7, "30 31 lipca", "29 31 lipca"),
            ("EDO0134", 2024, 1, "wynos 6,90%", "wynos 6,80%"),
        ]:
            text = " ".join(self.letters[code].split())
            with self.subTest(code=code):
                with self.assertRaises(ValueError):
                    catalog.parse_terms(text, year, month, source_url("EDO1236"))
                with self.assertRaises(ValueError):
                    catalog.parse_terms(text.replace(fragment, other_fragment), year, month, source_url(code))
                other_code = catalog.series_code(year + 1, month)
                other_text = text.replace(f"o nazwie skróconej {code}", f"o nazwie skróconej {other_code}")
                other_text = other_text.replace(f"{year} r.", f"{year + 1} r.")
                with self.assertRaises(ValueError):
                    catalog.parse_terms(other_text, year + 1, month, source_url(code))

    def test_corrected_letters_need_no_exception_or_original_url(self):
        for code, year, month, original, corrected in [
            ("EDO0728", 2018, 7, "30 31 lipca", "31 lipca"),
            ("EDO0134", 2024, 1, "wynos 6,90%", "wynosi 6,90%"),
        ]:
            text = " ".join(self.letters[code].split()).replace(original, corrected)
            with self.subTest(code=code):
                result = catalog.parse_terms(text, year, month, f"{catalog.BASE}/api/public/revised.pdf")
                self.assertEqual(result["code"], code)
                self.assertEqual(result["saleEnd"], f"{year}-{month:02}-31")
                self.assertEqual(result["firstPeriodRate"], "2.70" if code == "EDO0728" else "6.90")

    def test_series_mentioned_for_redemption_does_not_identify_issued_bond(self):
        self.assertIn("EDO1226", self.letters["EDO1236"])
        with self.assertRaisesRegex(ValueError, "not the requested series"):
            catalog.parse_terms(self.letters["EDO1236"], 2016, 12, source_url("EDO1236"))

    def test_missing_inconsistent_or_ambiguous_terms_are_rejected(self):
        text = " ".join(self.letters["EDO1236"].split())
        rate = "W pierwszym okresie odsetkowym stopa procentowa wynosi 5,35% w skali roku"
        margin = "stałą marżę w wysokości 2,00%"
        variants = [
            text.replace("od 1 do 31 grudnia 2026", "od 0 do 31 grudnia 2026"),
            text.replace("od 1 do 31 grudnia 2026", "od 1 do 32 grudnia 2026"),
            text.replace("od 1 do 31 grudnia 2026", "od 31 do 1 grudnia 2026"),
            text.replace("od 1 do 31 grudnia 2026", "od 1 do 30 31 grudnia 2026"),
            text.replace("od 1 do 31 grudnia 2026", "od 1 do 31 listopada 2026"),
            text.replace("od 1 do 31 grudnia 2026", "od 1 do 31 grudnia 2025"),
            text + " Obligacje są oferowane do sprzedaży w dniach od 1 do 30 grudnia 2026 r.",
            text + " Obligacje są oferowane do sprzedaży w dniach od 1 do 30 31 grudnia 2026 r.",
            text.replace(rate, ""),
            text.replace(margin, "marżę zgodnie z tabelą"),
            text.replace("5,35%", "1001%"),
            text + " " + rate,
        ]
        for index, variant in enumerate(variants):
            with self.subTest(index=index), self.assertRaises(ValueError):
                catalog.parse_terms(variant, 2026, 12, source_url("EDO1236"))

    def test_legacy_first_period_margin_is_not_used_for_later_periods(self):
        text = " ".join(self.letters["EDO0127"].split())
        self.assertIn("w pierwszym okresie odsetkowym o marżę w wysokości 2,70%", text)
        text = text.replace("stałą marżę w wysokości 1,50%", "marżę zgodnie z tabelą")
        with self.assertRaisesRegex(ValueError, "subsequent-period margin"):
            catalog.parse_terms(text, 2017, 1, source_url("EDO0127"))

    def test_fetch_resolves_api_metadata_and_verifies_pdf(self):
        data = metadata("EDO1236")
        pdf = (FIXTURES / "edo1236.pdf").read_bytes()
        with patch.object(catalog, "urlopen", side_effect=[BytesIO(json.dumps(data).encode()), BytesIO(pdf)]) as get:
            entry, error = catalog.fetch_month((2026, 12), "edo1236")
        self.assertIsNone(error)
        self.assertEqual(entry["firstPeriodRate"], "5.35")
        self.assertEqual(entry["sourceUrl"], source_url("EDO1236"))
        self.assertEqual([call.args[0].full_url for call in get.call_args_list], [
            f"{catalog.ISSUE_API}-search?issue_id=edo1236", source_url("EDO1236")])

    def test_incorrect_metadata_never_downloads_a_document(self):
        for data in [None, {}, dict(metadata("EDO1236"), name="ROD1238"),
                     dict(metadata("EDO1236"), file_url="https://example.test/letter.pdf"),
                     dict(metadata("EDO1236"), file_url="/api/public/../other.pdf")]:
            with self.subTest(data=data), patch.object(catalog, "urlopen", return_value=BytesIO(json.dumps(data).encode())) as get:
                entry, error = catalog.fetch_month((2026, 12), "edo1236")
            self.assertIsNone(entry)
            self.assertIn("EDO1236", error)
            self.assertEqual(get.call_count, 1)

    def test_correct_metadata_does_not_allow_a_wrong_pdf(self):
        with patch.object(catalog, "download", side_effect=[json.dumps(metadata("EDO1236")).encode(),
                                                           (FIXTURES / "edo1136.pdf").read_bytes()]):
            entry, error = catalog.fetch_month((2026, 12), "edo1236")
        self.assertIsNone(entry)
        self.assertIn("not the requested series", error)

    def test_missing_index_entry_does_not_guess_an_id(self):
        with patch.object(catalog, "download") as get:
            entry, error = catalog.fetch_month((2026, 12), None)
        self.assertIsNone(entry)
        self.assertIn("missing from official issue index", error)
        get.assert_not_called()

    def test_network_failures_have_bounded_retries(self):
        with patch.object(catalog, "urlopen", side_effect=OSError("timeout")) as get, \
                patch.object(catalog, "time") as retry_time:
            entry, error = catalog.fetch_month((2020, 1), "edo0130")
        self.assertIsNone(entry)
        self.assertIn("EDO0130: timeout", error)
        self.assertEqual(get.call_count, 3)
        self.assertEqual([call.args[0] for call in retry_time.sleep.call_args_list], [1, 2])

    def test_missing_document_is_not_retried(self):
        missing = HTTPError("https://example.test/", 404, "Not Found", {}, BytesIO())
        self.addCleanup(missing.close)
        with patch.object(catalog, "urlopen", side_effect=missing) as get:
            entry, error = catalog.fetch_month((2020, 1), "edo0130")
        self.assertIsNone(entry)
        self.assertIn("404", error)
        self.assertEqual(get.call_count, 1)

    def test_transient_pdf_error_retries_only_the_pdf_request(self):
        run = subprocess.run

        def run_with_wait(*args, **kwargs):
            # Deterministically exercise the sleep that subprocess may use while waiting.
            time.sleep(0.001)
            return run(*args, **kwargs)

        for status in (429, 503):
            unavailable = HTTPError(source_url("EDO1236"), status, "Unavailable", {}, BytesIO())
            self.addCleanup(unavailable.close)
            responses = [BytesIO(json.dumps(metadata("EDO1236")).encode()),
                         unavailable,
                         BytesIO((FIXTURES / "edo1236.pdf").read_bytes())]
            with self.subTest(status=status), patch.object(catalog, "urlopen", side_effect=responses) as get, \
                    patch.object(catalog.subprocess, "run", side_effect=run_with_wait), \
                    patch.object(catalog, "time") as retry_time:
                entry, error = catalog.fetch_month((2026, 12), "edo1236")
            self.assertIsNone(error)
            self.assertEqual(entry["code"], "EDO1236")
            self.assertEqual(get.call_count, 3)
            retry_time.sleep.assert_called_once_with(1)

    def test_non_pdf_response_and_extraction_failures_are_reported(self):
        with self.assertRaisesRegex(ValueError, "not a PDF"):
            catalog.pdf_text(b"<html>Service unavailable</html>")
        with patch.object(catalog.subprocess, "run", side_effect=FileNotFoundError()):
            with self.assertRaisesRegex(ValueError, "pdftotext is required"):
                catalog.pdf_text(b"%PDF-1.7")
        with patch.object(catalog.subprocess, "run", side_effect=subprocess.TimeoutExpired("pdftotext", 30)):
            with self.assertRaisesRegex(ValueError, "cannot extract text"):
                catalog.pdf_text(b"%PDF-1.7")


class IssueIndexTest(unittest.TestCase):
    def test_active_and_matured_issues_keep_official_ids_including_typos(self):
        responses = [{"edo": [{"id": "edo07829", "name": "EDO0829"}]},
                     {"edo": [{"id": "edo0117", "name": "EDO0117"}]}]
        with patch.object(catalog, "download", side_effect=[json.dumps(data).encode() for data in responses]) as get:
            self.assertEqual(catalog.emission_ids(), {"EDO0829": "edo07829", "EDO0117": "edo0117"})
        self.assertEqual([call.args[0] for call in get.call_args_list], [
            f"{catalog.ISSUE_API}-filter-options?archive=false",
            f"{catalog.ISSUE_API}-filter-options?archive=true"])

    def test_malformed_and_ambiguous_indexes_fail_closed(self):
        invalid = [None, {}, {"edo": None}, {"edo": [{}]},
                   {"edo": [{"id": "coi1230", "name": "EDO1236"}]},
                   {"edo": [{"id": "edo1236", "name": "EDO1236"},
                            {"id": "edo01236", "name": "EDO1236"}]}]
        for data in invalid:
            with self.subTest(data=data), patch.object(catalog, "download", return_value=json.dumps(data).encode()):
                with self.assertRaises(catalog.CatalogRefreshError):
                    catalog.emission_ids()


def entry(year, month, rate="5.75", verified="2026-10-01"):
    code = f"EDO{month:02}{(year + 10) % 100:02}"
    return dict(code=code, saleStart=f"{year}-{month:02}-01",
                saleEnd=f"{year}-{month:02}-{calendar.monthrange(year, month)[1]}",
                firstPeriodRate=rate, margin="2.00", sourceUrl=f"{catalog.BASE}/api/public/{code.lower()}.pdf",
                verifiedAt=verified)


class RefreshTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "series.json"
        self.initial = {"updatedAt": "2026-10-01", "series": [entry(2026, 10), entry(2020, 1)]}
        self.output.write_text(json.dumps(self.initial))
        self.original = self.output.read_bytes()

    def fetch(self, month):
        return catalog.terms(entry(*month)), None

    def test_index_failure_preserves_entire_snapshot(self):
        with patch.object(catalog, "emission_ids", side_effect=catalog.CatalogRefreshError("index unavailable")):
            with self.assertRaises(catalog.CatalogRefreshError):
                catalog.refresh_catalog(self.output, date(2026, 11, 2), daily=True)
        self.assertEqual(self.output.read_bytes(), self.original)

    def test_daily_months_include_control_year_boundary_and_missed_emissions(self):
        self.assertEqual(catalog.emission_months(self.initial, date(2027, 1, 2), 2017, True),
                         [(2020, 1), (2026, 11), (2026, 12), (2027, 1)])

    def test_no_terms_change_leaves_snapshot_byte_identical_even_on_next_day(self):
        for today in [date(2026, 11, 2), date(2026, 11, 3)]:
            # First run adds November; later checks must not rewrite dates or whitespace.
            changed = catalog.refresh_catalog(self.output, today, daily=True, fetcher=self.fetch)
            if today.day == 2:
                self.assertTrue(changed)
                saved = self.output.read_bytes()
            else:
                self.assertFalse(changed)
                self.assertEqual(self.output.read_bytes(), saved)

    def test_new_series_keeps_history_and_dates_of_unchanged_entries(self):
        catalog.refresh_catalog(self.output, date(2026, 11, 2), daily=True, fetcher=self.fetch)
        result = json.loads(self.output.read_text())
        self.assertEqual([e["code"] for e in result["series"]], ["EDO1136", "EDO1036", "EDO0130"])
        self.assertEqual(result["series"][0]["verifiedAt"], "2026-11-02")
        self.assertEqual(result["series"][1:], self.initial["series"])

    def test_changed_rate_is_persisted(self):
        def changed(month):
            return catalog.terms(entry(*month, rate="5.35" if month == (2026, 10) else "5.75")), None
        catalog.refresh_catalog(self.output, date(2026, 11, 2), daily=True, fetcher=changed)
        result = json.loads(self.output.read_text())
        self.assertEqual(result["series"][1]["firstPeriodRate"], "5.35")
        self.assertEqual(result["series"][1]["verifiedAt"], "2026-11-02")

    def test_failure_of_any_daily_required_letter_keeps_entire_original_snapshot(self):
        for failed in [(2026, 11), (2026, 10), (2020, 1)]:
            with self.subTest(failed=failed):
                def fetch(month):
                    return (None, f"{month}: invalid issue letter") if month == failed else self.fetch(month)
                with self.assertRaises(catalog.CatalogRefreshError):
                    catalog.refresh_catalog(self.output, date(2026, 11, 2), daily=True, fetcher=fetch)
                self.assertEqual(self.output.read_bytes(), self.original)
                self.assertFalse(self.output.with_suffix(".tmp").exists())

    def test_full_refresh_also_fails_when_current_series_is_missing(self):
        def fetch(month):
            return (None, "current series missing") if month == (2026, 11) else self.fetch(month)
        with self.assertRaises(catalog.CatalogRefreshError):
            catalog.refresh_catalog(self.output, date(2026, 11, 2), from_year=2026, fetcher=fetch)
        self.assertEqual(self.output.read_bytes(), self.original)

    def test_full_refresh_does_not_hide_failure_of_a_previously_known_series(self):
        def fetch(month):
            return (None, "known series missing") if month == (2026, 10) else self.fetch(month)
        with self.assertRaises(catalog.CatalogRefreshError):
            catalog.refresh_catalog(self.output, date(2026, 11, 2), from_year=2026, fetcher=fetch)
        self.assertEqual(self.output.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
