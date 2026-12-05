"""Turn reviewed slide copy into portrait PNGs without a second model call."""

from functools import lru_cache
from io import BytesIO
import re

from PIL import Image, ImageDraw, ImageFont

SIZE = (1080, 1350)
MARGIN = 88
TEXT_WIDTH = SIZE[0] - 2 * MARGIN
INK = "#211638"
PAPER = "#F7F4EC"
LIME = "#DBF477"
MUTED = "#655976"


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


def draw_slide(slide, position, date):
    cover = position == 1
    background, text = (INK, PAPER) if cover else (PAPER, INK)
    secondary = "#DED6F1" if cover else MUTED
    rule = "#76648F" if cover else "#C5BBD2"
    image = Image.new("RGB", SIZE, background)
    draw = ImageDraw.Draw(image)
    draw.text((MARGIN, 96), "Rumah123", font=typeface(47), fill=text, anchor="lt", stroke_width=1)
    draw.text((SIZE[0] - MARGIN, 102), "KABAR PROPERTI",
              font=typeface(26), fill=secondary, anchor="rt")
    draw.line((MARGIN, 177, SIZE[0] - MARGIN, 177), fill=rule, width=2)

    if cover:
        # A simple house diagram leaves the news copy as the main visual.
        draw.line([(653, 363), (807, 230), (961, 363)], fill=LIME, width=11, joint="curve")
        draw.line([(695, 344), (695, 433), (919, 433), (919, 344)], fill=LIME, width=8, joint="curve")
        draw.rectangle((789, 369, 830, 433), outline=LIME, width=6)
        draw.rectangle((MARGIN, 464, MARGIN + 70, 476), fill=LIME)
    else:
        draw.rectangle((MARGIN, 304, MARGIN + 70, 316), fill="#8AA732")

    top = 532 if cover else 384
    title_end = fit_text(draw, slide["title"], top, 320, (108, 58), text, stroke=2)
    fit_text(draw, slide["body"], title_end + 54, 1160 - title_end - 54,
             (57, 39), secondary)

    draw.line((MARGIN, 1210, SIZE[0] - MARGIN, 1210), fill=rule, width=2)
    draw.text((MARGIN, 1251), f"EDISI {date}", font=typeface(29), fill=secondary, anchor="lt")
    badge = LIME if cover or position == 4 else "#E8E0F2"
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
                image = draw_slide(slide, index, date)
            except ValueError as error:
                raise ValueError(f"{slug}, slide {index}: {error}") from error
            with BytesIO() as buffer:
                image.save(buffer, format="PNG", optimize=True)
                rendered[output / slug / f"slide-{index:02}.png"] = buffer.getvalue()
    for path, data in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return list(rendered)
