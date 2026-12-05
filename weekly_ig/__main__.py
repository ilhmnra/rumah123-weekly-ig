"""Local, scheduled, and replay entry points for the editorial workflow."""

import argparse
from datetime import datetime
import os
from pathlib import Path
import sys

from .design import approved_posts, plan_carousels
from .editorial import generate_edition, scope_mutation
from .model import AwaitingResponse, DEFAULT_MODEL, Exchange, Gemini, ModelError, Replay, read_json, write_json
from .sources import WIB, snapshot_sources


def write_markdown(edition, path):
    lines = ["# Weekly property editorial edition", "", f"Source window ending **{edition['as_of']}**.",
             f"Run mode **{edition['mode']}**. Model **{edition['model']}**.",
             f"Edition status **{edition['status']}**."]
    for publisher, error in edition["source_errors"].items():
        lines.append(f"- {publisher} unavailable ({error}).")
    if edition.get("error"):
        lines.append(f"- {edition['error']['location']} failed. {edition['error']['reason']}")
    for row in edition["rejected"]:
        lines.append(f"- {row['location']}. {row['reason']} {row['claim']}".rstrip())
    lookup = {source["id"]: source for source in edition["sources"]}
    for entry in edition["posts"]:
        story, post = entry["story"], entry["post"]
        lines.extend(["", f"## {story['title']}", "", f"**{entry['status']}**. {story['rationale']}"])
        if entry["status"] == "ready_for_editor":
            lines.extend(["", "### Caption", "", post["caption"], "", "### Carousel copy", ""])
            for number, slide in enumerate(post["slides"], 1):
                lines.append(f"{number}. **{slide['title']}**. {slide['body']}")
        else:
            lines.extend(["", "### Reasons held", ""])
            lines.extend(f"- **{row['location']}**. {row['reason']} {row['claim']}".rstrip()
                         for row in entry["issues"])
        lines.extend(["", "### Source notes", ""])
        for fact in story["facts"]:
            source = lookup[fact["source_id"]]
            published = source["published_at"][:10] if source["date_precision"] == "day" else source["published_at"]
            lines.append(f"- `{fact['id']}` {fact['statement']} Evidence “{fact['evidence']}”. "
                         f"[{source['publisher']} · {published}]({source['url']})")
    lines.extend(["", "Drafts marked ready still need a final human editorial decision.", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def load_time(value):
    if not value:
        return datetime.now(WIB)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("--as-of requires an explicit UTC offset")
    return parsed


def provider(args):
    if args.exchange:
        return Exchange(args.exchange)
    return Gemini(os.getenv("GEMINI_API_KEY"), os.getenv("GEMINI_MODEL", DEFAULT_MODEL))


def write_edition(edition, output, mode):
    edition["mode"] = mode
    write_json(output / "edition.json", edition)
    write_markdown(edition, output / "edition.md")
    print(f"{edition['status']}: {output / 'edition.md'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="Freeze a dated source snapshot without a model")
    collect.add_argument("--as-of")
    collect.add_argument("--out", type=Path, default=Path("dist/snapshot.json"))
    generate = commands.add_parser("generate", help="Collect, extract, draft, and review")
    generate.add_argument("--as-of")
    generate.add_argument("--snapshot", type=Path)
    generate.add_argument("--exchange", type=Path)
    generate.add_argument("--out", type=Path, default=Path("dist/live"))
    replay = commands.add_parser("replay", help="Run the same gates against recorded model responses")
    replay.add_argument("--bundle", type=Path, required=True)
    replay.add_argument("--out", type=Path, default=Path("dist/replay"))
    design = commands.add_parser("design", help="Generate a visual layout for each reviewed draft")
    design.add_argument("--edition", type=Path, required=True)
    design.add_argument("--out", type=Path, default=Path("dist/design.json"))
    render = commands.add_parser("render", help="Render four PNG slides for each draft ready for an editor")
    render.add_argument("--edition", type=Path, required=True)
    render.add_argument("--design", type=Path)
    render.add_argument("--out", type=Path, default=Path("dist/carousels"))
    scope = commands.add_parser("review-scope", help="Review an intentional geography mutation")
    scope.add_argument("--edition", type=Path, required=True)
    scope.add_argument("--exchange", type=Path)
    scope.add_argument("--out", type=Path, default=Path("dist/scope-audit.json"))
    args = parser.parse_args(argv)
    try:
        if args.command == "collect":
            result = snapshot_sources(load_time(args.as_of))
            write_json(args.out, result)
            print(f"Collected sources in {args.out}")
            return int(all("error" in state for state in result["sources"].values()))
        if args.command == "design":
            edition = read_json(args.edition)
            model, failure = None, None
            if approved_posts(edition):
                try:
                    model = Gemini(os.getenv("GEMINI_API_KEY"), os.getenv("GEMINI_DESIGN_MODEL", "gemini-3.6-flash"))
                except ModelError as error:
                    failure = str(error)
            plan = plan_carousels(edition, model, failure)
            write_json(args.out, plan)
            approved = sum(row["origin"] == "gemini" for row in plan["designs"])
            print(f"{approved} Gemini designs and {len(plan['designs']) - approved} fallback designs: {args.out}")
            return 0
        if args.command == "render":
            try:
                from .carousel import render_carousels
            except ModuleNotFoundError as error:
                if error.name != "PIL":
                    raise
                raise ModelError("Install requirements-carousel.txt to render PNGs") from error
            design = read_json(args.design) if args.design else None
            files = render_carousels(read_json(args.edition), args.out, design)
            print(f"Rendered {len(files)} carousel slides in {args.out}")
            return 0
        if args.command == "review-scope":
            model = provider(args)
            result = scope_mutation(read_json(args.edition), model)
            result["mode"] = "manual_exchange" if args.exchange else "live_api"
            result["model"] = model.name
            result["review_returned"] = "review" in model.records
            write_json(args.out, result)
            print(f"{result['result']['status']}: {args.out}")
            return int(not result["review_returned"] or result["result"]["status"] != "held")
        if args.command == "replay":
            bundle = read_json(args.bundle)
            model = Replay(bundle["responses"], bundle["model"])
            snapshot, mode = bundle["snapshot"], "replay"
        else:
            snapshot = read_json(args.snapshot) if args.snapshot else snapshot_sources(load_time(args.as_of))
            model = provider(args)
            mode = "manual_exchange" if args.exchange else "live_api"
        edition = generate_edition(snapshot, model)
        write_edition(edition, args.out, mode)
        if args.command == "generate":
            write_json(args.out / "recording.json", {"mode": mode, "model": model.name,
                                                       "snapshot": snapshot, "responses": model.records})
        return int(edition["status"] in {"source_unavailable", "model_unavailable"})
    except AwaitingResponse as error:
        print(error, file=sys.stderr)
        return 3
    except (ModelError, OSError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
