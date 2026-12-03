"""Unit tests for dora_audit.py. No network: fixtures are the free check and GLEIF shapes."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "skills", "open-dora-audit", "scripts")
sys.path.insert(0, SCRIPTS)

import dora_audit as da  # noqa: E402

TODAY = dt.date(2026, 12, 3)


def make_lei(prefix: str) -> str:
    digits = "".join(str(int(c, 36)) for c in prefix + "00")
    return prefix + "%02d" % (98 - int(digits) % 97)


class FakeCache(da.Cache):
    def __init__(self):
        super().__init__(None)
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def put(self, key, value):
        self.store[key] = value


class DomainTests(unittest.TestCase):
    def test_normalize_url_email_and_www(self):
        self.assertEqual(da.normalize_domain("https://www.Stripe.com/legal"), "stripe.com")
        self.assertEqual(da.normalize_domain("privacy@datadoghq.com"), "datadoghq.com")
        self.assertEqual(da.normalize_domain("notion.so"), "notion.so")

    def test_normalize_rejects_junk(self):
        for junk in ("", "localhost", "# comment", "not a domain", "http://"):
            self.assertEqual(da.normalize_domain(junk), "", junk)

    def test_read_domains_dedupes_and_splits(self):
        got = da.read_domains(["stripe.com, datadoghq.com", "https://stripe.com", "notion.so;linear.app"])
        self.assertEqual(got, ["stripe.com", "datadoghq.com", "notion.so", "linear.app"])

    def test_chunks_respect_free_check_cap(self):
        groups = da.chunks([f"v{i}.com" for i in range(60)], da.FREE_CHECK_MAX)
        self.assertEqual([len(g) for g in groups], [25, 25, 10])


class LeiTests(unittest.TestCase):
    def test_real_leis_pass_check_digits(self):
        # State Street Corporation and the BBC, both live in GLEIF.
        self.assertTrue(da.lei_checksum_ok("549300ZFEEJ2IP5VME73"))
        self.assertTrue(da.lei_checksum_ok("5493000IBP32UQZ0KL24"))

    def test_bad_check_digits_and_shape_fail(self):
        self.assertFalse(da.lei_checksum_ok("549300ZFEEJ2IP5VME74"))
        self.assertFalse(da.lei_checksum_ok("SHORT"))
        self.assertFalse(da.lei_checksum_ok(""))

    def test_classify_statuses(self):
        self.assertEqual(da.classify_lei({"registration_status": "LAPSED"}, TODAY), "lapsed")
        self.assertEqual(da.classify_lei({"registration_status": "RETIRED"}, TODAY), "invalid")
        self.assertEqual(da.classify_lei({"registration_status": "ISSUED", "next_renewal": "2027-06-01T00:00:00Z"}, TODAY), "ok")
        self.assertEqual(da.classify_lei({"registration_status": "ISSUED", "next_renewal": "2026-12-20T00:00:00Z"}, TODAY), "renewal_due")
        self.assertEqual(da.classify_lei({"registration_status": "ISSUED", "next_renewal": "2026-11-01T00:00:00Z"}, TODAY), "lapsed")
        self.assertEqual(da.classify_lei(None, TODAY), "unknown")

    def test_lei_status_missing_malformed_unchecked(self):
        good = make_lei("5299TESTLEI0000001")
        self.assertEqual(da.lei_status("", {}, TODAY, True), "missing")
        self.assertEqual(da.lei_status("5299TESTLEI000000199", {}, TODAY, True), "malformed")
        self.assertEqual(da.lei_status(good, {}, TODAY, False), "not_checked")

    def test_parse_gleif_page(self):
        doc = {"data": [{"id": "549300ZFEEJ2IP5VME73", "attributes": {
            "entity": {"legalName": {"name": "STATE STREET CORPORATION"}, "legalAddress": {"country": "US"}, "status": "ACTIVE"},
            "registration": {"status": "ISSUED", "nextRenewalDate": "2027-03-10T14:00:00Z"}}}]}
        got = da.parse_gleif(doc)["549300ZFEEJ2IP5VME73"]
        self.assertEqual(got["legal_name"], "STATE STREET CORPORATION")
        self.assertEqual(got["registration_status"], "ISSUED")
        self.assertEqual(got["country"], "US")


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        block, gleif = da.sample_data()
        self.merged = da.merge_blocks([block])
        self.result = da.audit(self.merged, gleif, True, TODAY)

    def test_concentration_ranks_most_shared_first(self):
        top = self.result["concentration"][0]
        self.assertEqual(top["name"], "Cloudnimbus Hosting Europe Ltd")
        self.assertEqual(top["vendor_count"], 4)
        self.assertEqual(top["pct"], 80.0)
        self.assertEqual(top["tier"], "critical")

    def test_parent_grouping_merges_group_entities(self):
        group = self.result["parents"][0]
        self.assertEqual(group["vendor_count"], 5)
        self.assertIn("Nimbus Data Services Ltd", group["members"])

    def test_lei_findings_counted(self):
        s = self.result["summary"]
        self.assertEqual((s["lei_lapsed"], s["lei_invalid"], s["lei_malformed"]), (1, 1, 1))
        self.assertEqual(s["rows_missing_lei"], 1)
        self.assertEqual(s["unmatched"], ["contoso-billing.example"])

    def test_score_parts_and_band(self):
        sc = self.result["score"]
        self.assertEqual(sc["parts"]["concentration"], 32.0)
        self.assertEqual(sc["total"], round(sum(sc["parts"].values())))
        self.assertIn(sc["band"], ("low", "medium", "high"))

    def test_merge_joins_two_blocks(self):
        a = {"matched_vendors": [{"provider_domain": "a.com"}], "unmatched_domains": [], "sample_b0502_rows": [],
             "concentration_map": [{"subprocessor_id": "aws", "subprocessor_name": "AWS", "dependent_vendors": ["a.com"]}]}
        b = {"matched_vendors": [{"provider_domain": "b.com"}], "unmatched_domains": ["c.com"], "sample_b0502_rows": [],
             "concentration_map": [{"subprocessor_id": "aws", "subprocessor_name": "AWS", "dependent_vendors": ["b.com"]}]}
        merged = da.merge_blocks([a, b])
        conc = da.concentration(merged["fourth_parties"], len(merged["vendors"]))
        self.assertEqual(conc[0]["vendor_count"], 2)
        self.assertEqual(conc[0]["pct"], 100.0)
        self.assertEqual(merged["unmatched"], ["c.com"])


class OutputTests(unittest.TestCase):
    def setUp(self):
        block, gleif = da.sample_data()
        self.result = da.audit(da.merge_blocks([block]), gleif, True, TODAY)
        self.report = da.render_report(self.result, [], sample=True, today=TODAY)

    def test_upgrade_note_once_and_last(self):
        self.assertEqual(self.report.count("specstream.ai/dora-api"), 1)
        self.assertEqual(self.report.count("SpecStream"), 1)
        self.assertTrue(self.report.rstrip().endswith(da.UPGRADE_NOTE))

    def test_report_has_no_dashes_in_prose(self):
        for ch in ("—", "–"):
            self.assertNotIn(ch, self.report)
        prose = [ln for ln in self.report.splitlines() if not ln.startswith("|") and ln != "---"]
        self.assertFalse(any(" - " in ln for ln in prose))

    def test_sample_report_is_labeled(self):
        self.assertIn("Sample data", self.report)
        self.assertIn("2022/2554", self.report)

    def test_csv_neutralizes_formulas(self):
        out = da.to_csv([{"provider_domain": "=HYPERLINK(\"x\")"}], ["provider_domain"])
        self.assertIn("'=HYPERLINK", out)

    def test_write_outputs_creates_all_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            da.write_outputs(self.result, self.report, tmp)
            self.assertEqual(sorted(os.listdir(tmp)), ["b05_01_providers.csv", "b05_02_subcontractors.csv",
                                                       "report.md", "results.json"])
            with open(os.path.join(tmp, "b05_02_subcontractors.csv"), encoding="utf-8") as fh:
                header = fh.readline().strip().split(",")
            self.assertEqual(header, da.B0502_COLUMNS)
            with open(os.path.join(tmp, "results.json"), encoding="utf-8") as fh:
                self.assertIn("score", json.load(fh))


class FetchTests(unittest.TestCase):
    def test_rate_limit_becomes_a_note_not_a_crash(self):
        def fetch(url, **kw):
            raise da.FetchError("rate_limited", "You reached the free limit.")
        blocks, notes = da.fetch_free_check(["a.com", "b.com"], FakeCache(), fetch=fetch)
        self.assertEqual(blocks, [])
        self.assertIn("rate_limited", notes[0])
        self.assertIn("SPECSTREAM_API_KEY", notes[0])

    def test_one_call_per_25_domains_and_cache_reuse(self):
        calls = []

        def fetch(url, data=None, **kw):
            calls.append(data["domains"])
            return {"ok": True, "data": {"matched_vendors": [], "unmatched_domains": data["domains"]}}
        cache = FakeCache()
        doms = [f"v{i}.com" for i in range(30)]
        da.fetch_free_check(doms, cache, fetch=fetch)
        da.fetch_free_check(doms, cache, fetch=fetch)
        self.assertEqual([len(c) for c in calls], [25, 5])

    def test_gleif_batches_and_parses(self):
        seen = []

        def fetch(url, **kw):
            seen.append(url)
            return {"data": [{"id": "549300ZFEEJ2IP5VME73", "attributes": {"registration": {"status": "LAPSED"}}}]}
        got, notes = da.fetch_gleif(["549300ZFEEJ2IP5VME73"], FakeCache(), fetch=fetch)
        self.assertEqual(notes, [])
        self.assertIn("filter%5Blei%5D=549300ZFEEJ2IP5VME73", seen[0])
        self.assertEqual(got["549300ZFEEJ2IP5VME73"]["registration_status"], "LAPSED")


class CliTests(unittest.TestCase):
    def test_offline_sample_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = da.main(["--offline-sample", "--out", tmp, "--today", "2026-12-03"])
            self.assertEqual(code, 0)
            with open(os.path.join(tmp, "report.md"), encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("Register risk score", text)


if __name__ == "__main__":
    unittest.main()
