import datetime as dt
from types import SimpleNamespace

from judgment_scraper import search
from judgment_scraper.config import RESULT_CAP, parse_date


def test_dates_accept_gregorian_and_roc_years():
    assert parse_date('2018/01/31') == dt.date(2018, 1, 31)
    assert parse_date('107/01/31') == dt.date(2018, 1, 31)
    assert parse_date('') is None


def test_queries_over_the_result_cap_are_split_without_gaps(monkeypatch):
    start, end = dt.date(2024, 1, 1), dt.date(2024, 1, 8)
    per_day = 200  # 1,600 results in total

    def count(job, date_from, date_to, courts):
        return ((date_to - date_from).days + 1) * per_day, 'key'

    monkeypatch.setattr(search, 'search_once', count)
    monkeypatch.setattr(search, 'list_results', lambda key, label, bar: [])
    total, slices, _ = search.collect({'_from': start, '_to': end, '_courts': []})

    assert total == 8 * per_day
    assert all(item['site_count'] <= RESULT_CAP for item in slices)
    assert sum(item['site_count'] for item in slices) == total
    # consecutive slices cover the whole range exactly once
    ranges = [item['slice'].split(' ')[0].split('~') for item in slices]
    assert ranges[0][0] == str(start) and ranges[-1][1] == str(end)
    for (_, previous_end), (next_start, _) in zip(ranges, ranges[1:]):
        assert dt.date.fromisoformat(next_start) - dt.date.fromisoformat(previous_end) == dt.timedelta(days=1)


# invented listing page
LISTING = """
<table><tr>
  <td>1.</td>
  <td><a id="hlTitle" href="data.aspx?ty=JD&amp;id=XXDM%2c113%2c%e8%a8%b4%2c1%2c20240315%2c1">
      臺灣虛構地方法院 113 年度訴字第 1 號刑事判決</a></td>
  <td>113.03.15</td>
  <td>違反虛構保護法</td>
</tr></table>
"""


def test_listing_and_case_number_parsing(monkeypatch):
    monkeypatch.setattr(search, 'fetch', lambda method, url, **kwargs: SimpleNamespace(text=LISTING))
    rows = search.list_results('key', 'label', SimpleNamespace(update=lambda n: None))
    row = search.enrich(rows[0])

    assert row['source_id'] == 'XXDM,113,訴,1,20240315,1'
    assert row['case_number'] == '113年度訴字第1號'
    assert row['judgment_date'] == '2024-03-15'
    assert row['case_type'] == '刑事'
    assert row['document_kind'] == '判決'
    assert row['cause'] == '違反虛構保護法'
