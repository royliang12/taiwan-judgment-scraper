"""Download the TXT and PDF of each case, resuming where an earlier run stopped."""

import json
import logging
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from tqdm.auto import tqdm

from .config import (
    MANIFEST_FIELDS,
    REQUEST_DELAY,
    conditions_of,
    job_dirs,
    logger,
    read_csv,
    safe_name,
    sha256,
    timestamp,
    write_csv,
)
from .search import SiteBlocked, fetch


def file_stem(row):
    """court_casenumber_type_date; a suffix separates same-day documents."""
    parts = row['source_id'].split(',')
    sequence = parts[5] if len(parts) > 5 else '0'
    title = row['title'].replace(' ', '').replace('　', '')
    parts_of_title = re.match(r'^(.*?)(\d+年度.*?字第\d+號)(.*)$', title)
    if parts_of_title:
        title = '_'.join(filter(None, parts_of_title.groups()))
    stem = f'{title}_{row["judgment_date"].replace("-", "")}'
    return safe_name(stem if sequence == '1' else f'{stem}_{sequence}')


def block_text(node):
    for br in node.find_all('br'):
        br.replace_with('\n')
    for block in node.find_all(['div', 'p', 'tr', 'li']):
        block.append('\n')
    text = node.get_text('').replace('\r', '').replace('\xa0', ' ')
    text = re.sub(r'[ \t]+\n', '\n', text)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def read_case_page(url):
    response = fetch('GET', url)
    soup = BeautifulSoup(response.text, 'lxml')
    meta = {}
    for header in soup.select('#jud .col-th'):
        cell = header.find_next_sibling('div')
        if cell is not None:
            value = re.sub(r'\s+', ' ', cell.get_text(' ', strip=True))
            if len(value) < 300:
                meta[header.get_text(strip=True).rstrip('：:')] = value
    button = soup.select_one('a#hlExportPDF')
    pdf_url = urljoin(response.url, button['href']) if button is not None and button.get('href') else ''
    body = ''
    for selector in ('div.htmlcontent', 'div.text-pre'):
        node = soup.select_one(selector)
        if node is not None and node.get_text(strip=True):
            body = block_text(node)
            break
    return response, meta, body, pdf_url


def text_filter_reason(body, job):
    """Return why the full text fails the require/exclude filters, or ''."""
    flat = re.sub(r'\s', '', body)
    missing = [w for w in job['require_text'] if re.sub(r'\s', '', w) not in flat]
    found = [w for w in job['exclude_text'] if re.sub(r'\s', '', w) in flat]
    reasons = []
    if missing:
        reasons.append(f'required text missing: {", ".join(missing)}')
    if found:
        reasons.append(f'excluded text present: {", ".join(found)}')
    return '; '.join(reasons)


def filter_signature(job):
    return json.dumps([job['require_text'], job['exclude_text']], ensure_ascii=False)


def move_to_excluded(job_dir, record_dir, record):
    """Move (never delete) files of a case that is no longer included."""
    for key in ('txt_filename', 'pdf_filename', 'html_filename'):
        if record.get(key) and (job_dir / record[key]).is_file():
            target = record_dir / 'excluded_files' / Path(record[key]).name
            target.parent.mkdir(exist_ok=True)
            (job_dir / record[key]).replace(target)
            logger.info(f'Moved to excluded_files: {target.name}')
        record[key] = ''


def download_one(row, job, job_dir, previous):
    record = {field: row.get(field, '') for field in MANIFEST_FIELDS}
    record['keyword'] = ' / '.join(v for v in (job['cause'], job['main_text'], job['full_text']) if v)
    record['attempt_count'] = int(previous.get('attempt_count') or 0) + 1
    record['downloaded_at'] = timestamp()
    folder, stem = Path(), file_stem(row)
    txt_path, pdf_path, html_path = (folder / f'{stem}{ext}' for ext in ('.txt', '.pdf', '.html'))
    record['local_filename'] = str(folder / stem)
    try:
        response, meta, body, pdf_url = read_case_page(row['source_url'])
        record['http_status'] = response.status_code
        if not body:
            raise RuntimeError('full text not found on page')
        if not pdf_url:
            raise RuntimeError('PDF link not found on page')
        record['pdf_url'] = pdf_url
        record['check_rule'] = filter_signature(job)
        reason = text_filter_reason(body, job)
        if reason:
            record.update(download_status='excluded_after_check', validation_status='', error_message=reason)
            return record

        header = [
            f'裁判字號：{meta.get("裁判字號", row["title"])}',
            f'裁判日期：{meta.get("裁判日期", row["judgment_date"])}',
            f'裁判案由：{meta.get("裁判案由", row["cause"])}',
            f'來源網址：{row["source_url"]}',
            f'擷取時間：{record["downloaded_at"]}',
        ]
        text_bytes = ('\n'.join(header) + '\n' + '=' * 40 + '\n\n' + body + '\n').encode('utf-8')
        (job_dir / txt_path).write_bytes(text_bytes)
        if job['save_html']:
            (job_dir / html_path).write_text(response.text, encoding='utf-8')
            record['html_filename'] = str(html_path)

        pdf = fetch('GET', pdf_url)
        if not pdf.content.startswith(b'%PDF'):
            raise RuntimeError('server did not return a PDF')
        (job_dir / pdf_path).write_bytes(pdf.content)

        record.update(
            txt_filename=str(txt_path),
            pdf_filename=str(pdf_path),
            txt_sha256=sha256(text_bytes),
            pdf_sha256=sha256(pdf.content),
            text_length=len(body),
            pdf_bytes=len(pdf.content),
            download_status='success',
            error_message='',
        )
        issues = []
        if len(body) < 100:
            issues.append('text shorter than 100 characters')
        if len(pdf.content) < 1024:
            issues.append('PDF smaller than 1 KB')
        if meta.get('裁判字號') and row['case_number'] not in re.sub(r'\s', '', meta['裁判字號']):
            issues.append('case number differs from listing')
        record['validation_status'] = 'passed' if not issues else 'failed: ' + '; '.join(issues)
    except SiteBlocked:
        raise
    except Exception as error:
        record.update(download_status='failed', validation_status='', error_message=str(error)[:500])
    return record


def run_download(job, trial_limit):
    job_dir, validation_dir = job_dirs(job)
    logger.info(f'\n== {job["name"]}')
    summary_file = validation_dir / 'search_summary.json'
    if not summary_file.exists():
        logger.warning('No verified search; run the download step again.')
        return
    summary = json.loads(summary_file.read_text(encoding='utf-8'))
    if summary['conditions'] != conditions_of(job):
        logger.warning('Criteria changed; run the download step again.')
        return
    if not summary['ready']:
        logger.warning(f'Skipped: {" ".join(summary["problems"])}')
        return

    included = [r for r in read_csv(validation_dir / 'search_results.csv') if r['inclusion_status'] == 'included']
    manifest = {r['source_id']: r for r in read_csv(validation_dir / 'manifest.csv')}
    for row in included:
        if row['source_id'] not in manifest:
            manifest[row['source_id']] = {
                **{f: row.get(f, '') for f in MANIFEST_FIELDS},
                'download_status': 'pending',
                'attempt_count': 0,
            }

    # Re-evaluate earlier downloads when the filters have changed.
    wanted = {row['source_id'] for row in included}
    for source_id, record in manifest.items():
        if source_id not in wanted:
            move_to_excluded(job_dir, validation_dir, record)
    for source_id in wanted:
        record = manifest[source_id]
        text_file = job_dir / record['txt_filename'] if record.get('txt_filename') else None
        if record['download_status'] == 'success' and text_file and text_file.is_file():
            reason = text_filter_reason(text_file.read_text(encoding='utf-8').split('=' * 40, 1)[-1], job)
            if reason:
                move_to_excluded(job_dir, validation_dir, record)
                record.update(
                    download_status='excluded_after_check',
                    validation_status='',
                    error_message=reason,
                    check_rule=filter_signature(job),
                )
        elif record['download_status'] == 'excluded_after_check' and record.get('check_rule') != filter_signature(job):
            record['download_status'] = 'pending'

    # Two records sharing a file name means one was overwritten: fetch both again.
    shared = Counter(r['pdf_filename'] for r in manifest.values() if r.get('pdf_filename'))
    for record in manifest.values():
        if record.get('pdf_filename') and shared[record['pdf_filename']] > 1:
            record.update(download_status='pending', validation_status='')

    def save():
        write_csv(validation_dir / 'manifest.csv', MANIFEST_FIELDS, [manifest[r['source_id']] for r in included])

    def finished(record):
        if record['download_status'] == 'excluded_after_check':
            return True
        return (
            record['download_status'] == 'success'
            and record.get('validation_status') == 'passed'
            and (job_dir / record['txt_filename']).exists()
            and (job_dir / record['pdf_filename']).exists()
        )

    save()
    todo = [row for row in included if not finished(manifest[row['source_id']])]
    done = len(included) - len(todo)
    if trial_limit:
        todo = todo[: max(trial_limit - done, 0)]
        logger.info(f'Trial mode: at most {trial_limit} cases per search.')
    minutes = len(todo) * 2 * (REQUEST_DELAY + 0.5) / 60
    logger.info(f'In scope {len(included)} | already done {done} | to download {len(todo)} (about {minutes:.0f} min)')

    tally = Counter()
    bar = tqdm(todo, desc='Downloading', unit='case') if todo else []
    for index, row in enumerate(bar, 1):
        record = download_one(row, job, job_dir, manifest[row['source_id']])
        manifest[row['source_id']] = record
        save()
        note = record['error_message'] or (
            '' if record['validation_status'] == 'passed' else record['validation_status']
        )
        level = logging.WARNING if record['download_status'] == 'failed' else logging.DEBUG
        logger.log(
            level, f'[{index}/{len(todo)}] {record["download_status"]} {row["court"]} {row["case_number"]} {note}'
        )
        tally[record['download_status']] += 1
        bar.set_postfix(ok=tally['success'], failed=tally['failed'], excluded=tally['excluded_after_check'])
    if todo:
        logger.info(
            f'Downloaded {tally["success"]} | failed {tally["failed"]} | excluded {tally["excluded_after_check"]}'
        )
