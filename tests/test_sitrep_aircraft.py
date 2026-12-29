import pytest

from sitrep.layers import compare_aircraft
from test_sitrep_layers import NOW, _pair, _run


def _plane(**values):
    return dict(hex="aaaa01", lat=22.1, lon=-79, seen_pos=1, **values)


def _read(**values):
    return _run("adsblol", dict(now=NOW * 1000, ac=[_plane(**values)]))[0][0]


@pytest.mark.parametrize("detail, reason", [
    (dict(flight="n123ab ", r="N123AB", t="c172", category="A1"), "matches registration"),
    (dict(flight="CFABC", r="C-FABC", t="DA40"), "matches registration"),
    (dict(flight="G-ABCD", r="GABCD", t="P28A"), "matches registration"),
    (dict(flight="XAABC", r="XA-ABC", t="C25B", category="A2"), "matches registration"),
    (dict(flight="N123", r="N123", t="R44", category="A7"), "matches registration"),
    (dict(flight="SKW123", t="E75L", category="A2"), "airline callsign"),
    (dict(flight="AAL23", t="B738"), "airline callsign"),
    (dict(flight="EJA23", r="N123", t="C56X"), "business flight"),
    (dict(ownOp="Sample Flight School", r="N123", t="C172"), "owner or operator"),
    (dict(ownOp="Sample Air Lines Inc, Dept 123", r="N123", t="CRJ9"), "airline name"),
])
def test_civilian_evidence(detail, reason):
    row = _read(**detail)
    assert row["classification"] == "civilian"
    assert reason in row["basis"] and "inferred" in row["basis"]
    assert row["operator"] == detail.get("ownOp", "unknown")
    assert len(row["basis"]) <= 120


@pytest.mark.parametrize("detail", [
    dict(r="N123", t="C172"), dict(t="A320"), dict(flight="DAL12"), dict(ownOp="Sample Airlines"),
    dict(r="N123", flight="N123"), dict(t="C172", flight="N123"), dict(t="C172", r="N123", flight="N124"),
    dict(r="N123", flight="N123", t="T38"), dict(r="N123", flight="N123", t="C172", category="A6"),
    dict(r="N123", flight="N123", t="C172", category="A7"),
    dict(r="N123", flight="N123", t="R44", ownOp="County Sheriffs Office"),
    dict(r="N123", flight="N123", t="B407", ownOp="City Police Department"),
    dict(r="N123", flight="N123", t="C172", ownOp="Civil Air Patrol"),
    dict(r="N123", flight="RCH123", t="B738", ownOp="Sample Airlines"),
    dict(flight="UAL123", t="A320", ownOp="Air Force"), dict(flight="UAL123", t="C17", category="A5"),
    dict(r="N123", flight="EJA123", t="C172"), dict(flight="UAL123", t="C172", category="A3"),
    dict(r="N123", flight="N124", t="C172", ownOp="Sample Flight School"),
])
def test_insufficient_or_conflicting_evidence(detail):
    row = _read(**detail)
    assert row["classification"] == "unknown"
    assert row["basis"] and len(row["basis"]) <= 120


@pytest.mark.parametrize("tail", ["N0", "N12I", "N12O", "N12345A", "N12ABC", "N1-A", "UNKNOWN", "12345"])
def test_invalid_registration(tail):
    assert _read(flight=tail, r=tail, t="C172")["classification"] == "unknown"


def test_overlapping_searches_keep_military_flag():
    plane = _plane(flight="N123", r="N123", t="C172")
    older = dict(plane, dbFlags=1, seen_pos=4)
    for reports in ([older, plane], [plane, older]):
        row = _run("adsblol", dict(now=NOW * 1000, ac=reports))[0][0]
        assert row["classification"] == "military" and row["time"] == NOW - 1


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("left, right, kind", [
    (dict(r="N123", flight="N123"), dict(t="C172", category="A1"), "civilian"),
    (dict(r="N123", flight="N123", t="C172"), dict(ownOp="Police"), "unknown"),
    (dict(r="N123", flight="N123", t="C172"), dict(ownOp="Private", dbFlags=1), "military"),
    (dict(r="N123", flight="N123", t="C172"), dict(r="N124"), "unknown"),
    (dict(r="N123", flight="N123", t="C172"), dict(t="C182"), "unknown"),
    (dict(r="N123", flight="N123", t="C172"), dict(flight="N124"), "unknown"),
    (dict(r="N123", flight="N123", t="C172"), dict(category="A6"), "unknown"),
])
def test_class_across_feeds(monkeypatch, reverse, left, right, kind):
    if reverse:
        left, right = right, left
    events, feeds, samples = _pair(monkeypatch, [_plane(**left)], [_plane(**right)])
    row, = compare_aircraft(events, feeds, NOW, samples)
    assert row["classification"] == kind
    assert row["feeds"] == ["adsbfi", "adsblol"]
    assert "missing_feed" not in row
    if kind == "civilian":
        assert row["emitter"] == "A1" and "matches registration" in row["basis"]


@pytest.mark.parametrize("detail, reason", [
    (dict(flight="N124", r="N123", t="C172"), "different registration"),
    (dict(flight="N123", r="N123"), "No aircraft type"),
    (dict(t="C172", r="N123"), "No callsign"),
    (dict(t="C172", r="N012", flight="N012"), "unrecognized format"),
    (dict(t="R44", r="N123", flight="N123", ownOp="Police"), "public service"),
    (dict(t="T001", r="N123", flight="N123"), "needs more evidence"),
])
def test_unknown_reason(detail, reason):
    row = _read(**detail)
    assert row["classification"] == "unknown" and reason in row["basis"]
