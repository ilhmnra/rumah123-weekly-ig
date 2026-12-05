"""Fetch and normalize the public DetikProperti and Ministry of Housing feeds."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from time import sleep
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

WIB = timezone(timedelta(hours=7), "WIB")
DETIK_URL = "https://www.detik.com/properti/rss"
PKP_URL = "https://pkp.go.id/berita"
MAX_FEED_BYTES = 1_500_000
MONTHS = "Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember".split()
TERMS = {
    "rumah pertama": 6, "kpr": 5, "flpp": 5, "rumah subsidi": 5,
    "pembiayaan": 4, "kredit program perumahan": 4, "harga rumah": 4,
    "akses": 2, "hunian": 2, "perumahan": 2, "rumah susun": 2, "rusun": 2,
}
STOPWORDS = {"di", "ke", "dan", "dari", "bagi", "untuk", "jadi", "yang", "ini", "dengan", "pada"}


def clean(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.ignored:
            self.ignored -= 1

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def plain_text(html):
    parser = PlainText()
    parser.feed(html)
    return clean(" ".join(parser.parts))


@dataclass(frozen=True)
class Article:
    publisher: str
    url: str
    title: str
    published_at: datetime
    excerpt: str
    date_precision: str = "timestamp"

    def snapshot(self):
        data = asdict(self)
        data["published_at"] = self.published_at.astimezone(WIB).isoformat()
        data["excerpt"] = " ".join(self.excerpt.split()[:24])
        return data


def canonical_url(url, publisher):
    expected = {"detikProperti": "www.detik.com", "Kementerian PKP": "pkp.go.id"}[publisher]
    parts = urlsplit(url)
    prefix = "/properti/" if publisher == "detikProperti" else "/berita/detail/"
    if parts.scheme != "https" or parts.netloc.lower() != expected or not parts.path.startswith(prefix):
        return ""
    return urlunsplit(("https", expected, parts.path.rstrip("/"), "", ""))


def parse_detik(xml):
    items = ElementTree.fromstring(xml).findall("./channel/item")
    if not items:
        raise ValueError("Detik RSS has no channel items")
    articles = []
    for item in items:
        url = canonical_url(item.findtext("link") or item.findtext("guid") or "", "detikProperti")
        title = clean(item.findtext("title") or "")
        try:
            published_at = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (ValueError, TypeError):
            continue
        if url and title and published_at.tzinfo is not None:
            articles.append(Article("detikProperti", url, title, published_at,
                                    plain_text(item.findtext("description") or "")))
    if not articles:
        raise ValueError("Detik RSS items lack valid URLs or publication times")
    return articles


def parse_pkp(html):
    cards = re.findall(r'<article\b[^>]*class="news-card[^"]*"[^>]*>(.*?)</article>', html, re.S)
    if not cards:
        raise ValueError("PKP news cards could not be found")
    articles = []
    for card in cards:
        link = re.search(r'<a\b[^>]*class="news-card-title"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
        meta = re.search(r'<div\b[^>]*class="news-card-meta[^"]*"[^>]*>(.*?)</div>', card, re.S)
        date = re.search(r"\b(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})\b",
                         plain_text(meta[1])) if meta else None
        abstract = re.search(r'<p\b[^>]*class="news-card-excerpt"[^>]*>(.*?)</p>', card, re.S)
        if not link or not date:
            continue
        try:
            time = datetime(int(date[3]), MONTHS.index(date[2]) + 1, int(date[1]), tzinfo=WIB)
        except ValueError:
            continue
        url = canonical_url(urljoin(PKP_URL, link[1]), "Kementerian PKP")
        if url and plain_text(link[2]):
            articles.append(Article("Kementerian PKP", url, plain_text(link[2]), time,
                                    plain_text(abstract[1]) if abstract else "", "day"))
    if not articles:
        raise ValueError("PKP cards lack valid article links or dates")
    return articles


def fetch_text(url, opener=urlopen, pause=sleep):
    request = Request(url, headers={"User-Agent": "WeeklyPropertyEditorialDemo/1.0"})
    for attempt, timeout in enumerate((12, 24)):
        try:
            with opener(request, timeout=timeout) as response:
                data = response.read(MAX_FEED_BYTES + 1)
            if len(data) > MAX_FEED_BYTES:
                raise ValueError("Feed exceeds configured size limit")
            return data.decode("utf-8-sig")
        except HTTPError as error:
            error.close()
            if attempt or error.code not in {429, 500, 502, 503, 504}:
                raise
        except (TimeoutError, URLError):
            if attempt:
                raise
        pause(2)


def snapshot_sources(as_of, fetch=fetch_text):
    snapshot = {"as_of": as_of.astimezone(WIB).isoformat(), "sources": {}}
    for publisher, url, parser in (("detikProperti", DETIK_URL, parse_detik),
                                   ("Kementerian PKP", PKP_URL, parse_pkp)):
        try:
            articles = parser(fetch(url))
            snapshot["sources"][publisher] = {"url": url, "articles": [a.snapshot() for a in articles]}
        except (OSError, ValueError, ElementTree.ParseError) as error:
            snapshot["sources"][publisher] = {"url": url, "error": str(error), "articles": []}
    return snapshot


def title_tokens(title):
    return set(re.findall(r"\b\w{2,}\b", clean(title).casefold())) - STOPWORDS


def duplicate(left, right):
    if left["url"] == right["url"]:
        return True
    a, b = title_tokens(left["title"]), title_tokens(right["title"])
    return bool(a and b) and len(a & b) / len(a | b) >= 0.65


def relevance(article):
    title = article["title"].casefold()
    excerpt = article["excerpt"].casefold()
    return sum(weight * (2 if term in title else 1 if term in excerpt else 0)
               for term, weight in TERMS.items())


def shortlist(snapshot, per_publisher=4, cap=8):
    as_of = datetime.fromisoformat(snapshot["as_of"]).astimezone(WIB)
    cutoff = as_of - timedelta(days=7)
    candidates = []
    for source in snapshot["sources"].values():
        for article in source["articles"]:
            date = datetime.fromisoformat(article["published_at"]).astimezone(WIB)
            score = relevance(article)
            if cutoff <= date <= as_of and score:
                candidates.append((score, date, article))
    selection = []
    counts = {}
    for score, date, article in sorted(candidates, key=lambda row: (-row[0], -row[1].timestamp(), row[2]["url"])):
        publisher = article["publisher"]
        if counts.get(publisher, 0) >= per_publisher or any(duplicate(article, other) for other in selection):
            continue
        # Keep only short public excerpts. A complete first sentence is preferable to a raw HTML dump.
        excerpt = " ".join(article["excerpt"].split()[:24])
        selection.append({**article, "excerpt": excerpt, "id": f"S{len(selection) + 1}", "relevance": score})
        counts[publisher] = counts.get(publisher, 0) + 1
        if len(selection) == cap:
            break
    return selection
