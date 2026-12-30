import json
import sys

import pytest

from sitrep import flight_analysis, flight_archive
from test_flight_package import sample_case
from tools import flight_log


def test_records_include_only_the_selected_evidence():
    case = sample_case()
    report = case['evidence']['records'][0]
    report['operator'] = 'New\nline'
    report['source_reports'] = [dict(report, source='adsblol', time=70), dict(report, time=10)]
    report['flag_events'] = [dict(reason='Observed', flagged_at=100, notes='PRIVATE'),
                             dict(reason='PRIVATE', flagged_at=2100)]
    text = flight_analysis.records(case, 'text').decode('ascii')
    assert 'adsb.fi' in text and 'adsb.lol' in text and '1970-01-01 00:01:10 UTC' in text
    assert 'Observed' in text and 'altitude_ft=0' in text and 'New\nline' not in text
    raw = flight_analysis.records(case, 'json').decode('ascii')
    for output in (text, raw):
        assert 'PRIVATE' not in output and 'unverified' not in output
    data = json.loads(raw)
    assert data['format'] == 'cheyenne-flight-records-1'
    assert data['record_count'] == 2 and data['records'][0]['time'] == 90
    assert [r['time'] for r in data['records'][0]['source_reports']] == [70]
    assert data['records'][0]['flag_events'] == [dict(reason='Observed', flagged_at=100)]
    assert case['notes'] == 'PRIVATE'


def test_reject_unsafe_selection_and_format():
    case = sample_case()
    with pytest.raises(ValueError):
        flight_analysis.records(case, 'other')
    case['evidence']['records'][1]['identity'] = 'ICAO 12345B'
    with pytest.raises(ValueError):
        flight_analysis.records(case, 'text')


@pytest.mark.parametrize('fmt', ['text', 'json'])
def test_record_cli_exports_selected_evidence(fmt, monkeypatch, capsysbinary):
    def export(directory, term, *, start, end, region):
        assert (term, start, end, region) == ('C-ABCD', 60, 2000, 'aa')
        return sample_case()

    monkeypatch.setattr(flight_archive, 'case_export', export)
    monkeypatch.setattr(sys, 'argv', ['flight_log.py', 'C-ABCD', '--region', 'aa', '--start', '60', '--end', '2000',
                                      '--records', fmt])
    flight_log.main()
    assert capsysbinary.readouterr().out == flight_analysis.records(sample_case(), fmt)


@pytest.mark.parametrize('fmt', ['text', 'json'])
def test_scope_filters_exported_labels(fmt):
    case = sample_case()
    case['evidence']['region'] = 'aa'
    row = case['evidence']['records'][0]
    row['anomalies'] = ['Unscoped']
    row['flag_events'] = [dict(reason='Included', region='aa', flagged_at=150),
                          dict(reason='Outside', region='bb', flagged_at=150),
                          dict(reason='Later', region='aa', flagged_at=2500)]
    raw = flight_analysis.records(case, fmt)
    assert b'Included' in raw and not any(word in raw for word in (b'Unscoped', b'Outside', b'Later'))
