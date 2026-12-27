"""One renderer for the editor, PNG output and hardware."""

from functools import lru_cache

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps

from . import clockface, boards, media, music, styles, terminal, units
from .sensors import Sensors as Sensors
from .theme import validate
from .typefaces import font, inherit, key as font_key


class PrivacyClock(dict):
    """The built-in private screen, kept apart from date and time widgets people make."""

    settings = clockface.DEFAULT
    over = False  # Drawn over the wallpaper instead of its own backdrop
    area = None  # Where the text goes (x, y, width, height) when a terminal needs the rest


@lru_cache(maxsize=1)
def _backdrop(width, height):
    """Two soft lights on a dark panel. Painted once, only when it is first needed."""
    # Mixed small and enlarged, so the lights have no edges and the shades no steps.
    small = width // 8, height // 8
    im = Image.new("RGB", small, "#050a14")
    light = ImageOps.invert(Image.radial_gradient("L"))
    reach = max(small)
    for (x, y), ink in (((0.34, 0.40), "#0f5a63"), ((0.68, 0.62), "#3a2f78")):
        glow = Image.new("L", small)
        glow.paste(light.resize((reach, reach * 3 // 4)), (round(small[0] * x - reach / 2), round(small[1] * y - reach * 3 / 8)))
        im.paste(Image.new("RGB", small, ink), (0, 0), glow.point([n * n // 340 for n in range(256)]))
    im = im.filter(ImageFilter.GaussianBlur(4)).resize((width, height), Image.Resampling.BICUBIC)
    # A trace of grain, or the panel shows the dark shades as rings.
    grain = Image.effect_noise(im.size, 3).convert("RGB")
    return ImageChops.add(im, grain, offset=-128).convert("RGBA")


def _ink(face, text):
    """Where the visible part of a text begins and ends. Its box also counts the space after it."""
    left = face.getbbox(text)[0]
    found = face.getmask(text).getbbox()
    return (left + found[0], left + found[2]) if found else (0, 0)


def _privacy_clock(w, values):
    left_edge, top_edge, width, height = w.area or (0, 0, w["width"], w["height"])
    shown, day = units.together(w, values)
    shown, _, half = str(shown).partition(" ")
    settings = w.settings
    mode = settings["mode"]
    family = {"Digital": "Mono", "Luxury watch": "Serif"}.get(mode, "Sans")
    if mode == "Custom font" and settings["face"]:
        family = font_key(dict(source="datetime", typeface=settings["face"]))
    mask = Image.new("L", (w["width"], w["height"]))
    accent = settings["accent"]
    ink = Image.new("RGB", mask.size, "#fbf8ee" if w.over and settings == clockface.DEFAULT else accent)
    if mode in ("Analog", "Luxury watch"):
        area = left_edge, top_edge, width, height
        left_edge, top_edge, width, height = clockface.dial(mask, ink, area, shown, settings)
    room = width * 0.84 * settings["scale"] / 100
    size = min(300, int(height * .82)) * settings["scale"] // 100
    while True:
        face, small = font(size, family, "regular"), font(max(10, size // 4), "Sans", "bold")
        gap = size // 9 if half else 0
        (left, right), (start, end) = _ink(face, shown), _ink(small, half) if half else (0, 0)
        total = right - left + gap + end - start
        if size <= 8 or (total <= room and face.getbbox(shown)[3] - face.getbbox(shown)[1] <= height * .61):
            break
        size = max(8, size - 4)
    _, top, _, bottom = face.getbbox(shown)
    tall = bottom - top
    second = max(10, round(size * (0.2 if width > height else 0.28)))
    date_family = family if mode == "Custom font" else "Sans"
    date = font(second, date_family, "bold")
    while second > 8 and date.getlength(day) + (len(day)*second*.16 if day.isascii() else 0) > width*.93:
        second -= 1
        date = font(second, date_family, "bold")
    # Joined scripts such as Arabic must not be pulled apart.
    track = round(second * 0.16) if day.isascii() else 0
    space = round(size * 0.2)
    block = (second + space if day else 0) + tall
    y = top_edge + (height - block) / 2
    draw = ImageDraw.Draw(mask)
    if day:
        x = left_edge + ((width - sum(date.getlength(c) + track for c in day) + track) / 2 if track else width / 2)
        for part in day if track else (day,):
            draw.text((x, y + second / 2), part, font=date, fill=255, anchor="lm" if track else "mm")
            x += date.getlength(part) + track
        y += second + space
    x = left_edge + (width - total) / 2
    draw.text((x - left, y - top), shown, font=face, fill=255)
    # Keep the original gradient until a solid color is chosen.
    digits = max(1, round(right - left) + gap // 2), max(1, round(tall))
    color = settings["digits"]
    bottom_color = "#a9d8dc" if mode == "Minimalist" and color == clockface.DEFAULT["digits"] else color
    ramp = ImageOps.colorize(Image.linear_gradient("L").resize(digits), color, bottom_color)
    ink.paste(ramp, (round(x), round(y)))
    if half:
        draw.text((x + right - left + gap - start, y + tall), half, font=small, fill=255, anchor="ls")
    if w.over:
        # Darken any picture a little, and more around the text, so it stays readable.
        soft = mask.resize((mask.width // 4, mask.height // 4)).filter(ImageFilter.GaussianBlur(size / 30))
        im = Image.new("RGBA", mask.size, "#03060c")
        dim = round(settings["dim"] * 2.55)
        alpha = [max(dim, min(205, 70 + n * 3) if n else 0) for n in range(256)]
        im.putalpha(soft.resize(mask.size, Image.Resampling.BICUBIC).point(alpha))
    else:
        im = _backdrop(*mask.size).copy()
        if settings["dim"]:
            im = Image.blend(im, Image.new("RGBA", im.size, "black"), settings["dim"] / 100)
    ink.putalpha(mask)
    im.alpha_composite(ink)
    return im


def tile(w, values):
    if isinstance(w, PrivacyClock):
        return _privacy_clock(w, values)
    if w["source"] == "terminal" and not isinstance(values.get("terminal"), dict):
        return Image.new("RGBA", (w["width"], w["height"]))
    if w.get("style"):
        return styled(w, values)
    a, b = w["width"], w["height"]
    im = Image.new("RGBA", (a, b))
    d = ImageDraw.Draw(im)
    pad = max(5, min(a, b) // 11)
    accent = w["accent"]
    rect = (0, 0, a - 1, b - 1)
    alpha = round(255 * w["background_opacity"])
    paper = values.get("_papers", {}).get(w.get("paper"))
    if paper and alpha:
        im = paper.fit(im.size, rect, pad, alpha, media.paper_crop(w)).copy()
        d = ImageDraw.Draw(im)
    else:
        d.rounded_rectangle(rect, pad, fill=(10, 20, 35, alpha))

    family = font_key(w) or "Sans"

    def label(text, y, n, ink):
        n = max(1, int(n))
        length = font(n, family).getlength(text)
        if length > a - pad * 2:
            n = max(1, int(n * (a - pad * 2) / length))
        if "_sizes" in values and text:
            values["_sizes"].append(n)
        d.text((pad, y), text, font=font(n, family), anchor="lm", fill=ink)

    src = w["source"]
    if src == "text":
        label(w["label"], b // 2, b * 0.52, accent)
    else:
        v = units.reading(w, values)
        numeric = type(v) is int
        label(w["label"], b * 0.19, b * 0.112, accent)
        if src == "datetime":
            shown, day = units.together(w, values)
            label(day, b * (0.38 if w["label"] else 0.24), b * 0.17, "#f5f8ff")
            label(shown, b * (0.70 if day else 0.54), b * 0.33, "#f5f8ff")
        else:
            label(str(v) + ("%" if numeric else ""), b * 0.54, b * 0.33, "#f5f8ff")
        if numeric:
            for amount, ink in [(100, "#324258"), (max(0, min(v, 100)), accent)]:
                if amount:
                    d.rounded_rectangle(
                        (
                            pad,
                            int(0.84 * b),
                            pad + int((a - pad * 2) * amount / 100),
                            int(0.89 * b),
                        ),
                        b // 38,
                        ink,
                    )
    im.putalpha(im.getchannel("A").point(lambda v: round(v * w["opacity"])))
    return im


def render(doc, values, wall=None):
    size = validate(doc)
    out = wall.copy() if wall is not None else Image.new("RGB", size, doc["background"])
    for w in doc["widgets"]:
        if w.get("hidden"):
            continue
        layer = tile(inherit(w, doc), values)
        out.paste(layer, (w["x"], w["y"]), layer)
    return out


def surface_rect(w, s):
    width, height = w["width"], w["height"]
    shadow = min(s["shadow"], min(width, height) // 7)
    return (shadow, shadow, width - 1 - shadow, height - 1 - 2 * shadow)


def content_box(w, s):
    rect = surface_rect(w, s)
    pad = min(
        s["padding"] + s["border"], min(rect[2] - rect[0], rect[3] - rect[1]) // 4
    )
    return (
        rect[0] + pad,
        rect[1] + pad,
        rect[2] - rect[0] - 2 * pad + 1,
        rect[3] - rect[1] - 2 * pad + 1,
    )


def video_crop(s):
    return media.Crop(s["zoom"] / 100, s["pan_x"] / 10000, s["pan_y"] / 10000)


def surface(w, s, paper=None):
    """Paint once per tile. Only the shadow and rounded mask use grayscale buffers."""
    width, height = w["width"], w["height"]
    shadow = min(s["shadow"], min(width, height) // 7)
    rect = surface_rect(w, s)
    radius = min(s["radius"], (rect[2] - rect[0]) // 2, (rect[3] - rect[1]) // 2)
    im = Image.new("RGBA", (width, height))
    if shadow and not w.get("_foreground_only"):
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).rounded_rectangle(
            (rect[0], 2 * shadow, rect[2], height - shadow - 1), radius, fill=158
        )
        im.putalpha(mask.filter(ImageFilter.GaussianBlur(shadow * 0.7)))
    if w["background_opacity"]:
        alpha = round(255 * w["background_opacity"])
        if paper is not None:
            layer = paper.fit(im.size, rect, radius, alpha, media.paper_crop(w))
            if shadow:
                im.alpha_composite(layer)
            else:
                im = layer.copy()
        elif s["gradient"] == "none":
            ImageDraw.Draw(im).rounded_rectangle(
                rect, radius, fill=(*ImageColor.getrgb(s["fill"]), alpha)
            )
        else:
            mask = Image.new("L", im.size)
            ImageDraw.Draw(mask).rounded_rectangle(rect, radius, fill=alpha)
            # A 2-pixel ramp avoids a full-size RGB gradient lookup table.
            horizontal = s["gradient"] == "horizontal"
            ramp = Image.new("RGB", (2, 1) if horizontal else (1, 2))
            ramp.putdata([ImageColor.getrgb(s[k]) for k in ("fill", "end")])
            layer = ramp.resize(im.size, Image.Resampling.BILINEAR)
            layer.putalpha(mask)
            if shadow:
                im.alpha_composite(layer)
            else:
                im = layer
    if s["border"] and s["border_opacity"]:
        ImageDraw.Draw(im).rounded_rectangle(
            rect,
            radius,
            outline=(
                *ImageColor.getrgb(s["outline"]),
                round(s["border_opacity"] * 2.55),
            ),
            width=min(s["border"], min(width, height) // 8),
        )
    return im, rect


def clip_box(w, s, source):
    """Place a clip frame of the given size in its widget: origin, size, affine, mask."""
    x, y, *box = content_box(w, s)
    pad = x - surface_rect(w, s)[0]
    dx, dy, dw, dh = media.geometry(source, box, video_crop(s), s["fit"])
    # Transform only visible pixels, even when zoomed to 800%.
    if dw < 1:
        dx, dw = min(box[0] - 1, round(dx)), 1
    if dh < 1:
        dy, dh = min(box[1] - 1, round(dy)), 1
    left = max(0, round(dx))
    top = max(0, round(dy))
    right = min(box[0], max(left + 1, round(dx + dw)))
    bottom = min(box[1], max(top + 1, round(dy + dh)))
    sx, sy = source[0] / dw, source[1] / dh
    mask = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(mask).rounded_rectangle(
        (-left, -top, box[0] - left - 1, box[1] - top - 1),
        min(max(0, s["radius"] - pad), min(box) // 2),
        fill=255,
    )
    affine = (sx, 0, (left - dx) * sx, 0, sy, (top - dy) * sy)
    return (x + left, y + top), mask.size, affine, mask


def clip_scale(frame, size, affine):
    sx, _, x, _, sy, y = affine
    if (
        abs(sx - 1) * size[0] < 1
        and abs(sy - 1) * size[1] < 1
        and frame.width >= size[0]
        and frame.height >= size[1]
    ):
        # Already at the displayed scale, so cut out the visible part.
        x = max(0, min(frame.width - size[0], round(x)))
        y = max(0, min(frame.height - size[1], round(y)))
        return frame.crop((x, y, x + size[0], y + size[1]))
    return frame.transform(
        size, Image.Transform.AFFINE, affine, resample=Image.Resampling.BILINEAR
    )


def clip_parts(w, source, paper=None):
    """Split a clip widget into a fixed surface and the area each frame replaces.

    Matches tile() for an available frame, without repainting the surface."""
    s = styles.DEFAULTS | w["style"]
    im, _ = surface(w, s, paper)
    origin, size, affine, mask = clip_box(w, s, source)
    im.paste((0, 0, 0, 0), (*origin, origin[0] + size[0], origin[1] + size[1]), mask)
    if w["opacity"] != 1:
        fade = [round(v * w["opacity"]) for v in range(256)]
        im.putalpha(im.getchannel("A").point(fade))
        mask = mask.point(fade)
    if mask.getextrema() == (255, 255):
        mask = None
    return im, (w["x"] + origin[0], w["y"] + origin[1]), size, affine, mask


def level_parts(w, paper=None):
    """Split a levels widget into a fixed surface and the area its bars are drawn on."""
    s = styles.DEFAULTS | w["style"]
    im, _ = surface(w, s, paper)
    box = content_box(w, s)
    s["font"] = font_key(w) or s["font"]
    music.draw_label(im, box, w, s, w["accent"])
    x, y, *size = music.meter_box(w, box)
    return fade(im, w), (w["x"] + x, w["y"] + y), tuple(size)


def bars(w, size, values):
    s = styles.DEFAULTS | w["style"]
    return fade(music.meter(size, s, values.get("levels"), w["accent"]), w)


def fade(im, w):
    if w["opacity"] != 1:
        im.putalpha(im.getchannel("A").point(lambda v: round(v * w["opacity"])))
    return im


def styled(w, values):
    paper = values.get("_papers", {}).get(w.get("paper"))
    if w["style"].get("kind") == "levels":
        # The panel draws the same two layers, so they look the same there.
        im, (x, y), size = level_parts(w, paper)
        im.alpha_composite(bars(w, size, values), (x - w["x"], y - w["y"]))
        return im
    s = styles.DEFAULTS | w["style"]
    s["font"] = font_key(w) or s["font"]
    im, rect = surface(w, s, paper)
    d = ImageDraw.Draw(im)
    x, y, width, height = content_box(w, s)
    a, b = width - 1, height - 1
    src = w["source"]
    value = units.reading(w, values)
    v = styles.number(src, value)
    display = str(value) + ("%" if type(value) is int else "")
    if s["unit"] and v is not None:
        display = styles.measured(value, s["unit"])
    accent = styles.tint(s, v, w["accent"])
    kind = s["kind"]
    if kind == "auto":
        kind = "text" if src == "text" else ("bar" if type(value) is int else "value")
    plain = not s["show_value"]
    if kind in styles.GRAPHICS and not s["show_graphic"]:
        # Without its picture a widget is a number, or only its label.
        kind = "text" if plain else "value"
    frac = 0 if v is None else styles.share(s, v)
    align = {"left": 0, "center": 0.5, "right": 1}[s["align"]]

    def text(content, cy, n, color, space=a, center=False):
        if not content or not s["text_opacity"]:
            return
        size = max(1, min(240, int(n)))

        def face(n):
            return font(n, s["font"], s["weight"])

        f = face(size)
        if f.getlength(content) > space:
            size = max(1, int(size * space / f.getlength(content)))
            f = face(size)
        # The dashboard check asks how large the text came out.
        if "_sizes" in values:
            values["_sizes"].append(size)
        left, top, right, bottom = f.getbbox(content)
        tx = x + (a - right + left) * (0.5 if center else align) - left
        ty = y + cy - (bottom + top) / 2
        if s["text_opacity"] == 100:
            d.text((tx, ty), content, font=f, fill=color)
        else:
            ink = Image.new(
                "RGBA", (max(1, right - left + 2), max(1, bottom - top + 2))
            )
            ImageDraw.Draw(ink).text(
                (1 - left, 1 - top),
                content,
                font=f,
                fill=(*ImageColor.getrgb(color), round(s["text_opacity"] * 2.55)),
            )
            im.alpha_composite(ink, (round(tx + left - 1), round(ty + top - 1)))

    size = s["font_size"] or b
    if kind in styles.MEDIA:
        frame = values.get("_clips", {}).get(w.get("clip"))
        if frame is None:
            text("Choose photos" if kind == "photo" else "Choose video", b * 0.5, min(b * 0.35, size), accent)
        else:
            origin, size_px, affine, mask = clip_box(w, s, frame.size)
            im.paste(clip_scale(frame, size_px, affine), origin, mask)
    elif kind == "terminal":
        screen = values.get("terminal")
        if isinstance(screen, dict):
            terminal.draw(d, (x, y, width, height), screen, s, accent)
    elif kind == "playing":
        track = (values.get("playing") or {}).get(w.get("player", ""))
        music.draw_track(im, (x, y, width, height), w, s, track, accent)
    elif kind in styles.BOARDS:
        boards.draw(im, (x, y, width, height), w, s, values, accent)
    elif kind == "text":
        text(w["label"], b * 0.5, min(b * 0.75, size), accent)
    elif kind == "gauge":
        diameter = max(10, int(min(a, b * 1.08)))
        left = x + (a - diameter) // 2
        top = y
        stroke = min(s["stroke"], max(1, diameter // 6))
        box = (left, top, left + diameter - 1, top + diameter - 1)
        d.arc(box, 135, 405, fill=s["track"], width=stroke)
        if frac:
            d.arc(box, 135, 135 + 270 * frac, fill=accent, width=stroke)
        inner = diameter * 0.74 - 2 * stroke
        if plain:
            text(w["label"], diameter * 0.5, min(size, diameter * 0.17), accent, inner, True)
        else:
            text(
                display,
                diameter * 0.47,
                min(size, diameter * 0.215),
                s["foreground"],
                inner,
                True,
            )
            text(
                w["label"], diameter * 0.69, diameter * 0.085, accent, diameter * 0.63, True
            )
    elif src == "datetime":
        shown, day = units.together(w, values)
        top = b * 0.18 if w["label"] else 0
        height = b - top
        text(w["label"], b * 0.08, b * 0.13, accent)
        text(day, top + height * 0.19, min(size * 0.5, height * 0.23), accent)
        text(shown, top + height * (0.66 if day else 0.5), min(size, height * 0.56), s["foreground"])
    else:
        if plain and kind == "bar":
            # The label takes the place of the number.
            text(w["label"], b * 0.4, min(size, b * 0.43), accent)
        else:
            text(w["label"], b * 0.12, b * 0.145, accent)
        if not plain or kind == "value":
            text(
                display,
                b * (0.405 if kind == "graph" else 0.57),
                min(size, b * (0.29 if kind == "graph" else 0.43)),
                s["foreground"],
            )
        if kind == "bar":
            thick = min(max(1, int(b * 0.13)), s["stroke"])
            # Alone in the widget, the bar sits in the middle.
            low = y + (b + thick) // 2 if plain and not w["label"] else y + b
            for ratio, ink in ((1, s["track"]), (frac, accent)):
                if ratio:
                    d.rounded_rectangle(
                        (x, low - thick, x + max(1, int(a * ratio)), low),
                        thick // 2,
                        fill=ink,
                    )
        if kind == "graph":
            history = values.get("_history", {}).get(src, (v,))[-s["history"] :]
            d.line((x, y + b, x + a, y + b), fill=s["track"])
            tall = b * (0.36 if not plain else 0.72 if w["label"] else 0.96)
            prev = None
            for i, sample in enumerate(history):
                if sample is None:
                    prev = None
                    continue
                px = x + a - round(a * (len(history) - i - 1) / (s["history"] - 1))
                py = y + b - round(tall * styles.share(s, sample))
                if prev:
                    d.line(
                        (prev, (px, py)),
                        fill=accent,
                        width=min(s["stroke"], max(1, b // 30)),
                    )
                else:
                    d.ellipse((px - 1, py - 1, px + 1, py + 1), fill=accent)
                prev = (px, py)
    return fade(im, w)
