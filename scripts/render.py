#!/usr/bin/env python3
"""Render curated travel carousels into publication-ready 1080x1350 JPEGs.

This is a DESIGN renderer, not a photo researcher or an accuracy verifier.
Only feed it reviewed manifests whose photo source pages and facts were checked.
It never publishes posts, pays for APIs, or uses generated landscape images.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.media_source import acquire, digest, https_url
from scripts.render_output import output_root, staged_output
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "content" / "posts"
OUTPUT = output_root(ROOT / "media")
SIZE = (1080, 1350)
ALLOWED_HOSTS = {"images.unsplash.com", "images.pexels.com", "upload.wikimedia.org", "thumb.wikimedia.org", "live.staticflickr.com"}
REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"


def font(size, path=BOLD):
    return ImageFont.truetype(path, size)


def lines_to_fit(draw, message, face, width, max_lines=4):
    words = str(message).strip().split()
    lines, line = [], ""
    for word in words:
        if draw.textbbox((0, 0), word, font=face)[2] > width:
            raise ValueError(f"Unbroken text exceeds layout width: {word!r}")
        candidate = f"{line} {word}".strip()
        if draw.textbbox((0, 0), candidate, font=face)[2] <= width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        raise ValueError(f"Text too long to fit cleanly: {message!r}")
    return lines


def text_block(draw, text, xy, face, max_width, spacing=12, max_lines=4):
    x, y = xy
    result = lines_to_fit(draw, text, face, max_width, max_lines)
    ascent, descent = face.getmetrics()
    row_height = ascent + descent + spacing
    for part in result:
        draw.text((x + 2, y + 3), part, font=face, fill=(0, 0, 0, 110), stroke_width=0)
        draw.text((x, y), part, font=face, fill=(251, 249, 243, 255))
        y += row_height
    return y


def gradient_overlay(image):
    overlay = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    layer = ImageDraw.Draw(overlay)
    for y in range(SIZE[1]):
        top = round(132 * max(0, 1 - y / 370))
        bottom = round(215 * max(0, (y - 640) / 710))
        layer.line(((0, y), (SIZE[0], y)), fill=(9, 18, 20, max(top, bottom)))
    return Image.alpha_composite(image.convert("RGBA"), overlay)


def acquire_photo(item):
    url = item["image_url"]
    https_url(item.get("source_page", ""))
    if item.get("license") not in ("Unsplash License", "Pexels License", "CC BY 2.0", "CC BY 4.0", "CC BY-SA 4.0", "CC0 1.0"):
        raise ValueError("Unverified or unsupported image licence")
    if any(not item.get(key, "").strip() for key in ("photographer", "alt", "subject")):
        raise ValueError("Missing photographer, description, or independently labelled subject")

    def decode(path):
        with Image.open(path) as source:
            # Multi-picture JPEGs can contain a primary photo and auxiliary exposures.
            # Pillow opens the primary image at frame zero.
            if source.format not in {"JPEG", "MPO", "PNG", "WEBP", "TIFF", "AVIF"} or (
                source.format != "MPO" and getattr(source, "is_animated", False)
            ):
                raise ValueError(f"Source must be a supported still photograph (received {source.format})")
            original = ImageOps.exif_transpose(source)
            if original.width < 1000 or original.height < (600 if item.get("layout") == "landscape" else 850):
                raise ValueError(f"Source image too small: {original.size} ({url})")
            return original.convert("RGB")

    _, sha, photo = acquire(url, ALLOWED_HOSTS, "image", 22_000_000, decode)
    return photo, sha


def editorial_text(draw, message, xy, face, width, fill, max_lines=5, gap=8):
    """Measured editorial text; never shrink body text to squeeze in weak copy."""
    x, y = xy
    rows = lines_to_fit(draw, message, face, width, max_lines)
    a, b = face.getmetrics()
    for row in rows:
        draw.text((x, y), row, font=face, fill=fill)
        y += a + b + gap
    return y


def draw_editorial(source, post, item, index, count):
    cream, ink, accent = (248, 244, 233), (22, 43, 43), (149, 85, 53)
    layout = item.get("layout", "story")
    photo_height = 430 if layout == "itinerary" else 780
    focus = (float(item.get("focus_x", .5)), float(item.get("focus_y", .5)))
    if layout == "cta":
        canvas = gradient_overlay(ImageOps.fit(source, SIZE, centering=focus)).convert("RGB")
        d = ImageDraw.Draw(canvas)
        d.text((72, 62), "YOUR TRAVEL ATLAS", font=font(30), fill=cream)
        d.line((72, 117, 1008, 117), fill=cream, width=2)
        d.text((72, 145), f"ISSUE {post['issue']:03d}  /  {index+1:02d}/{count:02d}", font=font(22, REGULAR), fill=cream)
        d.text((72, 825), "KEEP YOUR CURIOSITY CLOSE", font=font(24), fill=cream)
        y = editorial_text(d, "FILL YOUR FEED WITH WONDER.", (68, 885), font(78, SERIF), 936, cream, 3)
        y = editorial_text(d, "Follow @yourtravelatlas for beautiful places and the details that turn them into real plans.", (72, y + 25), font(30, REGULAR), 920, cream, 3)
        if y > 1252:
            raise ValueError("Closing-card text overlaps footer")
    else:
        canvas = Image.new("RGB", SIZE, cream)
        pic = ImageOps.fit(source, (1080, photo_height), method=Image.Resampling.LANCZOS, centering=focus)
        canvas.paste(pic, (0, 0))
        shade = Image.new("RGBA", SIZE, (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for y in range(260):
            sd.line((0, y, 1080, y), fill=(8, 24, 24, round(145 * (1-y/260))))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), shade).convert("RGB")
        d = ImageDraw.Draw(canvas)
        d.text((72, 62), "YOUR TRAVEL ATLAS", font=font(30), fill=cream)
        d.line((72, 117, 1008, 117), fill=cream, width=2)
        d.text((72, 145), f"ISSUE {post['issue']:03d}", font=font(22, REGULAR), fill=cream)
        d.text((905, 145), f"{index+1:02d}/{count:02d}", font=font(22), fill=cream)
        if item.get("date_label"):
            label = item["date_label"].upper()
            f = font(26)
            w = d.textbbox((0, 0), label, font=f)[2]
            if w > 904:
                raise ValueError("Event date label is too long")
            d.rectangle((72, 210, 104+w, 264), fill=cream)
            d.text((88, 219), label, font=f, fill=ink)
        if item.get("photo_note"):
            note = item["photo_note"]
            nf = font(19, REGULAR)
            if d.textbbox((0,0), note, font=nf)[2] > 936:
                raise ValueError("Historical/context photo note is too long")
            d.rectangle((0, photo_height-49, 1080, photo_height), fill=ink)
            d.text((72, photo_height-36), note, font=nf, fill=cream)
        y = photo_height + 24
        d.text((72, y), item["kicker"].upper(), font=font(23), fill=accent)
        y += 42
        title = item["heading"].upper()
        for size in (54, 50, 46, 42):
            face = font(size, SERIF)
            if d.textbbox((0, 0), title, font=face)[2] <= 936:
                break
        else:
            raise ValueError("Editorial heading must fit on one readable line")
        y = editorial_text(d, title, (68, y), face, 936, ink, 1) + 15
        if layout == "itinerary":
            for stop in item["stops"]:
                d.line((72, y, 1008, y), fill=(196, 191, 177), width=1)
                y += 18
                y = editorial_text(d, stop["label"].upper(), (72, y), font(23), 936, accent, 1) + 7
                y = editorial_text(d, stop["text"], (72, y), font(29, REGULAR), 936, ink, 3) + 19
        else:
            y = editorial_text(d, item["body"], (72, y), font(30, REGULAR), 936, ink, 5)
        if item.get("detail"):
            y += 17
            y = editorial_text(d, item["detail"], (72, y), font(24), 936, accent, 2, 5)
        limit = 1225 if item.get("credit_line") else 1250
        if y > limit:
            raise ValueError(f"Editorial slide {index+1} overlaps credit/footer: {y} > {limit}")
        if item.get("credit_line"):
            editorial_text(d, item["credit_line"], (72, 1238), font(17, REGULAR), 936, ink, 1)
    d.line((72, 1276, 1008, 1276), fill=cream if layout == "cta" else ink, width=2)
    d.text((72, 1293), "WANDER FURTHER   /   @YOURTRAVELATLAS", font=font(17), fill=cream if layout == "cta" else ink)
    return canvas


def visible_words(item):
    """Count all editorial overlay words, excluding discreet brand/issue marks."""
    return " ".join(str(item.get(k, "")) for k in
                    ("heading", "body", "date_label", "photo_note", "detail", "kicker")).split()


def draw_landscape(source, post, item):
    """Retain a wide transport subject without a destructive portrait crop."""
    cream = (252,249,241)
    canvas = Image.new("RGB", SIZE, (15,32,36))
    scaled_height = round(source.height * 1080 / source.width)
    if not 600 <= scaled_height <= 850:
        raise ValueError("Landscape page requires a meaningful wide photograph")
    canvas.paste(source.resize((1080,scaled_height),Image.Resampling.LANCZOS),(0,0))
    d=ImageDraw.Draw(canvas)
    if len(visible_words(item)) > 30:
        raise ValueError("Supporting slides have an absolute 30-word overlay maximum")
    y=scaled_height+35
    y=editorial_text(d,item.get("date_label",""),(72,y),font(20),936,cream,1)+15
    y=editorial_text(d,item["heading"],(72,y),font(52,SERIF),936,cream,1)+12
    y=editorial_text(d,item["body"],(72,y),font(32,REGULAR),936,cream,3)
    if y>1230:raise ValueError("Landscape copy overlaps brand")
    d.text((72,1270),"@yourtravelatlas",font=font(20,REGULAR),fill=cream)
    if item.get("credit_line"):
        editorial_text(d,item["credit_line"],(72,1305),font(16,REGULAR),936,cream,1)
    return canvas

def draw_discovery(source, post, item, index, count):
    """Photo-first v6: one promise; concise specific copy; no brochure panels."""
    cream = (252, 249, 241)
    focus = tuple(float(item.get(k, .5)) for k in ("focus_x", "focus_y"))
    canvas = ImageOps.fit(source, SIZE, method=Image.Resampling.LANCZOS, centering=focus).convert("RGBA")
    overlay = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    shade = ImageDraw.Draw(overlay)
    for y in range(1350):
        top = round(65 * max(0, 1-y/180))
        bottom = round(225 * max(0, min(1, (y-730)/590)))
        shade.line((0,y,1080,y), fill=(8,17,20,max(top,bottom)))
    canvas = Image.alpha_composite(canvas, overlay).convert("RGB")
    d = ImageDraw.Draw(canvas)
    if index == 0:
        title = post["headline"]
        face = font(86, SERIF)
        rows = lines_to_fit(d,title,face,936,3)
        a,b = face.getmetrics(); h=a+b+5
        y=1198-len(rows)*h
        if y < 800: raise ValueError("Cover hook obscures too much of the photograph")
        # Optional small country label, requested after the first Amalfi pilot.
        # Only new source briefs set this; do not silently change already-published archives.
        country = str(post.get("cover_country", "")).strip().upper()
        if country:
            if len(country)>35: raise ValueError("Cover country label is too long")
            editorial_text(d,country,(74,y-58),font(28,REGULAR),936,cream,1,3)
        editorial_text(d,title,(72,y),face,936,cream,3,5)
    elif item.get("layout") == "cta":
        y=editorial_text(d,"Fill your feed with wonder.",(72,885),font(74,SERIF),936,cream,2,5)
        y=editorial_text(d,"Follow @yourtravelatlas for beautiful places and the details that turn them into real plans.",(72,y+24),font(30,REGULAR),900,cream,3,6)
        if y > 1234: raise ValueError("Closing-card text overlaps brand mark")
    else:
        if len(visible_words(item)) > 30:
            raise ValueError("Supporting slides have an absolute 30-word overlay maximum")
        bodyface=font(34,REGULAR); titleface=font(56,SERIF)
        body = " ".join(x for x in (item["body"], item.get("detail", "")) if x) if post.get("editorial_version", 0) >= 7 else item["body"]
        rows=lines_to_fit(d,body,bodyface,936,4)
        titles=lines_to_fit(d,item["heading"],titleface,936,2)
        a,b=bodyface.getmetrics(); ta,tb=titleface.getmetrics()
        labels = ("kicker", "date_label", "photo_note") if post.get("editorial_version", 0) >= 7 else ("date_label", "photo_note")
        note=" · ".join(item.get(k,"") for k in labels if item.get(k))
        block=len(rows)*(a+b+7)+len(titles)*(ta+tb+5)+17+(38 if note else 0)
        y=1210-block
        if y < 830: raise ValueError("Supporting copy obscures too much of the photograph")
        if note:
            y=editorial_text(d,note,(72,y),font(20),936,cream,1,4)+10
        y=editorial_text(d,item["heading"],(72,y),titleface,936,cream,2,5)+17
        y=editorial_text(d,body,(72,y),bodyface,936,cream,4,7)
        if y > 1220: raise ValueError("Discovery copy overlaps brand mark")
    d.text((72,1270),"@yourtravelatlas",font=font(20,REGULAR),fill=cream)
    issue="" if post.get("editorial_version", 0) >= 7 or post.get("public_numbers") is False else f"ISSUE {post['issue']:03d}"
    width=d.textbbox((0,0),issue,font=font(17,REGULAR))[2]
    d.text((1008-width,1273),issue,font=font(17,REGULAR),fill=cream)
    if item.get("credit_line"):
        editorial_text(d,item["credit_line"],(72,1305),font(16,REGULAR),936,cream,1)
    return canvas


def draw_collection(source, post, item, index, count):
    """Formal photograph-led destination collection; independent public numbering."""
    cream = (252, 248, 235, 255)
    focus = tuple(float(item.get(k, .5)) for k in ("focus_x", "focus_y"))
    canvas = gradient_overlay(ImageOps.fit(source, SIZE, method=Image.Resampling.LANCZOS, centering=focus))
    d = ImageDraw.Draw(canvas)
    d.text((72, 62), "YOUR TRAVEL ATLAS", font=font(30), fill=cream)
    d.line((72, 117, 1008, 117), fill=cream, width=2)
    d.text((72, 145), "TRAVEL DISCOVERY COLLECTION", font=font(20, REGULAR), fill=cream)
    d.text((905, 145), f"{index+1:02d}/{count:02d}", font=font(22), fill=cream)
    if index == 0:
        title = post["headline"].upper()
        face = font(72, SERIF)
        rows = lines_to_fit(d, title, face, 936, 3)
        a, b = face.getmetrics()
        y = 1190 - len(rows) * (a+b+8)
        destination = (post.get("cover_country") or post["category"].split("/")[0]).strip().upper()
        if y < 820:
            raise ValueError("Collection hook obscures too much of the photograph")
        editorial_text(d, destination, (72, y-85), font(40), 936, cream, 1)
        editorial_text(d, title, (68, y), face, 936, cream, 3)
    elif item.get("layout") == "cta":
        y = editorial_text(d, "Fill your feed with wonder.", (72, 875), font(72, SERIF), 936, cream, 2)
        y = editorial_text(d, "Follow @yourtravelatlas for beautiful places and the details that turn them into real plans.", (72, y+24), font(30, REGULAR), 936, cream, 3)
        if y > 1250:
            raise ValueError("Collection closing card overlaps footer")
    else:
        if len(visible_words(item)) > 30:
            raise ValueError("Supporting slides have an absolute 30-word overlay maximum")
        heading, body = item["heading"].upper(), item["body"]
        labels = " · ".join(item.get(k, "") for k in ("kicker", "date_label", "photo_note") if item.get(k))
        body = " ".join(x for x in (body, item.get("detail", "")) if x)
        hf, bf = font(58, SERIF), font(32, REGULAR)
        hr, br = lines_to_fit(d, heading, hf, 936, 2), lines_to_fit(d, body, bf, 936, 4)
        ha, hb = hf.getmetrics(); ba, bb = bf.getmetrics()
        y = 1220 - len(hr)*(ha+hb+8) - len(br)*(ba+bb+8) - 20 - (45 if labels else 0)
        if y < 800:
            raise ValueError("Collection copy obscures too much of the photograph")
        if labels:
            y = editorial_text(d, labels.upper(), (72, y), font(22), 936, cream, 1)+12
        y = editorial_text(d, heading, (68, y), hf, 936, cream, 2)+20
        y = editorial_text(d, body, (72, y), bf, 936, cream, 4)
        if y > 1221:
            raise ValueError("Collection copy overlaps footer")
    if item.get("credit_line"):
        editorial_text(d, item["credit_line"], (72, 1245), font(16, REGULAR), 936, cream, 1)
    d.line((72, 1276, 1008, 1276), fill=cream, width=2)
    d.text((72, 1293), "@YOURTRAVELATLAS", font=font(17), fill=cream)
    return canvas.convert("RGB")


def validate_editorial(post):
    if post.get("editorial_version", 0) >= 7:
        if post.get("content_type") not in ("collection", "discovery"):
            raise ValueError("V7 requires explicit collection or discovery content_type")
        if any(s.get("layout") not in ("cover", "photo", "cta", "landscape", "brand_end") for s in post["slides"]):
            raise ValueError("V7 uses cover, photo, landscape and cta layouts; dense itinerary panels are unsupported")
    if post.get("editorial_version", 0) < 6:
        if post.get("issue") == 1:
            return  # Preserve the already published, frozen launch issue.
        raise ValueError("New/unpublished carousels require editorial_version >= 6")
    if not post.get("format") or not post.get("slide_count_rationale"):
        raise ValueError("Missing format-specific treatment or slide-count decision")
    if not 5 <= len(post["slides"]) <= 10:
        raise ValueError("New carousels need 5–10 intentional pages including a closing card")
    if len(post["caption"]) > 2200:
        raise ValueError("Instagram caption exceeds 2200 characters")
    # Closed-loop QA preflight: every contributor must be credited in the final public caption.
    # Unsplash/Pexels may not require it by licence, but Atlas editorial standards do.
    if post.get("editorial_version", 0) >= 7:
        public_caption = post.get("caption", "").casefold()
        for i, slide in enumerate(post["slides"]):
            if slide.get("layout") == "brand_end": continue  # credits cover the reused triptych source photos
            photographer = slide.get("photographer", "").strip()
            if not photographer or photographer.casefold() not in public_caption:
                raise ValueError(f"Slide {i+1} photographer is missing from public caption credits")

    if post.get("editorial_version", 0) >= 8:
        if not 8 <= len(post["slides"]) <= 10 or not post.get("cover_country", "").strip():
            raise ValueError("New carousels require 8–10 slides and a geographic cover kicker")
        if post["slides"][0].get("layout") != "cover" or any(
            slide.get("layout") == "cover" for slide in post["slides"][1:]
        ):
            raise ValueError("Carousel requires exactly one opening cover")

    ctas=sum(s.get("layout") == "cta" for s in post["slides"])
    if post["slides"][-1].get("layout") == "brand_end":
        if ctas:
            raise ValueError("Scenic closing card cannot be combined with a legacy CTA")
    elif post.get("editorial_version", 0) >= 8:
        raise ValueError("New carousels require a final scenic brand_end")
    elif post.get("no_cta") is True:
        if ctas: raise ValueError("No filler CTA requested; use meaningful visual pages")
    elif post["slides"][-1].get("layout") != "cta" or ctas != 1:
        raise ValueError("Exactly one standard closing card must finish legacy carousels")
    for i, slide in enumerate(post["slides"]):
        if slide.get("layout") == "brand_end":
            if i != len(post["slides"])-1: raise ValueError("Branded end page must be the last carousel slide")
            continue
        if 0 < i < len(post["slides"])-1 and len(visible_words(slide)) > 30:
            raise ValueError("Supporting slides have an absolute 30-word overlay maximum")
        for field in ("reader_value", "image_context", "specific_detail", "distinct_contribution"):
            if len(slide.get("review", {}).get(field, "").strip()) < 35:
                raise ValueError(f"Slide {i+1} lacks substantive {field} review")
        # Rejection-loop preflight: catch absent/untraceable activity sources before any network downloads.
        activity = slide.get("activity_source", "")
        if not activity.startswith("https://") or activity not in post.get("fact_sources", []):
            raise ValueError(f"Slide {i+1} lacks a traceable activity_source included in fact_sources")
        refs = slide.get("fact_checks", [])
        if not refs or any(ref not in post["fact_sources"] for ref in refs):
            raise ValueError(f"Slide {i+1} has no valid claim-source ledger")
        if 0 < i < len(post["slides"])-1 and slide.get("layout") != "itinerary" and not slide.get("body"):
            raise ValueError("Supporting slides require valuable on-image detail")
        if slide.get("event_status") and (not slide.get("event_status") or not slide.get("date_label")):
            raise ValueError("Events require dates and confirmed/recurring status")
        if slide["license"].startswith("CC "):
            if not all(slide.get(k, "").strip() for k in ("license_url", "credit_line", "changes")):
                raise ValueError("Creative Commons images require attribution, licence and changes")
            https_url(slide["license_url"])


def draw_slide(source, post, item, index, count):
    if item.get("layout") == "brand_end":
        # Layout preflight uses the same input photo three times; build() uses three distinct originals.
        return draw_brand_end([source,source,source])
    if item.get("layout") == "landscape":
        return draw_landscape(source, post, item)
    if post.get("editorial_version", 0) >= 7:
        if post.get("content_type") == "collection":
            return draw_collection(source, post, item, index, count)
        if post.get("content_type") != "discovery":
            raise ValueError("V7 requires explicit collection or discovery content_type")
    if post.get("editorial_version", 0) >= 6:
        return draw_discovery(source, post, item, index, count)
    if post.get("editorial_version", 0) >= 5 and index > 0:
        return draw_editorial(source, post, item, index, count)
    crop_y = min(1.0, max(0.0, float(item.get("focus_y", 0.5))))
    img = ImageOps.fit(source, SIZE, method=Image.Resampling.LANCZOS, centering=(0.5, crop_y))
    canvas = gradient_overlay(img)
    d = ImageDraw.Draw(canvas)
    cream = (252, 248, 235, 255)
    muted = (215, 218, 211, 255)
    d.text((72, 62), "YOUR TRAVEL ATLAS", font=font(30), fill=cream)
    d.line((72, 117, 1008, 117), fill=cream, width=2)
    d.text((72, 145), f"ISSUE {post['issue']:03d}", font=font(23, REGULAR), fill=cream)
    d.text((905, 145), f"{index+1:02d}/{count:02d}", font=font(22), fill=cream)

    if index == 0:
        # Hero hierarchy: small location, BIG inspirational promise, small supporting line.
        # Anchor the bottom of the hook to the same visual baseline for short and long titles.
        headline = post["headline"].upper()
        for size in (78, 74, 70, 66, 62, 58):
            face = font(size, SERIF)
            try:
                title_lines = lines_to_fit(d, headline, face, 945, max_lines=3)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"Cover headline too long for a beautiful layout: {headline}")
        ascent, descent = face.getmetrics()
        line_height = ascent + descent + 8
        title_y = 1172 - (len(title_lines) * line_height)
        # Location must be immediately legible in the mobile feed: an explicit
        # large destination line above a smaller trip-type / regional label.
        category_y = title_y - 110
        if category_y < 685:
            raise ValueError("Cover typography collides with the hero image")
        location, _, genre = post["category"].partition("/")
        location = location.strip().upper()
        genre = genre.strip().upper()
        location_face = None
        for dest_size in (46, 43, 40, 37, 34, 31):
            candidate = font(dest_size)
            if d.textbbox((0, 0), location, font=candidate)[2] <= 935:
                location_face = candidate
                break
        if location_face is None:
            raise ValueError(f"Destination label is too long: {location}")
        d.text((72, category_y), location, font=location_face, fill=cream)
        if genre:
            if d.textbbox((0, 0), genre, font=font(25, REGULAR))[2] > 935:
                raise ValueError(f"Trip-type label is too long: {genre}")
            d.text((72, category_y + 54), genre, font=font(25, REGULAR), fill=muted)
        title_end = text_block(d, headline, (68, title_y), face, 945, spacing=8, max_lines=3)
        if title_end > 1173:
            raise ValueError("Cover headline exceeds its allocated space")
        dek = lines_to_fit(d, post["dek"], font(27, REGULAR), 935, max_lines=2)
        if len(dek) > 1:
            raise ValueError("Cover supporting line should be concise and one line")
        d.text((72, 1189), dek[0], font=font(27, REGULAR), fill=cream)
    else:
        d.text((72, 990), item["kicker"].upper(), font=font(25), fill=muted)
        y = text_block(d, item["heading"].upper(), (68, 1040), font(62, SERIF), 935, spacing=6, max_lines=2)
        text_block(d, item["tip"], (72, y + 10), font(34, REGULAR), 915, spacing=8, max_lines=2)

    d.line((72, 1276, 1008, 1276), fill=(245, 242, 233, 170), width=2)
    d.text((72, 1293), "WANDER FURTHER   /   @YOURTRAVELATLAS", font=font(17), fill=cream)
    return canvas.convert("RGB")


def draw_brand_end(photos):
    """Scenic triptych built only from already licensed photographs in this same post."""
    if len(photos)<3: raise ValueError("Brand ending needs at least three source photographs")
    selection=(photos[0],photos[len(photos)//2],photos[-1])
    collage=Image.new("RGB",SIZE,(20,29,32))
    for i,source in enumerate(selection):
        part=ImageOps.fit(source.convert("RGB"),(360,1350),method=Image.Resampling.LANCZOS)
        collage.paste(part,(360*i,0))
    tint=Image.new("RGBA",SIZE,(10,19,20,0))
    t=ImageDraw.Draw(tint)
    for y in range(1350):
        alpha=round(65+min(175,max(0,(y-460)/820*175)))
        t.line((0,y,1080,y),fill=(7,15,20,alpha))
    collage=Image.alpha_composite(collage.convert("RGBA"),tint).convert("RGB")
    d=ImageDraw.Draw(collage)
    ivory=(255,251,243)
    d.text((72,105),"YOUR TRAVEL ATLAS",font=font(31,REGULAR),fill=ivory,stroke_width=1,stroke_fill=(15,19,25))
    d.line((72,165,1008,165),fill=ivory,width=2)
    d.text((72,881),"FILL YOUR FEED",font=font(88,SERIF),fill=ivory,stroke_width=1,stroke_fill=(18,27,33))
    d.text((72,994),"WITH WONDER.",font=font(89,SERIF),fill=ivory,stroke_width=1,stroke_fill=(18,27,33))
    d.text((72,1150),"New places. Real experiences. More to discover.",font=font(29,REGULAR),fill=ivory)
    d.text((72,1262),"@yourtravelatlas",font=font(26,REGULAR),fill=ivory)
    return collage


def build(path):
    post = json.loads(path.read_text(encoding="utf-8"))
    required = ("issue", "slug", "headline", "dek", "category", "caption", "slides", "fact_sources", "editorial_intent", "share_reason")
    for key in required:
        if not post.get(key):
            raise ValueError(f"Missing {key} in {path}")
    if not isinstance(post["issue"], int) or not re.fullmatch(r"[0-9]{3}-[a-z0-9-]+", post["slug"]):
        raise ValueError("Invalid issue number or slug")
    if not 5 <= len(post["slides"]) <= 10:
        raise ValueError("Each carousel must contain 5–10 intentional slides")
    if len(post["fact_sources"]) < 2:
        raise ValueError("Fact-check provenance needs at least two credible source URLs")
    if len(post["editorial_intent"].strip()) < 45 or len(post["share_reason"].strip()) < 45:
        raise ValueError("An issue needs a specific editorial intent and reason friends would share it")
    if any(not url.startswith("https://") for url in post["fact_sources"]):
        raise ValueError("Fact sources must have inspectable HTTPS URLs")
    urls = [x["image_url"].split("?")[0] for x in post["slides"] if x.get("layout")!="brand_end"]
    subjects = [x["subject"].strip().casefold() for x in post["slides"] if x.get("layout")!="brand_end"]
    if len(set(urls)) != len(urls) or len(set(subjects)) != len(subjects):
        raise ValueError("Duplicate image or slide subject")
    validate_editorial(post)
    placeholder = Image.new("RGB", SIZE)
    for index, item in enumerate(post["slides"]):
        if item.get("layout") != "brand_end":
            try:
                draw_slide(placeholder, post, item, index, len(post["slides"]))
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"Slide {index+1} layout: {exc}") from exc
    with staged_output(OUTPUT / post["slug"]) as out:
        render_carousel(path, post, out)


def render_carousel(path, post, out):
    evidence = []
    photos=[]
    print(f"Rendering {post['slug']}: {len(post['slides'])} slides", flush=True)
    hashes = set()
    for i, item in enumerate(post["slides"]):
        if item.get("layout") == "brand_end":
            slide=draw_brand_end(photos)
            filename=f"{i+1:02d}.jpg"
            slide.save(out / filename, "JPEG",quality=91,optimize=True,subsampling=0)
            evidence.append({"layout":"brand_end","subject":"Fill your feed with wonder","file":filename,
              "source_pages":[post["slides"][j]["source_page"] for j in (0, len(photos)//2, len(photos)-1)],
              "output_sha256":hashlib.sha256((out / filename).read_bytes()).hexdigest(),"size":list(SIZE),
              "rights":"Recomposed only from earlier licensed photographs in the same carousel"})
            print(f"  {filename} - branded scenic ending",flush=True)
            continue
        if i > 0 and post.get("editorial_version", 0) < 5 and not all(item.get(k) for k in ("kicker", "heading", "tip")):
            raise ValueError(f"Slide {i+1} has no purposeful on-image text")
        if not item.get("activity_source", "").startswith("https://") or item["activity_source"] not in post["fact_sources"]:
            raise ValueError(f"Slide {i+1} lacks a traceable, verified activity source")
        # Supporting-slide space is for the experience, not logistics/safety notices.
        if i > 0 and re.search(
            r"\b(check (?:local|current|seasonal|paid|trail|access|road|rules)|keep your distance|keep back|stay in your vehicle|access restrictions?|permits?|safety warnings?)\b",
            item.get("tip", ""), flags=re.IGNORECASE,
        ):
            raise ValueError(f"Slide {i+1}: move safety or access warnings to caption: {item['tip']}")
        try:
            photo, sha = acquire_photo(item)
            slide = draw_slide(photo, post, item, i, len(post["slides"]))
        except requests.RequestException as exc:
            raise requests.RequestException(f"Slide {i+1} ({item['subject']}): {exc}") from exc
        except (OSError, ValueError) as exc:
            raise ValueError(f"Slide {i+1} ({item['subject']}): {exc}") from exc
        photos.append(photo)
        if sha in hashes:
            raise ValueError("Source photo reused in carousel")
        hashes.add(sha)
        filename = f"{i+1:02d}.jpg"
        slide.save(out / filename, "JPEG", quality=91, optimize=True, subsampling=0)
        evidence.append({k: item[k] for k in ("subject", "source_page", "image_url", "photographer", "license", "alt", "activity_source")})
        evidence[-1].update({"file": filename, "source_sha256": sha, "output_sha256": hashlib.sha256((out / filename).read_bytes()).hexdigest(), "size": list(SIZE)})
        for key in ("layout", "body", "detail", "date_label", "event_status", "photo_note", "license_url", "credit_line", "changes", "review", "fact_checks"):
            if key in item:
                evidence[-1][key] = item[key]
        print(f"  {filename} - {item['subject']}", flush=True)
    manifest = {
        "issue": post["issue"], "slug": post["slug"], "status": "rendered-not-published",
        "editorial_version": post.get("editorial_version", 0),
        "content_type": post.get("content_type", "legacy"),
        "collection_number": post.get("collection_number"),
        "brief_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "caption": post["caption"], "fact_sources": post["fact_sources"],
        "editorial_intent": post["editorial_intent"], "share_reason": post["share_reason"],
        "slides": evidence,
    }
    validate_jpegs(out, evidence, len(post["slides"]))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate_jpegs(out, entries, count):
    expected = [f"{i+1:02d}.jpg" for i in range(count)]
    if [item["file"] for item in entries] != expected or sorted(p.name for p in out.glob("[0-9][0-9].jpg")) != expected:
        raise ValueError("Missing, extra or out-of-order carousel slides")
    for item in entries:
        file = out / item["file"]
        with Image.open(file) as image:
            if image.format != "JPEG" or image.size != SIZE or item["size"] != list(SIZE):
                raise ValueError(f"{file.name} must be a 1080×1350 JPEG")
            image.load()
        if digest(file) != item["output_sha256"]:
            raise ValueError(f"Checksum mismatch for {file.name}")


def render_is_current(path, brief):
    """Reuse complete, byte-verified outputs only when the source brief is unchanged."""
    out = OUTPUT / brief["slug"]
    try:
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("brief_sha256") != hashlib.sha256(path.read_bytes()).hexdigest():
            return False
        if manifest.get("caption") != brief.get("caption"):
            return False
        validate_jpegs(out, manifest["slides"], len(brief["slides"]))
        return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def main(*, strict=False):
    files = sorted(INPUT.glob("*.json"))
    if len(sys.argv) > 1:
        if any(not re.fullmatch(r"[0-9]{3}-[a-z0-9-]+", slug) for slug in sys.argv[1:]):
            raise ValueError("Expected carousel slugs from content/posts")
        files = [INPUT / f"{name}.json" for name in sys.argv[1:]]
    if not files:
        print("No post JSON found; no media generated.")
        return
    # Prevent reusing photographs between issues, not only inside one carousel.
    all_paths = sorted(INPUT.glob("*.json"))
    used_images = {}
    used_issues = {}
    used_collections = {1: "published Faroe Islands"}
    for path in all_paths:
        try:
            post = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # The selected render reports its own unreadable brief.
        if not isinstance(post, dict):
            continue
        if post.get("content_type") == "collection":
            collection = post.get("collection_number")
            if collection in used_collections:
                raise ValueError(f"Collection number {collection} already used")
            used_collections[collection] = path
        number = post.get("issue")
        if number in used_issues:
            raise ValueError(f"Issue {number} duplicated by {path} and {used_issues[number]}")
        used_issues[number] = path
        for slide in post.get("slides", []):
            if slide.get("layout") == "brand_end": continue
            src = slide.get("image_url", "").split("?")[0]
            if not src:
                continue  # Required source fields are reported against the affected slide.
            if src in used_images:
                raise ValueError(f"Photo reused between issues: {path} and {used_images[src]}")
            used_images[src] = path
    errors = []
    for path in files:
        brief = {}
        try:
            brief = json.loads(path.read_text(encoding="utf-8"))
            if OUTPUT == ROOT / "media" and (brief.get("editorial_status") == "approved_scheduled" or brief.get("issue") == 1):
                print(f"PRESERVE HISTORIC OR BOOKED CAROUSEL: {path.name}")
                continue
            if len(sys.argv) == 1 and brief.get("editorial_version", 0) < 7 and brief.get("public_numbers") is not False:
                print(f"PRESERVE LEGACY CAROUSEL: {path.name}")
                continue
            if len(sys.argv) == 1 and render_is_current(path, brief):
                print(f"UNCHANGED VERIFIED RENDER: {path.name}", flush=True)
                continue
            build(path)
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            slug = brief.get("slug", path.stem) if isinstance(brief, dict) else path.stem
            errors.append({"slug": slug,
                           "status": "blocked_source_download" if isinstance(exc, requests.RequestException) else "blocked_render",
                           "reason": str(exc)[:800]})
            print(f"BLOCKED: {path.name}: {exc}", flush=True)
    report = (ROOT / "review" if OUTPUT == ROOT / "media" or not strict else OUTPUT) / "render-errors.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(errors, indent=2) + "\n")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main(strict=True))
