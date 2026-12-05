"""Verify that replay matches the published edition and recheck the recorded scope verdict."""

import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from weekly_ig.editorial import scope_mutation
from weekly_ig.model import Replay


def load(relative_path):
    return json.loads((ROOT / relative_path).read_text(encoding="utf-8"))


def main():
    published = load("examples/edition.json")
    replayed = load("dist/replay/edition.json")
    assert replayed.pop("mode") == "replay"
    assert published.pop("mode") == "manual_exchange"
    assert replayed == published
    assert replayed["status"] == "ready_for_editor"
    assert 1 <= len(replayed["posts"]) <= 2
    for source in replayed["sources"]:
        assert urlsplit(source["url"]).hostname in {"www.detik.com", "pkp.go.id"}
    for row in replayed["posts"]:
        assert len(row["post"]["slides"]) == 4

    scope = load("examples/scope-audit.json")
    model = Replay({"review": scope["review_response"]})
    result = scope_mutation(published, model)
    assert result == {key: scope[key] for key in result}
    assert scope["review_returned"] and result["numeric_expressions_unchanged"]
    assert result["result"]["status"] == "held" and result["result"]["stage"] == "review"
    assert result["result"]["issues"]
    print("Published edition and recorded scope verdict reproduced.")


if __name__ == "__main__":
    main()
