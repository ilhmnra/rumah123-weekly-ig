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
COBALT = "#3568C3"
SKY = "#83AFEF"
GUTTER = 24
ANCHORS = {"left": 0, "center": .5, "right": 1}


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


def grid_width(columns):
    return round((TEXT_WIDTH + GUTTER) * columns / 6) - GUTTER


def fit_text(draw, text, top, max_height, sizes, color, weight, columns=6):
    width = grid_width(columns)
    for size in range(sizes[0], sizes[1] - 1, -2):
        font = typeface(size, weight)
        spacing = max(4, size // 8)
        lines = wrap(draw, text, font, width)
        left, upper, right, lower = draw.multiline_textbbox(
            (0, 0), lines, font=font, spacing=spacing,
        )
        if right - left <= width and lower - upper <= max_height:
            draw.multiline_text((MARGIN - left, top - upper), lines, font=font,
                                fill=color, spacing=spacing)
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
    cx = 62 + round(anchor * 146)
    ImageDraw.Draw(light).ellipse((cx - 100, 153, cx + 100, 289), fill=99)
    glow = light.filter(ImageFilter.GaussianBlur(37)).resize(SIZE, Image.Resampling.BILINEAR)
    image.paste(BLUE, (0, 0, *SIZE), glow)
    return Image.blend(image, grain(), 0.014)


def arch(draw, x, y, width, bottom, fill):
    draw.pieslice((x, y, x + width, y + width), 180, 360, fill=fill)
    draw.rectangle((x, y + width / 2, x + width, bottom), fill=fill)


def portal(draw, x, width, height):
    floor = height - 28
    span = min(width * .55, height * .83)
    draw.rectangle((x, floor - height * .37, x + width, floor), fill=BLUE)
    draw.rectangle((x + width * .79, floor - height * .63, x + width, floor), fill=COBALT)
    doorway = x + width * .18
    arch(draw, doorway, 12, span, floor, GOLD)
    edge = span * .23
    arch(draw, doorway + edge, 12 + edge, span - edge * 2, floor, (0, 0, 0, 0))
    draw.line((x, floor + 1, x + width, floor + 1), fill=SKY, width=3)


def grid(draw, x, width, height):
    top = height * .24
    bottom = height * .85
    split = x + width * .58
    divider = top + (bottom - top) * .53
    draw.rectangle((x, top, x + width, bottom), fill=BLUE)
    draw.rectangle((split, top, x + width, divider), fill=COBALT)
    draw.rectangle((x, divider, split, bottom), fill=(0, 0, 0, 0))
    draw.line((x, bottom, x, top, split, top, split, bottom, x + width, bottom),
              fill=SKY, width=7, joint="curve")
    draw.line((x, divider, x + width, divider), fill=SKY, width=7)
    draw.rectangle((x + width * .085, top + (divider - top) * .42,
                    x + width * .26, top + (divider - top) * .58), fill=GOLD)


def contours(draw, x, width, height):
    size = min(width * .73, height * .94)
    left = x + width - size
    top = (height - size) / 2
    box = (left, top, left + size, top + size)
    draw.rectangle((x, top + size * .47, left + size * .5, top + size * .74), fill=BLUE)
    draw.pieslice(box, 180, 360, fill=COBALT)
    draw.pieslice(box, 0, 180, fill=SKY)
    cut = size * .54
    shift = size * .33
    draw.ellipse((left + shift, top + (size - cut) / 2,
                  left + shift + cut, top + (size + cut) / 2), fill=(0, 0, 0, 0))
    dot = size * .08
    cx, cy = left + shift + cut / 2, top + size / 2
    draw.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=GOLD)


def route(draw, x, width, height):
    lower = height * .77
    upper = height * .26
    middle = x + width * .56
    target = x + width * .90
    thickness = max(30, round(height * .19))
    draw.line((x, lower, middle, lower, target, upper), fill=COBALT,
              width=thickness, joint="curve")
    draw.line((x, lower, middle, lower, target, upper), fill=SKY, width=6, joint="curve")
    draw.rectangle((x, lower - thickness / 2, x + thickness * .75, lower + thickness / 2), fill=SKY)
    radius = min(thickness * .60, width * .09)
    draw.ellipse((target - radius, upper - radius, target + radius, upper + radius), fill=GOLD)


MOTIFS = {"portal": portal, "grid": grid, "contours": contours, "path": route}


def draw_copy(image, slide, position, emphasis):
    draw = ImageDraw.Draw(image)
    title_size = (98, 74, 82, 88)[position - 1]
    end = fit_text(draw, slide["title"], 321, 208, (title_size, 52), WHITE, 750)
    top = end + 29
    body = slide["body"]
    if emphasis:
        proof = image.copy()
        copy = ImageDraw.Draw(proof)
        focus = emphasis[0]
        before, after = body.split(focus, 1)
        punctuation = re.match(r"[.,!?;:]+", after)
        if punctuation:
            focus += punctuation[0]
            after = after[punctuation.end():]
        try:
            cursor = top
            if before.strip():
                cursor = fit_text(copy, before.strip(), cursor, 122, (43, 35), SECONDARY, 500, 5) + 13
            cursor = fit_text(copy, focus, cursor, 140, (126, 66), GOLD, 750) + 15
            if after.strip():
                cursor = fit_text(copy, after.strip(), cursor, 775 - cursor, (43, 35), SECONDARY, 500, 5)
            return proof, cursor
        except ValueError:
            pass
    try:
        end = fit_text(draw, body, top, 730 - top, (51, 39), SECONDARY, 500, 5)
    except ValueError:
        end = fit_text(draw, body, top, 730 - top, (51, 37), SECONDARY, 500)
    return image, end


def draw_slide(slide, position, date, layout):
    anchor = ANCHORS[layout["anchor"]]
    image, end = draw_copy(background(position, anchor), slide, position, layout["emphasis"])
    top = max(641, end + 46)
    height = 1163 - top
    width = grid_width(5 if layout["scale"] == "wide" else 4)
    x = MARGIN + round((TEXT_WIDTH - width) * anchor)
    art = Image.new("RGBA", (SIZE[0], height))
    MOTIFS[layout["motif"]](ImageDraw.Draw(art), x, width, height)
    image.paste(art, (0, top), art)
    add_brand(image, "brand-lockup.png", 294, 76)
    add_brand(image, "campaign-line.png", 818, 176)
    add_brand(image, "campaign-footer.png", 962, 1231)
    draw = ImageDraw.Draw(image)
    draw.line((MARGIN, 1180, SIZE[0] - MARGIN, 1180), fill="#7296CB", width=2)
    draw.text((MARGIN, 1195), f"EDISI {date}", font=typeface(23, 500), fill=SECONDARY, anchor="lt")
    draw.text((SIZE[0] - MARGIN, 1195), f"{position:02} / 04", font=typeface(23, 600),
              fill=SECONDARY, anchor="rt")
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
