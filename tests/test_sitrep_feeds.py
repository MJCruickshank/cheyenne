import json
from datetime import datetime

import pytest

from sitrep import feeds
from sitrep.regions import load_region
from test_regions import sample_region


def epoch(iso):
    return int(datetime.fromisoformat(iso + "+00:00").timestamp())


NOW = epoch("2026-07-12T17:00")


def example_feeds(region):
    items = [dict(id="example-" + code, language=code, name="Test " + code,
                  url="https://news.example/" + code) for code in ("en", "es")]
    return dict(region, feeds=items)


def read(name, body, region=None):
    region = example_feeds(region or sample_region())
    source = next(s for s in feeds.sources(region) if s["id"] == name)
    return feeds.collect(source, region, lambda url: body, NOW)


def test_source_selection(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_RADAR_TOKEN", raising=False)
    sample = sample_region()
    assert all(s["category"] != "news" for s in feeds.sources(dict(sample, feeds=[])))
    sources = feeds.sources(example_feeds(sample))
    assert {s["id"] for s in sources} >= {"ioda", "nhc", "nhc-marine", "faa"}
    assert {s["_language"] for s in sources if s["category"] == "news"} == {"en", "es"}
    assert all(s["url"].startswith("https://") and s["interval"] > 0 and s["license"] for s in sources)
    jamaica = load_region("jamaica")
    jamaica["layers"].append("power")
    assert all(s["category"] != "power" for s in feeds.sources(jamaica))
    sample["layers"] = ["internet"]
    assert [s["id"] for s in feeds.sources(sample)] == ["ioda"]
    region = dict(sample, layers=["advisory"], bbox=[120, -30, 123, -20])
    assert all(not s["id"].startswith("nhc") for s in feeds.sources(region))


def test_rss_titles_and_points():
    item = b"""
    <item>
      <title><![CDATA[<em>Power</em> &amp; water]]></title>
      <link>https://news.example/updates/3</link>
      <guid>3</guid>
      <pubDate>Sun, 12 Jul 2026 10:30:00 -0400</pubDate>
      <georss:point>22 -80</georss:point>
      <description>This text must stay out of the report.</description>
    </item>"""
    outside = item.replace(b"22 -80", b"30 -80").replace(b"<guid>3", b"<guid>4")
    body = (b'<rss xmlns:georss="http://www.georss.org/georss"><channel>'
            + item + item + outside + b"</channel></rss>")
    event, = read("example-en", body)
    assert event["title"] == "Power & water"
    assert event["published"] == event["time"] == epoch("2026-07-12T14:30")
    assert event["status"] == "reported"
    assert event["geometry"] == {"type": "Point", "coordinates": [-80, 22]}
    assert "must stay out" not in repr(event)
    changed = read("example-en", body.replace(b"Power", b"Electricity"))
    assert changed[0]["id"] == event["id"]
    region = sample_region()
    region["boundary"] = {"type": "Polygon", "coordinates": [[[-79, 20], [-78, 20], [-78, 21], [-79, 20]]]}
    assert not read("example-en", body, region)


def test_atom_requires_a_safe_link_and_a_time():
    body = b"""
    <feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>New report</title><published>2026-07-11T13:00:00Z</published>
      <updated>2026-07-12T10:00:00Z</updated>
      <link href="https://news.example/1"/><link rel="self" href="https://news.example/atom"/>
    </entry></feed>"""
    event, = read("example-es", body)
    assert event["url"] == "https://news.example/1" and event["language"] == "es"
    assert event["time"] == epoch("2026-07-11T13:00")
    assert "geometry" not in event and event["precision"] == "unlocated"
    for link in (b"javascript:alert(1)", b"https://a@b.example/x", b"http://a.example/x",
                 b"https://news.example/?api_key=abc", b"https://news.example:bad/"):
        assert not read("example-es", body.replace(b"https://news.example/1", link))
    assert not read("example-es", body.replace(b"2026-", b"2030-"))
    assert not read("example-es", body.replace(b"2026-", b"bad-"))
    for invalid in (b'<html/>', b'<!DOCTYPE feed><feed/>', b'\x00<feed/>'):
        with pytest.raises(ValueError):
            read("example-es", invalid)


def test_official_forecast_keeps_the_source_date():
    body = b"""<rss><channel><item><title>Marine forecast</title>
      <pubDate>Sun, 12 Jul 2026 13:15:00 GMT</pubDate>
      <link>http://www.nhc.noaa.gov/text/report</link></item></channel></rss>"""
    event, = read("nhc-marine", body)
    assert event["url"] == "https://www.nhc.noaa.gov/text/report"
    assert event["status"] == "official" and event["time"] == epoch("2026-07-12T13:15")


def test_ioda_uses_the_last_real_sample():
    series = {"entityType": "country", "entityCode": "XX", "datasource": "ping-slash24",
              "from": NOW - 24 * 3600, "step": 600, "values": [100] * 143 + [75, None]}
    data = {"data": [[series]]}
    event, = read("ioda", json.dumps(data).encode())
    assert event["time"] == NOW - 600 and event["value"] == -25.0
    assert event["status"] == "measured" and "outage" not in event["title"]
    assert "values" not in event
    series["values"][-2] = 0
    assert read("ioda", json.dumps(data).encode())[0]["value"] == -100.0
    series["from"] -= 7200
    with pytest.raises(ValueError):
        read("ioda", json.dumps(data).encode())
    with pytest.raises(ValueError):
        read("ioda", b'{"error":"Data unavailable"}')


def test_cloudflare_token_and_region(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_RADAR_TOKEN", "test-token")
    region = sample_region()
    source = next(s for s in feeds.sources(region) if s["id"] == "cloudflare")
    annotation = dict(id="1", locations=["XX"], eventType="OUTAGE", startDate="2026-07-12T11:00:00Z",
                      endDate="2026-07-12T12:00:00Z", outage={"outageType": "NATIONWIDE"})
    items = [annotation, dict(annotation, locations=["JM"]), dict(annotation, eventType="ANOMALY")]

    def fetch(url, headers):
        assert headers == {"Authorization": "Bearer test-token"}
        assert "test-token" not in url and "location=XX" in url
        return json.dumps({"success": True, "result": {"annotations": items}}).encode()

    event, = feeds.collect(source, region, fetch, NOW)
    assert event["time"] == epoch("2026-07-12T12:00") and event["precision"] == "national"
    assert "test-token" not in repr((source, event)) and "ended" in event["title"]


def test_faa_index_uses_the_selected_country_only():
    body = b"""
    <h2 id="restrictXX">Example</h2><ul><li>
    <a href="media/notice.pdf">US <abbr>DOT</abbr> notice</a></li></ul>
    <a href="#content">Back to top</a>
    <h2 id="restrictFR">France</h2><a href="media/other.pdf">Other notice</a>
    <div>Last updated: Friday, July 10, 2026</div>"""
    event, = read("faa", body)
    assert event["time"] == epoch("2026-07-10T00:00") and event["time_precision"] == "day"
    assert event["title"] == "FAA index. US DOT notice"
    assert event["url"] == "https://www.faa.gov/air_traffic/publications/media/notice.pdf"
    assert not read("faa", body, load_region("jamaica"))
    with pytest.raises(ValueError):
        read("faa", b"<html>Service unavailable</html>")
