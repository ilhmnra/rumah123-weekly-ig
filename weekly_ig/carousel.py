"""Draw reviewed copy and validated design instructions as portrait PNGs."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path
from random import Random
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .design import approved_posts, resolve_design

SIZE = (1080, 1350)
MARGIN = 82
TEXT_WIDTH = SIZE[0] - 2 * MARGIN
ASSETS = Path(__file__).resolve().parents[1] / "assets" / "carousel"
NAVY = "#061427"
BLUE = "#2851A3"
GOLD = "#FFC233"
WHITE = "#F7FAFF"
SECONDARY = "#DEE9F6"
ANCHORS = {"left": 366, "center": 540, "right": 714}


@lru_cache(maxsize=48)
def typeface(size, weight):
    font = ImageFont.truetype(ASSETS / "PlusJakartaSans.ttf", size=size)
    font.set_variation_by_axes([weight])
    return font


@lru_cache(maxsize=3)
def brand_asset(name, width):
    with Image.open(ASSETS / name) as source:
        return source.resize((width, round(source.height * width / source.width)), Image.Resampling.LANCZOS)


def add_brand(image, name, width, y):
    asset = brand_asset(name, width)
    image.paste(asset, ((SIZE[0] - width) // 2, y), asset)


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


def fit_text(draw, text, top, max_height, sizes, color, weight, alignment="center"):
    for size in range(sizes[0], sizes[1] - 1, -2):
        font = typeface(size, weight)
        spacing = max(4, size // 8)
        lines = wrap(draw, text, font, TEXT_WIDTH)
        left, upper, right, lower = draw.multiline_textbbox(
            (0, 0), lines, font=font, spacing=spacing, align=alignment,
        )
        if right - left <= TEXT_WIDTH and lower - upper <= max_height:
            x = MARGIN if alignment == "left" else (SIZE[0] - (right - left)) // 2
            draw.multiline_text((x - left, top - upper), lines, font=font,
                                fill=color, spacing=spacing, align=alignment)
            return top + lower - upper
    raise ValueError("Slide copy does not fit at a readable size")


@lru_cache(maxsize=1)
def grain():
    noise = Image.frombytes("L", (360, 450), Random(2026).randbytes(360 * 450))
    return noise.convert("RGB").resize(SIZE, Image.Resampling.BILINEAR)


def background(position, anchor):
    end = ("#132C57", "#1B3976", "#142D54", "#183C6E")[position - 1]
    gradient = Image.linear_gradient("L").resize(SIZE)
    image = ImageOps.colorize(gradient, NAVY, end)
    light = Image.new("L", (270, 338))
    cx = anchor // 4
    ImageDraw.Draw(light).ellipse((cx - 100, 153, cx + 100, 289), fill=130)
    glow = light.filter(ImageFilter.GaussianBlur(37)).resize(SIZE, Image.Resampling.BILINEAR)
    image.paste(BLUE, (0, 0, *SIZE), glow)
    return Image.blend(image, grain(), 0.014)


def portal(draw, x, scale):
    for index in range(7):
        width = (736 - index * 86) * scale
        top = 18 + index * 37
        left, right = x - width / 2, x + width / 2
        draw.rounded_rectangle((left, top, right, 615), radius=round(width * .42),
                               fill=(47, 88, 165, 32) if index < 6 else (255, 194, 51, 34),
                               outline=(255, 194, 51, 224) if index == 5 else (125, 177, 255, 100),
                               width=4 if index == 5 else 2)
    draw.line((0, 468, SIZE[0], 468), fill=(125, 177, 255, 72), width=2)


def grid(draw, x, scale):
    for index in range(1, 9):
        y = 35 + index * 51
        draw.line((x - 480 * scale, y, x + 480 * scale, y - 50),
                  fill=(150, 190, 255, 57), width=2)
        v = (index - 4.5) * 108 * scale
        draw.line((x + v - 70, 40, x + v + 95, 485), fill=(150, 190, 255, 57), width=2)
    unit = 155 * scale
    outline = [(x - 2 * unit, 144), (x + 1.6 * unit, 106), (x + 2.15 * unit, 324),
               (x + .35 * unit, 343), (x + .6 * unit, 416), (x - 1.72 * unit, 441),
               (x - 2 * unit, 144)]
    draw.polygon(outline, fill=(40, 81, 163, 72))
    draw.line(outline, fill=(176, 210, 255, 210), width=4, joint="curve")
    draw.line((x - .96 * unit, 135, x - .8 * unit, 286, x + 1.97 * unit, 258),
              fill=(255, 194, 51, 209), width=5, joint="curve")
    draw.line((x - 1.87 * unit, 299, x - .8 * unit, 286, x - .55 * unit, 427),
              fill=(176, 210, 255, 165), width=4, joint="curve")


def contours(draw, x, scale):
    for index in range(10):
        radius = (157 + index * 39) * scale
        cx = x + (index - 4) * 19
        cy = 296 - index * 9
        bounds = (cx - radius, cy - radius * .47, cx + radius, cy + radius * .47)
        draw.ellipse(bounds, outline=(109, 163, 248, 118 - index * 6), width=3)
        if index == 5:
            draw.arc(bounds, 197, 354, fill=(255, 194, 51, 235), width=5)
    draw.ellipse((x - 10, 261, x + 10, 281), fill=(255, 194, 51, 245))


def route(draw, x, scale):
    offset = 308 * scale
    for index in range(-4, 5):
        shift = index * 30 * scale
        points = [(x - offset + shift, 526), (x - offset + shift, 342),
                  (x - offset * .67 + shift, 269), (x + shift, 269),
                  (x + offset * .66 + shift, 198), (x + offset * .66 + shift, 83)]
        draw.line(points, fill=(255, 194, 51, 232) if index == 0 else (120, 177, 255, 83),
                  width=5 if index == 0 else 2, joint="curve")
    end = x + offset * .66
    draw.ellipse((end - 22, 61, end + 22, 105), fill=(255, 194, 51, 50))
    draw.ellipse((end - 9, 74, end + 9, 92), fill=(255, 194, 51, 255))


MOTIFS = {"portal": portal, "grid": grid, "contours": contours, "path": route}


def draw_slide(slide, position, date, layout):
    anchor = ANCHORS[layout["anchor"]]
    image = background(position, anchor)
    motif = Image.new("RGBA", (SIZE[0], 526))
    MOTIFS[layout["motif"]](ImageDraw.Draw(motif), anchor, 1 if layout["scale"] == "wide" else .78)
    image.paste(motif, (0, 660), motif)
    add_brand(image, "brand-lockup.png", 294, 76)
    add_brand(image, "campaign-line.png", 818, 176)
    add_brand(image, "campaign-footer.png", 962, 1231)
    draw = ImageDraw.Draw(image)
    draw.text((MARGIN, 1194), f"EDISI {date}", font=typeface(23, 500), fill=SECONDARY, anchor="lt")
    draw.text((SIZE[0] - MARGIN, 1194), f"{position:02} / 04", font=typeface(23, 600),
              fill=SECONDARY, anchor="rt")
    align = "left" if position == 3 and layout["anchor"] == "right" else "center"
    title_size = (98, 74, 82, 88)[position - 1]
    end = fit_text(draw, slide["title"], 312, 205, (title_size, 52), WHITE, 700, align)
    top = end + 27
    body = slide["body"]
    if layout["emphasis"]:
        proof = image.copy()
        copy = ImageDraw.Draw(proof)
        focus = layout["emphasis"][0]
        before, after = body.split(focus, 1)
        punctuation = re.match(r"[.,!?;:]+", after)
        if punctuation:
            focus += punctuation[0]
            after = after[punctuation.end():]
        try:
            cursor = top
            if before.strip():
                cursor = fit_text(copy, before.strip(), cursor, 115, (44, 34), SECONDARY, 500) + 12
            cursor = fit_text(copy, focus, cursor, 140, (126, 66), GOLD, 750) + 15
            if after.strip():
                fit_text(copy, after.strip(), cursor, 768 - cursor, (44, 34), SECONDARY, 500)
            return proof
        except ValueError:
            pass
    fit_text(draw, body, top, 711 - top, (51, 37), SECONDARY, 500, align)
    return image


def render_carousels(edition, output, design=None):
    date = edition["as_of"][:10]
    designs = design.get("designs") if isinstance(design, dict) and design.get("as_of") == edition["as_of"] else None
    if not isinstance(designs, list):
        designs = []
    rendered = {}
    for post in approved_posts(edition):
        slug = post["event_id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("Invalid carousel event ID")
        if len(post["slides"]) != 4:
            raise ValueError(f"{slug} needs exactly four slides")
        instructions = resolve_design(post, designs)["slides"]
        for index, (slide, layout) in enumerate(zip(post["slides"], instructions), 1):
            try:
                image = draw_slide(slide, index, date, layout)
            except ValueError as error:
                raise ValueError(f"{slug}, slide {index}: {error}") from error
            with BytesIO() as buffer:
                image.save(buffer, format="PNG", optimize=True)
                rendered[output / slug / f"slide-{index:02}.png"] = buffer.getvalue()
    for path, data in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return list(rendered)
