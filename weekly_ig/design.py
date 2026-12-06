"""Validate Gemini's visual choices independently of the approved copy."""

from .editorial import NUMBER
from .model import ModelError, SCHEMAS, check_schema

DESIGN_ITEM = SCHEMAS["design"]["properties"]["designs"]["items"]
DEFAULT_LAYOUT = (
    ("portal", "center", "wide"),
    ("grid", "right", "compact"),
    ("contours", "left", "wide"),
    ("path", "center", "compact"),
)


def approved_posts(edition):
    entries = edition.get("posts")
    if entries is None:
        entries = [{"status": edition["state"], "post": edition["post"]}]
    return [entry["post"] for entry in entries if entry["status"] == "ready_for_editor"]


def approved_numbers(body):
    return {match[0] for match in NUMBER.finditer(body)
            if (match[1] or match[3]) and body.count(match[0]) == 1}


def default_slides(post):
    layouts = [dict(motif=motif, anchor=anchor, scale=scale, emphasis=[])
               for motif, anchor, scale in DEFAULT_LAYOUT]
    if len(post["slides"]) == 4:
        numbers = approved_numbers(post["slides"][1]["body"])
        if len(numbers) == 1:
            layouts[1]["emphasis"] = sorted(numbers)
    return layouts


def resolve_design(post, designs, failure=None):
    slug = post["event_id"]
    matches = [row for row in designs if isinstance(row, dict) and row.get("event_id") == slug]
    try:
        if len(matches) != 1:
            raise ModelError(failure or "No unique visual design returned for this post.")
        candidate = {key: matches[0][key] for key in ("event_id", "slides") if key in matches[0]}
        check_schema(candidate, DESIGN_ITEM)
        slides = candidate["slides"]
        if len({item["motif"] for item in slides}) != 4:
            raise ModelError("Each visual motif must appear once per carousel.")
        if len({item["anchor"] for item in slides}) < 2:
            raise ModelError("The graphic anchor must vary across the carousel.")
        for index, item in enumerate(slides):
            if item["emphasis"] and (index != 1 or item["emphasis"][0] not in
                                     approved_numbers(post["slides"][index]["body"])):
                raise ModelError("Emphasis is not an exact, complete figure from slide 2.")
            if item["emphasis"] and item["scale"] != "compact":
                raise ModelError("A highlighted figure requires a compact supporting motif.")
        return {**candidate, "origin": matches[0].get("origin", "gemini")}
    except ModelError as error:
        return {"event_id": slug, "slides": default_slides(post),
                "origin": "fallback", "reason": str(error)}


def plan_carousels(edition, model=None, failure=None):
    posts = approved_posts(edition)
    candidates = []
    if model and posts:
        payload = {"posts": [{"event_id": post["event_id"],
                              "slides": [{key: slide[key] for key in ("title", "body")}
                                         for slide in post["slides"]]} for post in posts]}
        try:
            response = model.complete("design", payload)
            check_schema(response, SCHEMAS["design"])
            candidates = response["designs"]
        except ModelError as error:
            failure = str(error)
    return {"as_of": edition["as_of"], "model": getattr(model, "name", None),
            "designs": [resolve_design(post, candidates, failure) for post in posts]}
