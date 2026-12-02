"""
Intel: reading a public Telegram channel's web preview (https://t.me/s/<channel>) into posts,
and finding coordinates written in a post. Standard library only.
"""

import re
from datetime import datetime
from html.parser import HTMLParser

_VOID = {"br", "img", "hr", "input", "wbr", "meta", "link"}
_WRAP = re.compile(r'<div class="tgme_widget_message_wrap')
_POST = re.compile(r'data-post="([^"/]+)/(\d+)"')
_TIME = re.compile(r'<time datetime="([^"]+)" class="time"')
_THUMB = re.compile(r"tgme_widget_message_(photo_wrap|video_thumb)[^>]*?background-image:url\('([^']+)'\)")
_LINK_IMG = re.compile(r"link_preview_(?:right_)?image[^>]*?background-image:url\('([^']+)'\)")
_FWD = re.compile(r'tgme_widget_message_forwarded_from_name"[^>]*>(?:<span[^>]*>)?([^<]+)')
_TITLE = re.compile(r'<meta property="og:title" content="([^"]*)"')
_COORD = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{3,8})\s*°?\s*([NS])?\s*[,;/ ]\s*(-?\d{1,3}\.\d{3,8})\s*°?\s*([EW])?(?![\d.])", re.I)


class _MessageText(HTMLParser):
    """Collects the text of the first message body in a fragment of a preview page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.done, self.parts = 0, False, []

    def handle_starttag(self, tag, attrs):
        if self.depth:
            if tag == "br":
                self.parts.append("\n")
            elif tag not in _VOID:
                self.depth += 1
        elif not self.done and tag == "div" and "js-message_text" in (dict(attrs).get("class") or ""):
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth and tag not in _VOID:
            self.depth -= 1
            if not self.depth:
                self.done = True

    def handle_data(self, data):
        if self.depth:
            self.parts.append(data)


def parse_page(html):
    """Return (channel title, [post dict]) from the HTML of https://t.me/s/<channel>."""
    import html as html_mod
    title = _TITLE.search(html)
    cuts = [m.start() for m in _WRAP.finditer(html)] + [len(html)]
    posts = []
    for a, b in zip(cuts, cuts[1:]):
        chunk = html[a:b]
        ident, when = _POST.search(chunk), _TIME.findall(chunk)
        if not ident or not when:
            continue
        try:
            ts = datetime.fromisoformat(when[-1]).timestamp()
        except ValueError:
            continue
        parser = _MessageText()
        parser.feed(chunk)
        text = re.sub(r"[ \t ]+", " ", "".join(parser.parts))
        text = re.sub(r" ?\n ?", "\n", text).strip()
        thumb = _THUMB.search(chunk)
        link_img = None if thumb else _LINK_IMG.search(chunk)
        fwd = _FWD.search(chunk)
        posts.append({
            "channel": ident.group(1), "id": int(ident.group(2)), "ts": ts, "text": text,
            "thumb": thumb.group(2) if thumb else link_img.group(1) if link_img else None,
            "media": ("video" if thumb.group(1) == "video_thumb" else "photo") if thumb else None,
            "fwd": html_mod.unescape(fwd.group(1)).strip() if fwd else None,
        })
    return (html_mod.unescape(title.group(1)) if title else None), posts


def written_coords(text):
    """Decimal coordinates written in a post, as (lat, lon), or None."""
    for m in _COORD.finditer(text):
        lat, lon = float(m.group(1)), float(m.group(3))
        if m.group(2) and m.group(2).upper() == "S":
            lat = -abs(lat)
        if m.group(4) and m.group(4).upper() == "W":
            lon = -abs(lon)
        if abs(lat) <= 85 and abs(lon) <= 180 and (abs(lat) > 0.5 or abs(lon) > 0.5):
            return lat, lon
    return None
