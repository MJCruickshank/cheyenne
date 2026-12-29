import json
from datetime import datetime, timezone
from urllib.parse import urlencode


DOCS = "https://stat.ripe.net/docs/data-api/api-endpoints/country-resource-stats.html"
API = "https://stat.ripe.net/data/country-resource-stats/data.json"
FIELDS = ("v4_prefixes_ris", "v6_prefixes_ris", "asns_ris")
LABELS = ("IPv4 prefixes", "IPv6 prefixes", "visible ASNs")
STEP = 300
DAY = 86400


def _time(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _samples(response, country, start, now):
    data = response["data"]
    if (response["status"] != "ok" or response["data_call_name"] != "country-resource-stats"
            or data["resource"].upper() != country or data["resolution"] != "5m"
            or _time(data["query_starttime"]) != start):
        raise ValueError("Check the RIPEstat country and time range.")
    end = _time(data["query_endtime"])
    if not start <= end <= now:
        raise ValueError("Check the RIPEstat end time.")
    samples = {}
    for stat in data["stats"]:
        counts = tuple(stat.get(field) for field in FIELDS)
        if any(type(n) is not int or n < 0 for n in counts):
            continue
        for period in stat["timeline"]:
            first, last = _time(period["starttime"]), _time(period["endtime"])
            if not start <= first <= last <= end or first % STEP or last % STEP:
                raise ValueError("Check the RIPEstat observation times.")
            for stamp in range(first, last + 1, STEP):
                if stamp in samples:
                    raise ValueError("Overlapping RIPEstat observations.")
                samples[stamp] = counts
    if not samples:
        raise ValueError("No BGP counts available.")
    return samples, end // STEP * STEP


def _differences(before, after):
    if None in before or None in after:
        return []
    changes = []
    for index, label in enumerate(LABELS):
        previous = before[-1][index]
        limit = 1 if index == 2 else max(2, (previous + 9) // 10)
        if any(abs(row[index] - previous) >= limit for row in before[:-1]):
            continue
        values = [row[index] - previous for row in after]
        if min(values) >= limit or max(values) <= -limit:
            changes.append(f"{label} {previous} to {after[0][index]}")
    return changes


def _changes(samples, stamp, country):
    events = []
    for when in range(stamp - DAY + STEP, stamp - STEP, STEP):
        window = [samples.get(when + n * STEP) for n in range(-3, 3)]
        changes = _differences(window[:3], window[3:])
        if not changes:
            continue
        clock = datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        events.append(dict(id=f"bgp-change-{when}", metric="bgp_change", time=when,
                           title=f"Major BGP change at {clock}. " + ", ".join(changes) + ".",
                           precision="national", location=country, status="reported"))
    return events


def _counts(values):
    return ", ".join(f"{label} {n}" for label, n in zip(LABELS, values))


def collect(country, fetch, now):
    start = now // 3600 * 3600 - 2 * DAY
    since = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M")
    query = urlencode(dict(resource=country.lower(), starttime=since, resolution="5m"), safe=":")
    response = json.loads(fetch(API + "?" + query))
    try:
        samples, end = _samples(response, country, start, now)
    except (TypeError, KeyError, AttributeError, OverflowError) as error:
        raise ValueError("Invalid RIPEstat response.") from error
    stamp = max(samples)
    earlier = samples.get(stamp - DAY)
    summary = dict(id=f"bgp-{stamp}", metric="bgp_routing", time=stamp, bgp_counts=list(samples[stamp]),
                   precision="national", location=country, status="measured")
    changes = _changes(samples, stamp, country)
    complete = all(t in samples for t in range(stamp - DAY, stamp + STEP, STEP))
    before = [samples.get(stamp - DAY + n * STEP) for n in range(-2, 1)]
    after = [samples.get(stamp + n * STEP) for n in range(-2, 1)]
    if now - stamp > 6 * 3600 or stamp != end:
        status = "Latest BGP data unavailable"
    elif changes or (complete and _differences(before, after)):
        summary["value"] = 1
        status = "Major BGP change in 24 hours"
    elif complete:
        summary["value"] = 0
        status = "No major BGP change in 24 hours"
    else:
        status = "Insufficient BGP data for 24 hours"
    summary["title"] = status + ". " + _counts(samples[stamp]) + "."
    if earlier:
        summary["bgp_previous"] = list(earlier)
        summary["title"] += " 24 hours earlier, " + _counts(earlier) + "."
    return [summary, *changes]
