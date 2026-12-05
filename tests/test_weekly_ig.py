from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
import json
import unittest
from urllib.error import HTTPError, URLError

from weekly_ig.editorial import generate_edition, quantities, scope_mutation, verify_facts
from weekly_ig.model import Gemini, ModelError, Replay, SCHEMAS, check_schema
from weekly_ig.sources import (DETIK_URL, PKP_URL, WIB, Article, fetch_text, parse_detik, parse_pkp,
                               shortlist, snapshot_sources)

AS_OF = datetime(2026, 12, 6, 12, tzinfo=WIB)
NATIONAL_FACT = "Realisasi KPP secara nasional capai Rp 32,05 triliun per 2 Desember 2026"
DETIK_RSS = """<rss><channel><item>
<title>KPR Kelas Menengah dalam Pembahasan</title>
<link>https://www.detik.com/properti/berita/d-123/kpr?utm_source=mail</link>
<pubDate>Fri, 04 Dec 2026 11:45:19 +0700</pubDate>
<description><![CDATA[<img src="a.jpg">Skema pembiayaan masih dibahas.]]></description>
</item></channel></rss>"""
PKP_HTML = """<article class="news-card h-100">
<a class="news-card-title" href="/berita/detail/kpp">Hingga 2 Desember 2026, Realisasi KPP Perumahan</a>
<div class="news-card-meta text-muted"><span>Kamis, 03 Desember 2026</span></div>
<p class="news-card-excerpt">Realisasi KPP secara nasional capai Rp 32,05 triliun per 2 Desember 2026</p></article>"""


def article(name="kpp", title="Kredit Program Perumahan Indonesia", date=AS_OF, publisher="Kementerian PKP"):
    prefix = "https://pkp.go.id/berita/detail/" if publisher == "Kementerian PKP" else "https://www.detik.com/properti/berita/"
    return Article(publisher, prefix + name, title, date, NATIONAL_FACT).snapshot()


def snapshot(*articles):
    return {"as_of": AS_OF.isoformat(), "sources": {
        publisher: {"articles": [row for row in articles if row["publisher"] == publisher]}
        for publisher in ("Kementerian PKP", "detikProperti")
    }}


def responses():
    number = "kpp-nasional:F1"
    return {
        "extract": {"stories": [
            {"event_id": "kpp-nasional", "title": "Realisasi KPP", "rationale": "Konteks pembiayaan hunian.",
             "facts": [{"source_id": "S1", "evidence": NATIONAL_FACT, "statement": NATIONAL_FACT}]}
        ]},
        "draft": {"posts": [
            {"event_id": "kpp-nasional",
             "caption": NATIONAL_FACT + ". Cek syarat program yang relevan. Apa yang paling bikin kamu penasaran? #Rumah123 #RumahUntukSemua",
             "caption_fact_ids": [number], "slides": [
                 {"title": "Kabar pembiayaan", "body": "Apa yang perlu kamu cek?", "fact_ids": []},
                 {"title": "Realisasi nasional", "body": NATIONAL_FACT, "fact_ids": [number]},
                 {"title": "Untuk pencari rumah", "body": "Catat pertanyaan tentang akses pembiayaan.", "fact_ids": []},
                 {"title": "Langkah berikutnya", "body": "Cek syarat resmi sebelum mengajukan.", "fact_ids": []},
             ]}
        ]},
        "review": {"verdicts": [{"event_id": "kpp-nasional", "verdict": "pass", "issues": []}]},
    }


class SourcesTest(unittest.TestCase):
    def test_feed_handshake_timeout_retries_with_a_longer_timeout(self):
        calls = []

        def opener(request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise URLError(TimeoutError("TLS handshake expired"))
            return io.BytesIO(DETIK_RSS.encode())

        self.assertEqual(fetch_text(DETIK_URL, opener=opener, pause=lambda seconds: None), DETIK_RSS)
        self.assertEqual(calls, [12, 24])

    def test_feed_read_timeout_propagates_after_one_retry(self):
        calls = []

        def opener(request, timeout):
            calls.append(timeout)
            raise TimeoutError("read expired")

        with self.assertRaisesRegex(TimeoutError, "read expired"):
            fetch_text(PKP_URL, opener=opener, pause=lambda seconds: None)
        self.assertEqual(calls, [12, 24])

    def test_detik_parses_canonical_url_date_and_plain_text(self):
        result = parse_detik(DETIK_RSS)[0]
        self.assertEqual(result.url, "https://www.detik.com/properti/berita/d-123/kpr")
        self.assertEqual(result.excerpt, "Skema pembiayaan masih dibahas.")
        self.assertEqual(result.published_at.hour, 11)

    def test_pkp_uses_publication_date_even_when_headline_contains_a_date(self):
        result = parse_pkp(PKP_HTML)[0]
        self.assertEqual(result.published_at.day, 3)
        self.assertEqual(result.date_precision, "day")
        self.assertIn("2 Desember", result.title)

    def test_rolling_boundary_includes_exact_cutoff_and_rejects_stale_future(self):
        cutoff = AS_OF - timedelta(days=7)
        rows = [
            article("boundary", "Kredit Program Perumahan", cutoff.astimezone(timezone.utc)),
            article("older", "Rumah Subsidi di Bali", cutoff - timedelta(seconds=1)),
            article("future", "Pasar Hunian Surabaya", AS_OF + timedelta(seconds=1)),
        ]
        self.assertEqual([row["url"].rsplit("/", 1)[-1] for row in shortlist(snapshot(*rows))], ["boundary"])

    def test_duplicate_coverage_between_publishers_is_removed(self):
        title = "Kementerian Naikkan Alokasi Kredit Program Perumahan Bank Bali"
        rows = [article("pkp", title), article("detik", title + " 2027", publisher="detikProperti")]
        self.assertEqual(len(shortlist(snapshot(*rows))), 1)

    def test_one_unavailable_feed_does_not_stop_the_other(self):
        def fetch(url):
            if url == DETIK_URL:
                raise TimeoutError("timeout")
            return PKP_HTML
        result = snapshot_sources(AS_OF, fetch)
        self.assertIn("error", result["sources"]["detikProperti"])
        self.assertEqual(result["sources"]["Kementerian PKP"]["articles"][0]["published_at"][:10], "2026-12-03")
        edition = generate_edition(result, Replay(responses()))
        self.assertEqual(edition["status"], "ready_for_editor")

    def test_source_failure_and_empty_edition_are_distinct(self):
        given = snapshot()
        self.assertEqual(generate_edition(given, Replay({}))["status"], "no_eligible_news")
        for source in given["sources"].values():
            source["error"] = "timeout"
        self.assertEqual(generate_edition(given, Replay({}))["status"], "source_unavailable")


class EditorialTest(unittest.TestCase):
    def setUp(self):
        self.data = snapshot(article())

    def test_one_eligible_story_returns_one_post_with_four_slides(self):
        report = generate_edition(self.data, Replay(responses()))
        self.assertEqual(report["status"], "ready_for_editor")
        self.assertEqual(len(report["posts"]), 1)
        self.assertEqual(len(report["posts"][0]["post"]["slides"]), 4)

    def test_replay_is_deterministic(self):
        self.assertEqual(generate_edition(self.data, Replay(responses())),
                         generate_edition(self.data, Replay(responses())))

    def test_rejects_unknown_source_and_fabricated_excerpt(self):
        for change in ({"source_id": "S99"}, {"evidence": "Jakarta Rp 32,05 triliun"}):
            with self.subTest(change=change):
                recorded = responses()
                recorded["extract"]["stories"][0]["facts"][0].update(change)
                report = generate_edition(self.data, Replay(recorded))
                self.assertEqual(report["status"], "held")
                self.assertEqual(report["posts"], [])

    def test_rejects_quantity_change_before_ai_review(self):
        for replacement in ("Rp 33,05 triliun", "Rp 32,05 miliar"):
            with self.subTest(replacement=replacement):
                recorded = responses()
                post = recorded["draft"]["posts"][0]
                post["caption"] = post["caption"].replace("Rp 32,05 triliun", replacement)
                del recorded["review"]
                result = generate_edition(self.data, Replay(recorded))["posts"][0]
                self.assertEqual(result["status"], "held")
                self.assertEqual(result["stage"], "validation")

    def test_unknown_fact_id_holds_post(self):
        recorded = responses()
        recorded["draft"]["posts"][0]["caption_fact_ids"] = ["foreign:F1"]
        result = generate_edition(self.data, Replay(recorded))["posts"][0]
        self.assertEqual(result["stage"], "validation")
        self.assertEqual(result["status"], "held")

    def test_number_handling_preserves_currency_units_and_ignores_brand_tag(self):
        self.assertEqual(quantities("Rp32,05 triliun #Rumah123"), quantities("Rp 32.05 triliun"))
        self.assertNotEqual(quantities("32,05%"), quantities("32,05 triliun"))
        self.assertEqual(quantities("1.500 unit"), quantities("1500 unit"))

    def test_scope_mutation_reaches_review_and_does_not_change_numbers(self):
        edition = generate_edition(self.data, Replay(responses()))
        verdict = {"review": {"verdicts": [
            {"event_id": "kpp-nasional", "verdict": "hold",
             "issues": [{"location": "caption", "claim": "di Jakarta", "reason": "Sumber mencakup nasional."}]}
        ]}}
        case = scope_mutation(edition, Replay(verdict))
        self.assertTrue(case["numeric_expressions_unchanged"])
        self.assertIn("di Jakarta", case["after"])
        self.assertEqual(case["result"]["stage"], "review")
        self.assertEqual(case["result"]["status"], "held")

    def test_missing_reviewer_response_holds_post(self):
        recorded = responses()
        del recorded["review"]
        edition = generate_edition(self.data, Replay(recorded))
        entry = edition["posts"][0]
        self.assertEqual(edition["status"], "model_unavailable")
        self.assertEqual(entry["status"], "held")
        self.assertIn("missing", entry["issues"][0]["reason"])

    def test_wrong_event_verdict_cannot_approve_a_post(self):
        recorded = responses()
        recorded["review"]["verdicts"][0]["event_id"] = "another-event"
        self.assertEqual(generate_edition(self.data, Replay(recorded))["posts"][0]["status"], "held")

    def test_bad_draft_shape_stops_generation(self):
        recorded = responses()
        recorded["draft"]["posts"][0]["slides"].pop()
        report = generate_edition(self.data, Replay(recorded))
        self.assertEqual(report["status"], "model_unavailable")
        self.assertEqual(report["error"]["location"], "draft")


class GeminiTest(unittest.TestCase):
    def test_retries_rate_limit_once_then_accepts_valid_response(self):
        natural_response = {"stories": []}
        body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(natural_response)}]}}]}
        calls = []
        def opener(request, timeout):
            calls.append(request)
            if len(calls) == 1:
                raise HTTPError(request.full_url, 429, "rate limited", {}, None)
            return io.BytesIO(json.dumps(body).encode())
        gateway = Gemini("test-key", opener=opener, pause=lambda seconds: None)
        self.assertEqual(gateway.complete("extract", {}), natural_response)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("test-key", calls[0].full_url)
        config = json.loads(calls[0].data)["generationConfig"]
        self.assertEqual(config["responseMimeType"], "application/json")
        self.assertEqual(config["thinkingConfig"], {"thinkingLevel": "low"})

    def test_permanent_401_is_not_retried_and_does_not_disclose_key(self):
        calls = []
        def opener(request, timeout):
            calls.append(request)
            raise HTTPError(request.full_url, 401, "unauthorized", {}, None)
        gateway = Gemini("test-key", opener=opener, pause=lambda seconds: None)
        with self.assertRaisesRegex(ModelError, "^Gemini HTTP 401 during extract$"):
            gateway.complete("extract", {})
        self.assertEqual(len(calls), 1)

    def test_timeouts_are_retried_at_most_once(self):
        calls = []
        def opener(request, timeout):
            calls.append(timeout)
            raise TimeoutError("deadline")
        with self.assertRaisesRegex(ModelError, "timed out during extract"):
            Gemini("test-key", opener=opener, pause=lambda seconds: None).complete("extract", {})
        self.assertEqual(calls, [60, 105])

    def test_rejects_missing_or_unexpected_schema_fields(self):
        for invalid in ({}, {"stories": [], "publish": True}, {"stories": "all"}):
            with self.subTest(invalid=invalid), self.assertRaises(ModelError):
                check_schema(invalid, SCHEMAS["extract"])


if __name__ == "__main__":
    unittest.main()
