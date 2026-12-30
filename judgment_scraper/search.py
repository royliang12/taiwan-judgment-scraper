"""HTTP client, the search form and the result list."""

import datetime as dt
import json
import random
import re
import time
from collections import Counter
from urllib.parse import unquote, urljoin

import requests
from bs4 import BeautifulSoup
from tqdm.auto import tqdm

from .config import (
    BASE_URL,
    CASE_TYPE_NAMES,
    CASE_TYPES,
    COURTS,
    MAX_ATTEMPTS,
    REQUEST_DELAY,
    RESULT_CAP,
    SEARCH_FIELDS,
    TIMEOUT,
    conditions_of,
    job_dirs,
    logger,
    normalize,
    timestamp,
    write_csv,
)


class SiteBlocked(Exception):
    pass


session = requests.Session()
session.headers.update(
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36',  # noqa: E501
        'Accept-Language': 'zh-TW,zh;q=0.9',
    }
)
rate = {'last': 0.0, 'delay': REQUEST_DELAY}


def fetch(method, url, **kwargs):
    last_error = ''
    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = rate['last'] + rate['delay'] + random.random() - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            response = session.request(method, url, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as error:
            rate['last'] = time.time()
            last_error = repr(error)
            logger.warning(f'Connection error (attempt {attempt}), retrying.')
            time.sleep(5 * 2 ** (attempt - 1))
            continue
        rate['last'] = time.time()
        if response.status_code in (403, 429):
            rate['delay'] = min(rate['delay'] * 2, 60)
            last_error = f'HTTP {response.status_code}'
            if attempt == MAX_ATTEMPTS:
                raise SiteBlocked(
                    f'The site keeps returning {response.status_code}. Stopped; run again later to resume.'
                )
            logger.warning(f'HTTP {response.status_code}; slowing down.')
            time.sleep(30 * attempt)
            continue
        if response.status_code >= 500:
            last_error = f'HTTP {response.status_code}'
            time.sleep(5 * 2 ** (attempt - 1))
            continue
        if 'text/html' in response.headers.get('Content-Type', ''):
            response.encoding = 'utf-8'
            if 'captcha' in response.text.lower():
                raise SiteBlocked('The site requested a CAPTCHA. Stopped.')
        return response
    raise RuntimeError(f'Request failed after {MAX_ATTEMPTS} attempts ({last_error}).')


def search_once(job, date_from, date_to, courts):
    """Submit one query. Returns (result count, result key)."""
    page = fetch('GET', BASE_URL + 'Default_AD.aspx')
    soup = BeautifulSoup(page.text, 'lxml')
    data = [(i['name'], i.get('value', '')) for i in soup.select('input[type=hidden]') if i.get('name')]
    # The page's script sets whosub to 1; posting the HTML default (0) yields no results.
    data = [(k, '1' if k == 'whosub' else v) for k, v in data]
    data += [('jud_court', code) for code in (courts or [''])]
    data += [('jud_sys', code) for code in job['_types']]

    def roc(day):
        return (str(day.year - 1911), str(day.month), str(day.day)) if day else ('', '', '')

    y1, m1, d1 = roc(date_from)
    y2, m2, d2 = roc(date_to)
    data += [
        ('jud_year', job['case_year']),
        ('jud_case', job['case_code']),
        ('jud_no', job['number_from']),
        ('jud_no_end', job['number_to']),
        ('dy1', y1),
        ('dm1', m1),
        ('dd1', d1),
        ('dy2', y2),
        ('dm2', m2),
        ('dd2', d2),
        ('jud_title', job['cause']),
        ('jud_jmain', job['main_text']),
        ('jud_kw', job['full_text']),
        ('KbStart', ''),
        ('KbEnd', ''),
        ('ctl00$cp_content$btnQry', '送出查詢'),
    ]
    response = fetch('POST', BASE_URL + 'Default_AD.aspx', data=data)
    total = re.search(r'查詢結果\s*<span class="badge">\s*([\d,]+)\s*</span>', response.text)
    key = re.search(r'qryresultlst\.aspx\?ty=JUDBOOK&(?:amp;)?q=([0-9a-fA-F]+)', response.text)
    if not total:
        excerpt = BeautifulSoup(response.text, 'lxml').get_text(' ', strip=True)[:300]
        raise RuntimeError(f'No result page returned; check the search criteria. Page text: {excerpt}')
    return int(total.group(1).replace(',', '')), (key.group(1) if key else None)


def list_results(key, label, bar):
    rows, page_no, pages = [], 1, None
    while True:
        response = fetch('GET', f'{BASE_URL}qryresultlst.aspx?ty=JUDBOOK&q={key}&sort=DS&page={page_no}')
        if pages is None:
            match = re.search(r'現在第\s*\d+\s*/\s*(\d+)\s*頁', response.text)
            pages = int(match.group(1)) if match else 1
        links = BeautifulSoup(response.text, 'lxml').select('a#hlTitle')
        bar.update(len(links))
        for link in links:
            title = link.get_text(' ', strip=True)
            # A few entries (e.g. sealed matters) are listed without a link.
            url = urljoin(BASE_URL, link['href']) if link.get('href') else ''
            match = re.search(r'[?&]id=([^&]+)', url)
            cells = link.find_parent('tr').find_all('td')
            rows.append(
                {
                    'source_id': unquote(match.group(1)) if match else f'no-text:{title}',
                    'source_url': url,
                    'title': title,
                    'list_date': cells[2].get_text(strip=True) if len(cells) > 2 else '',
                    'cause': cells[3].get_text(' ', strip=True) if len(cells) > 3 else '',
                    'slice': label,
                    'page': page_no,
                }
            )
        if page_no >= pages:
            return rows
        page_no += 1


def collect(job):
    total, key = search_once(job, job['_from'], job['_to'], job['_courts'])
    logger.info(f'Results reported by the site: {total}')
    slices, rows = [], []
    bar = tqdm(total=total, desc='Listing', unit='case')

    def take(start, end, courts, count, key):
        courts_label = ', '.join(COURTS[c] for c in courts) if courts else 'all courts'
        label = f'{start or "-"}~{end or "-"} {courts_label}'
        slices.append({'slice': label, 'site_count': count})
        if count:
            found = list_results(key, label, bar)
            rows.extend(found)
            logger.debug(f'Listed {label}: {len(found)}/{count}')

    def split(start, end, courts, count, key):
        if count <= RESULT_CAP:
            take(start, end, courts, count, key)
        elif start < end:
            middle = start + (end - start) // 2
            for low, high in ((start, middle), (middle + dt.timedelta(days=1), end)):
                split(low, high, courts, *search_once(job, low, high, courts))
        elif len(courts) != 1:
            for court in courts or list(COURTS):
                split(start, end, [court], *search_once(job, start, end, [court]))
        else:
            raise RuntimeError(f'More than {RESULT_CAP} results for one court on {start}; narrow the criteria.')

    if total <= RESULT_CAP:
        take(job['_from'], job['_to'], job['_courts'], total, key)
    else:
        logger.info(f'More than {RESULT_CAP} results; partitioning the query.')
        split(job['_from'] or dt.date(1912, 1, 1), job['_to'] or dt.date.today(), job['_courts'], total, key)
    bar.close()
    return total, slices, rows


def enrich(row):
    """Derive case metadata from the identifier and title."""
    code, year, word, number, date, _ = (row['source_id'].split(',') + [''] * 6)[:6]
    court_code, letter = code[:-1], code[-1:]
    title = row['title'].strip()
    court = re.match(r'^(.*?)\s*\d+\s*年度', title)
    kind = re.search(r'(宣示判決筆錄|宣示筆錄|和解筆錄|調解筆錄|判決|裁定|裁決|決定|判例|決議|其他文書)$', title)
    row.update(
        court=court.group(1).strip() if court else COURTS.get(court_code, court_code),
        court_code=court_code,
        year=year,
        case_type=CASE_TYPE_NAMES.get(letter, letter),
        case_number=f'{year}年度{word}字第{number}號',
        judgment_date=f'{date[:4]}-{date[4:6]}-{date[6:8]}' if len(date) == 8 else row.get('list_date', ''),
        document_kind=kind.group(1) if kind else (title[-4:] or 'unknown'),
    )
    if not row['source_url']:
        lookup = {normalize(name): c for c, name in COURTS.items()}
        parts = re.search(r'(\d+)\s*年度\s*(.+?)\s*字第\s*(\d+)\s*號', title)
        roc_year, month_day = (row['list_date'].split('.', 1) + [''])[:2]
        row.update(
            court_code=lookup.get(normalize(row['court']), ''),
            year=parts.group(1) if parts else '',
            case_type=next((name for name in CASE_TYPES if name in title[-8:]), ''),
            case_number=f'{parts[1]}年度{parts[2]}字第{parts[3]}號' if parts else title,
            judgment_date=(
                f'{int(roc_year) + 1911}-{month_day.replace(".", "-")}' if roc_year.isdigit() else row['list_date']
            ),
        )
    return row


def classify(rows, job):
    """Mark each row as included, excluded or duplicate."""
    seen = set()
    for row in rows:
        if row['source_id'] in seen:
            row['inclusion_status'], row['exclusion_reason'] = 'duplicate', 'listed more than once'
            continue
        seen.add(row['source_id'])
        reasons = []
        if not row['source_url']:
            reasons.append('no full text published')
        if job['include_types'] and row['document_kind'] not in job['include_types']:
            reasons.append(f'document type {row["document_kind"]} not in include_types')
        if row['document_kind'] in job['exclude_types']:
            reasons.append(f'excluded document type {row["document_kind"]}')
        if job['_courts'] and row['court_code'] not in job['_courts']:
            reasons.append('court mismatch')
        if job['_types']:
            criminal = row['case_type'] == '刑事'
            if (set(job['_types']) == {'M'} and not criminal) or ('M' not in job['_types'] and criminal):
                reasons.append('case type mismatch')
        row['inclusion_status'] = 'excluded' if reasons else 'included'
        row['exclusion_reason'] = '; '.join(reasons)
    return rows


def run_search(job):
    _, validation_dir = job_dirs(job)
    logger.info(f'\n== {job["name"]}')
    logger.info(f'Criteria: {json.dumps({k: v for k, v in conditions_of(job).items() if v}, ensure_ascii=False)}')
    summary_file = validation_dir / 'search_summary.json'
    summary_file.unlink(missing_ok=True)  # never reuse a stale result after a failed search
    total, slices, raw = collect(job)
    rows = classify([enrich(row) for row in raw], job)
    write_csv(validation_dir / 'search_results.csv', SEARCH_FIELDS, rows)

    status = Counter(row['inclusion_status'] for row in rows)
    expected = job['expected_count']
    sliced = sum(s['site_count'] for s in slices)
    problems = []
    if expected == '':
        problems.append('expected_count is not set.')
    elif str(expected).replace(',', '').strip() != str(total):
        problems.append(f'expected_count is {expected} but the site reports {total}.')
    if sliced != total:
        problems.append(f'Partition total {sliced} differs from {total}.')
    if len(rows) != total:
        problems.append(f'The site reports {total} results but {len(rows)} were listed.')
    summary = {
        'name': job['name'],
        'searched_at': timestamp(),
        'conditions': conditions_of(job),
        'expected_count': expected,
        'site_total': total,
        'slices': slices,
        'listed': len(rows),
        'included': status['included'],
        'excluded': status['excluded'],
        'duplicate': status['duplicate'],
        'problems': problems,
        'ready': not problems,
    }
    summary_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    logger.info(
        f'Listed {len(rows)} | included {status["included"]} | excluded {status["excluded"]} '
        f'| duplicate {status["duplicate"]}'
    )
    for problem in problems:
        logger.warning(problem)
    logger.info(
        'Count verification passed.' if summary['ready'] else 'Count verification failed; nothing will be downloaded.'
    )
    return summary
