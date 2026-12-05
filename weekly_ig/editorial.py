"""Prepare evidence, generate drafts, and make review decisions."""

from copy import deepcopy
import re

from .model import AwaitingResponse, ModelError
from .sources import clean, duplicate, shortlist

NUMBER = re.compile(r"(?<![\w#])(?:(Rp)\s*)?(\d+(?:[.,]\d+)*)(?:\s*(%|persen\b|triliun\b|miliar\b|juta\b|ribu\b|unit\b))?", re.I)
NATIONAL = re.compile(r"\b(?:secara nasional|di seluruh Indonesia|tingkat nasional|nasional)\b", re.I)


def quantities(text):
    tokens = set()
    for currency, digits, unit in NUMBER.findall(text):
        if "," in digits:
            digits = digits.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", digits):
            digits = digits.replace(".", "")
        unit = "%" if unit.casefold() == "persen" else unit.casefold()
        tokens.add((currency.casefold(), digits, unit))
    return tokens


def issue(location, reason, claim=""):
    return {"location": location, "claim": claim, "reason": reason}


def verify_facts(proposals, sources):
    source_by_id = {source["id"]: source for source in sources}
    accepted = []
    rejected = []
    used_sources = set()
    for story in proposals:
        slug = story["event_id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            rejected.append(issue("extract", "ID peristiwa tidak valid.", slug))
            continue
        if any(entry["event_id"] == slug for entry in accepted):
            rejected.append(issue("extract", "Peristiwa duplikat.", slug))
            continue
        facts = []
        for proposal in story["facts"]:
            source = source_by_id.get(proposal["source_id"])
            quote = clean(proposal["evidence"])
            statement = clean(proposal["statement"])
            if not source:
                rejected.append(issue("extract", "ID sumber tidak dikenal.", proposal["source_id"]))
                continue
            if len(quote.split()) > 24 or not any(quote in clean(source[key]) for key in ("title", "excerpt")):
                rejected.append(issue("extract", "Kutipan tidak ditemukan pada judul atau cuplikan sumber.", quote))
                continue
            if not quantities(statement) <= quantities(quote):
                rejected.append(issue("extract", "Angka atau satuan klaim tidak ditemukan pada kutipan.", statement))
                continue
            facts.append({"id": f"{slug}:F{len(facts) + 1}", "source_id": source["id"],
                          "evidence": quote, "statement": statement})
        if not facts:
            continue
        cited = {fact["source_id"] for fact in facts}
        same_sources = bool(cited & used_sources)
        same_headline = any(duplicate(source_by_id[first], source_by_id[second])
                            for first in cited for second in used_sources)
        if same_sources or same_headline:
            rejected.append(issue("extract", "Sumber atau liputan peristiwa sudah dipakai.", slug))
            continue
        accepted.append({**story, "facts": facts})
        used_sources.update(cited)
    return accepted, rejected


def validate_post(post, story):
    facts = {fact["id"]: fact for fact in story["facts"]}
    problems = []
    if len(post["caption"].split()) > 120:
        problems.append(issue("caption", "Caption melebihi 120 kata."))
    for tag in ("#Rumah123", "#RumahUntukSemua"):
        if tag not in post["caption"].split():
            problems.append(issue("caption", f"Tagar {tag} belum ada."))
    blocks = [("caption", post["caption"], post["caption_fact_ids"])]
    blocks.extend((f"slide {number}", f'{slide["title"]} {slide["body"]}', slide["fact_ids"])
                  for number, slide in enumerate(post["slides"], 1))
    for location, text, references in blocks:
        if any(reference not in facts for reference in references):
            problems.append(issue(location, "Rujukan fakta tidak terdaftar untuk peristiwa ini.", text))
            continue
        supported = set().union(*(quantities(facts[ref]["evidence"]) for ref in references))
        if not quantities(text) <= supported:
            problems.append(issue(location, "Angka atau satuan tidak didukung oleh fakta yang dirujuk.", text))
    if not any(references for _, _, references in blocks):
        problems.append(issue("post", "Draft berita memerlukan sedikitnya satu rujukan fakta."))
    return problems


def review_posts(packets, model):
    results = []
    candidates = []
    for packet in packets:
        problems = validate_post(packet["post"], packet["story"])
        if problems:
            results.append({**packet, "status": "held", "stage": "validation", "issues": problems})
        else:
            candidates.append(packet)
    if not candidates:
        return results
    try:
        reviewed = model.complete("review", {"drafts": candidates})["verdicts"]
    except AwaitingResponse:
        raise
    except ModelError as error:
        return results + [{**packet, "status": "held", "stage": "review",
                           "review_unavailable": True,
                           "issues": [issue("review", str(error))]} for packet in candidates]
    for packet in candidates:
        matches = [row for row in reviewed if row["event_id"] == packet["story"]["event_id"]]
        record = matches[0] if len(matches) == 1 else None
        if record and record["verdict"] == "pass" and not record["issues"]:
            results.append({**packet, "status": "ready_for_editor", "stage": "review", "issues": []})
        else:
            reasons = record["issues"] if record and record["issues"] else [
                issue("review", "Reviewer tidak mengembalikan satu keputusan yang dapat dipakai.")
            ]
            results.append({**packet, "status": "held", "stage": "review", "issues": reasons})
    return results


def generate_edition(snapshot, model):
    sources = shortlist(snapshot)
    failures = {publisher: state["error"] for publisher, state in snapshot["sources"].items()
                if "error" in state}
    edition = {"as_of": snapshot["as_of"], "model": model.name, "sources": sources,
               "source_errors": failures, "rejected": [], "posts": [], "status": "no_eligible_news"}
    if not sources:
        if failures and len(failures) == len(snapshot["sources"]):
            edition["status"] = "source_unavailable"
        return edition

    stage = "extract"
    try:
        extracted = model.complete(stage, {"as_of": snapshot["as_of"], "sources": sources})
        stories, rejected = verify_facts(extracted["stories"], sources)
        edition["rejected"] = rejected
        if not stories:
            if rejected:
                edition["status"] = "held"
            return edition
        stage = "draft"
        drafts = model.complete(stage, {"stories": stories})["posts"]
    except AwaitingResponse:
        raise
    except ModelError as error:
        return {**edition, "status": "model_unavailable", "error": issue(stage, str(error))}

    packets = []
    for story in stories:
        matches = [post for post in drafts if post["event_id"] == story["event_id"]]
        if len(matches) != 1:
            edition["rejected"].append(issue("draft", "Tidak ada satu draft yang valid untuk peristiwa ini.",
                                             story["event_id"]))
        else:
            packets.append({"story": story, "post": matches[0]})
    results = review_posts(packets, model)
    edition["posts"] = results
    if any(row.get("review_unavailable") for row in results):
        edition["status"] = "model_unavailable"
    else:
        edition["status"] = "ready_for_editor" if any(row["status"] == "ready_for_editor" for row in results) else "held"
    return edition


def scope_mutation(edition, model):
    """Check a real numeric claim after changing only its national scope to Jakarta."""
    for entry in edition["posts"]:
        if entry["status"] != "ready_for_editor":
            continue
        sources = {row["id"]: row for row in edition["sources"]}
        text = entry["post"]["caption"]
        if not NATIONAL.search(text) or not quantities(text):
            continue
        packet = deepcopy({"story": entry["story"], "post": entry["post"]})
        changed = NATIONAL.sub("di Jakarta", text, count=1)
        packet["post"]["caption"] = changed
        result = review_posts([packet], model)[0]
        return {"kind": "deliberately altered scope", "before": text, "after": changed,
                "numeric_expressions_unchanged": quantities(text) == quantities(changed),
                "sources": [sources[fact["source_id"]] for fact in entry["story"]["facts"]],
                "result": result}
    raise ModelError("No approved caption contains an explicit national numeric claim")
