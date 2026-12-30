import hashlib
import html
import json
import math
import os
import re
import statistics
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from . import routing
from .regions import in_region


FAA = "https://www.faa.gov/air_traffic/publications/us_restrictions"
NHC = "https://www.nhc.noaa.gov/"
IODA = "https://api.ioda.inetintel.cc.gatech.edu/v2/signals/raw/country/"
RADAR = "https://api.cloudflare.com/client/v4/radar/annotations/outages"


def _link(value):
    if not value or len(value) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.port not in (None, 443) or "%" in parts.netloc):
            return None
        for key, _ in parse_qsl(parts.query, keep_blank_values=True):
            if re.search(r"token|secret|password|signature|api.?key|auth|^key$", key, re.I):
                return None
    except ValueError:
        return None
    return value


def sources(region):
    result = []
    layers = region["layers"]
    country = region["country"]

    def add(key, name, category, url, interval, license_text, **private):
        if category in layers:
            result.append(dict(id=key, name=name, category=category, url=url,
                               interval=interval, license=license_text, **private))

    for feed in region.get("feeds", []):
        url = _link(feed["url"])
        if not url:
            raise ValueError("Use a public HTTPS feed URL.")
        home = _link(feed.get("home")) or urljoin(url, "/")
        add(feed["id"], feed["name"], "news", home, 300, "Publisher rights apply.",
            _feed=url, _language=feed.get("language", "en"))
    add("ioda", "IODA / Georgia Tech", "internet",
        "https://ioda.inetintel.cc.gatech.edu/country/" + country, 600,
        "Georgia Tech Research Corporation. Derived comparison only.")
    if region.get("bgp") is True:
        add("ripestat", "RIPEstat / RIPE NCC", "internet", routing.DOCS, 900,
            "Source: RIPE NCC. RIPEstat country resource statistics.",
            coverage="BGP routing counts from RIPE RIS. The observation time can lag behind the source check.")
    if os.environ.get("CLOUDFLARE_RADAR_TOKEN"):
        add("cloudflare", "Cloudflare Radar", "internet",
            "https://radar.cloudflare.com/outage-center", 600,
            "Cloudflare Radar. CC BY-NC 4.0 (https://creativecommons.org/licenses/by-nc/4.0/)")
    west, south, east, north = region["bbox"]
    if west < -55 and east > -99 and south < 32 and north > 7:
        add("nhc", "NOAA / Atlantic", "advisory", NHC, 900, "US public domain",
            _feed=NHC + "index-at.xml", _language="en")
        add("nhc-marine", "NOAA / Caribbean Sea", "advisory", NHC + "marine/",
            1800, "US public domain", _feed=NHC + "xml/OFFNT3.xml", _language="en")
    add("faa", "FAA / US flight notices", "advisory", FAA + "#restrict" + country,
        3600, "US public domain", coverage="The date applies to the index. Check older notices at the source.")
    return result


def _timestamp(value):
    if not value:
        return None
    try:
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            stamp = parsedate_to_datetime(value)
        if stamp.tzinfo is not None:
            return int(stamp.timestamp())
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return None


def _text(value):
    return " ".join(re.sub(r"<[^>]*>", " ", html.unescape(value[:2048])).split())[:240]


def _identifier(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def _origin(item):
    for child in item:
        name = child.tag.split("}")[-1]
        if name == "link" and child.get("rel") == "via":
            link = child.get("href")
        elif name == "source":
            link = child.get("url") or next((tag.get("href") for tag in child
                                             if tag.tag.split("}")[-1] == "link"
                                             and tag.get("rel", "alternate") == "alternate"), None)
        else:
            continue
        if _link(link):
            return urlsplit(link).hostname.lower().removeprefix("www.").rstrip(".")


def _feed_events(source, region, body, now):
    if b"\x00" in body or re.search(br"<!\s*(DOCTYPE|ENTITY)", body, re.I):
        raise ValueError("The feed has an unsafe XML declaration.")
    root = ET.fromstring(body)
    if root.tag.split("}")[-1] not in ("rss", "feed", "RDF"):
        raise ValueError("The response is not a feed.")
    events = {}
    for item in root.iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {}
        for child in item:
            name = child.tag.split("}")[-1]
            if name == "link" and child.get("rel", "alternate") != "alternate":
                continue
            fields[name] = (child.get("href") or "".join(child.itertext())).strip()
        title = _text(fields.get("title", ""))
        raw = fields.get("link", "")
        host = urlsplit(source["_feed"]).netloc
        if raw.startswith("http://" + host + "/"):
            raw = "https:" + raw[5:]
        link = _link(raw)
        stamp = _timestamp(fields.get("pubDate") or fields.get("published")
                           or fields.get("date") or fields.get("updated"))
        if not title or not link or stamp is None or stamp > now:
            continue
        key = _identifier(fields.get("guid") or fields.get("id") or link)
        event = dict(id=key, title=title, url=link, time=stamp, published=stamp,
                     status="reported" if source["category"] == "news" else "official",
                     language=source["_language"], precision="unlocated")
        if source["category"] == "news":
            origin = _origin(item)
            if origin:
                event["origin"] = origin
        if "point" in fields:
            try:
                lat, lon = map(float, fields["point"].split())
            except ValueError:
                lat = lon = None
            if lat is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                if not in_region(region, lon, lat):
                    continue
                event.update(precision="point", geometry=dict(type="Point", coordinates=[lon, lat]))
        events[key] = event
    return list(events.values())


def _ioda(region, fetch, now):
    country = region["country"]
    end = now // 600 * 600
    params = urlencode({"from": end - 86400, "until": end, "datasource": "ping-slash24"})
    data = json.loads(fetch(IODA + country + "?" + params))
    if data.get("error"):
        raise ValueError("IODA could not supply data.")
    for group in data["data"]:
        for series in group:
            if (series["entityType"] != "country" or series["entityCode"] != country
                    or series["datasource"] != "ping-slash24"):
                continue
            samples = [(series["from"] + i * series["step"], v)
                       for i, v in enumerate(series["values"])
                       if isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
                       and series["from"] + i * series["step"] <= now]
            if len(samples) < 2 or samples[-1][0] - samples[0][0] < 12 * 3600:
                continue
            stamp, last = samples[-1]
            if now - stamp > 3600:
                raise ValueError("The IODA data is more than one hour old.")
            baseline = statistics.median(v for _, v in samples[:-1])
            if baseline <= 0:
                continue
            change = round(100 * (last / baseline - 1), 1)
            return [dict(id=f"reachability-{stamp}", title="Internet reachability. "
                         f"Change from the 24-hour median was {change:+g}%.", time=stamp,
                         precision="national", location=country, metric="reachability_change",
                         value=change, unit="%", status="measured")]
    raise ValueError("IODA did not supply enough samples.")


def _cloudflare(source, region, fetch, now):
    token = os.environ["CLOUDFLARE_RADAR_TOKEN"]
    country = region["country"]
    query = urlencode({"location": country, "dateRange": "7d"})
    data = json.loads(fetch(RADAR + "?" + query, headers={"Authorization": "Bearer " + token}))
    if not data.get("success"):
        raise ValueError("Cloudflare could not supply data.")
    events = []
    for item in data["result"]["annotations"]:
        if country not in item.get("locations", []) or item.get("eventType") != "OUTAGE":
            continue
        start = _timestamp(item.get("startDate"))
        if start is None or start > now:
            continue
        national = (item.get("outage") or {}).get("outageType") == "NATIONWIDE"
        end = _timestamp(item.get("endDate"))
        finished = end is not None and start <= end <= now
        title = "Internet outage ended." if finished else "Cloudflare reported an Internet outage."
        events.append(dict(id=str(item["id"]), title=title, time=end if finished else start,
                           url=source["url"], precision="national" if national else "unlocated",
                           location=country, status="reported"))
    return events


class _FAAIndex(HTMLParser):
    def __init__(self, country):
        super().__init__()
        self.section = "restrict" + country
        self.active = False
        self.has_index = False
        self.links = []
        self.href = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h2":
            self.active = attrs.get("id") == self.section
            self.has_index |= attrs.get("id", "").startswith("restrict")
        elif tag == "a" and self.active and attrs.get("href") and not attrs["href"].startswith("#"):
            self.href = _link(urljoin(FAA, attrs["href"]))
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            title = _text("".join(self.text))
            if len(title) > 8 and self.href.startswith("https://www.faa.gov/"):
                self.links.append((title, self.href))
            self.href = None


def _faa(region, body):
    text = body.decode("utf-8")
    parser = _FAAIndex(region["country"])
    parser.feed(text)
    parser.close()
    updated = re.search(r"Last updated:\s*\w+, (\w+ \d{1,2}, \d{4})", text)
    if not parser.has_index or not updated:
        raise ValueError("The FAA index format changed.")
    day = datetime.strptime(updated.group(1), "%B %d, %Y").replace(tzinfo=timezone.utc)
    return [dict(id=_identifier(link), title="FAA index. " + title, time=int(day.timestamp()),
                 time_precision="day", url=link, location=region["country"],
                 precision="national", status="official") for title, link in parser.links]


def collect(source, region, fetch, now):
    if "_feed" in source:
        return _feed_events(source, region, fetch(source["_feed"]), now)
    if source["id"] == "ioda":
        return _ioda(region, fetch, now)
    if source["id"] == "ripestat":
        return routing.collect(region["country"], fetch, now)
    if source["id"] == "cloudflare":
        return _cloudflare(source, region, fetch, now)
    if source["id"] == "faa":
        return _faa(region, fetch(FAA))
    raise ValueError("Unknown source.")
