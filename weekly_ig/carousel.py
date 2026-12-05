"""Turn reviewed slide copy into portrait PNGs without a second model call."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .editorial import NUMBER

SIZE = (1080, 1350)
MARGIN = 88
TEXT_WIDTH = SIZE[0] - 2 * MARGIN
ASSETS = Path(__file__).resolve().parents[1] / "assets" / "carousel"
INK = "#0B2035"
PAPER = "#FAF4E9"
AMBER = "#FFC258"
MUTED = "#465568"
FINANCE = re.compile(r"(?:^|-)(?:kpr|kpp|kur|flpp|kredit|pembiayaan|anggaran)(?:-|$)")


@lru_cache(maxsize=48)
def typeface(size):
    return ImageFont.load_default(size=size)


def wrap(draw, text, font, width):
    lines = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and draw.textlength(candidate, font=font) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    return "\n".join([*lines, current])


def fit_text(draw, text, top, max_height, sizes, color, stroke=0):
    for size in range(sizes[0], sizes[1] - 1, -2):
        font = typeface(size)
        spacing = max(3, size // 7)
        lines = wrap(draw, text, font, TEXT_WIDTH - 2 * stroke)
        left, upper, right, lower = draw.multiline_textbbox(
            (0, 0), lines, font=font, spacing=spacing, stroke_width=stroke,
        )
        if right - left <= TEXT_WIDTH and lower - upper <= max_height:
            draw.multiline_text((MARGIN - left, top - upper), lines, font=font,
                                fill=color, spacing=spacing, stroke_width=stroke)
            return top + lower - upper
    raise ValueError("Slide copy does not fit at a readable size")


def cover_photo(slug):
    scene = "home-budget.jpg" if FINANCE.search(slug) else "home-arrival.jpg"
    with Image.open(ASSETS / scene) as original:
        photo = ImageOps.fit(original.convert("RGB"), SIZE, centering=(0.5, 0.43))
    scrim = Image.new("L", (1, SIZE[1]))
    scrim.putdata([
        max(0, min(231, (770 - y) * 231 // 350), min(230, (y - 1090) * 230 // 260))
        for y in range(SIZE[1])
    ])
    return Image.composite(Image.new("RGB", SIZE, "#061526"), photo, scrim.resize(SIZE))


def draw_slide(slide, position, date, slug):
    cover = position == 1
    dark = cover or position == 3
    background, text = (INK, PAPER) if dark else (PAPER, INK)
    secondary = "#E4EAF1" if dark else MUTED
    rule = "#8297A9" if dark else "#B4BCC0"
    image = cover_photo(slug) if cover else Image.new("RGB", SIZE, background)
    draw = ImageDraw.Draw(image)
    draw.text((MARGIN, 92), "Rumah123", font=typeface(51), fill=text, anchor="lt", stroke_width=1)
    draw.text((SIZE[0] - MARGIN, 102), "KABAR PROPERTI",
              font=typeface(26), fill=secondary, anchor="rt")
    draw.line((MARGIN, 177, SIZE[0] - MARGIN, 177), fill=rule, width=2)

    if cover:
        script = ImageFont.truetype(ASSETS / "Caveat.ttf", size=78)
        draw.text((MARGIN, 210), "Rumah pertama", font=script, fill=AMBER, anchor="lt")
        title_end = fit_text(draw, slide["title"], 320, 235, (96, 56), text, stroke=2)
        body_top = title_end + 34
        fit_text(draw, slide["body"], body_top, 735 - body_top, (48, 34), secondary)
    else:
        draw.rectangle((MARGIN, 310, MARGIN + 86, 320), fill=AMBER)
        title_end = fit_text(draw, slide["title"], 370, 300, (108, 58), text, stroke=2)
        body_top = title_end + 52
        body = slide["body"]
        amounts = [match for match in NUMBER.finditer(body) if match[1]]
        if position == 2 and len(amounts) == 1:
            amount = amounts[0]
            lead = body[:amount.start()].strip()
            if lead:
                body_top = fit_text(draw, lead, body_top, 220, (54, 39), secondary) + 32
            tail = body[amount.end():]
            punctuation = re.match(r"[.,!?;:]+", tail)
            end = punctuation.end() if punctuation else 0
            amount_text = amount.group().strip() + tail[:end]
            body_top = fit_text(draw, amount_text, body_top, 150, (108, 56), INK, stroke=2) + 29
            body = tail[end:].strip()
        if body:
            fit_text(draw, body, body_top, 1130 - body_top, (57, 39), secondary)

    draw.line((MARGIN, 1210, SIZE[0] - MARGIN, 1210), fill=rule, width=2)
    footer = f"EDISI {date}"
    if cover:
        footer += "  /  ILUSTRASI AI"
    draw.text((MARGIN, 1251), footer, font=typeface(29), fill=secondary, anchor="lt")
    badge = AMBER if dark or position == 4 else "#E5EAF0"
    draw.rounded_rectangle((880, 1234, 992, 1293), radius=30, fill=badge)
    draw.text((936, 1264), f"{position}/4", font=typeface(31), fill=INK, anchor="mm")
    return image


def render_carousels(edition, output):
    # The documented example includes only the selected post from an edition.
    entries = edition.get("posts")
    if entries is None:
        entries = [{"status": edition["state"], "post": edition["post"]}]
    date = edition["as_of"][:10]
    rendered = {}
    for entry in entries:
        if entry["status"] != "ready_for_editor":
            continue
        post = entry["post"]
        slug = post["event_id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("Invalid carousel event ID")
        if len(post["slides"]) != 4:
            raise ValueError(f"{slug} needs exactly four slides")
        for index, slide in enumerate(post["slides"], 1):
            try:
                image = draw_slide(slide, index, date, slug)
            except ValueError as error:
                raise ValueError(f"{slug}, slide {index}: {error}") from error
            with BytesIO() as buffer:
                image.save(buffer, format="PNG", optimize=True)
                rendered[output / slug / f"slide-{index:02}.png"] = buffer.getvalue()
    for path, data in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return list(rendered)
