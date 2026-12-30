"""Reconciliation, summary statistics and the steps of the download run."""

import json
import logging
from collections import Counter

import pandas as pd

from .config import (
    OUTPUT_ROOT,
    RECORD_FOLDER,
    conditions_of,
    job_dirs,
    load_config,
    logger,
    read_csv,
    write_csv,
)
from .download import run_download
from .search import SiteBlocked, run_search
from .text import process


def reconcile(job):
    job_dir, validation_dir = job_dirs(job)
    summary_file = validation_dir / 'search_summary.json'
    if not summary_file.exists():
        logger.warning(f'{job["name"]}: no search result to reconcile.')
        return None
    summary = json.loads(summary_file.read_text(encoding='utf-8'))
    rows = read_csv(validation_dir / 'search_results.csv')
    manifest = {r['source_id']: r for r in read_csv(validation_dir / 'manifest.csv')}

    included = [r for r in rows if r['inclusion_status'] == 'included']
    excluded = [r for r in rows if r['inclusion_status'] == 'excluded']
    duplicates = [r for r in rows if r['inclusion_status'] == 'duplicate']

    def status(row):
        return manifest.get(row['source_id'], {}).get('download_status', 'pending')

    succeeded = [r for r in included if status(r) == 'success']
    failed = [r for r in included if status(r) == 'failed']
    filtered = [r for r in included if status(r) == 'excluded_after_check']
    pending = [r for r in included if status(r) not in ('success', 'failed', 'excluded_after_check')]
    invalid = [r for r in succeeded if manifest[r['source_id']].get('validation_status') != 'passed']
    in_scope = [r for r in included if status(r) != 'excluded_after_check']

    pdf_names = [manifest[r['source_id']]['pdf_filename'] for r in succeeded]
    checks = [
        (
            'expected_count equals site total',
            str(summary['expected_count']).replace(',', '').strip() == str(summary['site_total']),
        ),
        ('site total equals listed rows', summary['site_total'] == len(rows)),
        ('listed = included + excluded + duplicate', len(rows) == len(included) + len(excluded) + len(duplicates)),
        (
            'included = succeeded + failed + filtered + pending',
            len(included) == len(succeeded) + len(failed) + len(filtered) + len(pending),
        ),
        ('no pending downloads', not pending),
        ('all downloaded files pass validation', not invalid),
        (
            'every successful case has its own TXT and PDF',
            len(set(pdf_names)) == len(pdf_names)
            and all(
                (job_dir / manifest[r['source_id']][key]).is_file()
                for r in succeeded
                for key in ('txt_filename', 'pdf_filename')
            ),
        ),
        (
            'no out-of-scope document types',
            not any(
                r['document_kind'] in job['exclude_types']
                or (job['include_types'] and r['document_kind'] not in job['include_types'])
                for r in in_scope
            ),
        ),
    ]
    passed = all(ok for _, ok in checks)

    overview = {
        'name': job['name'],
        'expected': summary['expected_count'],
        'site_total': summary['site_total'],
        'duplicate': len(duplicates),
        'excluded': len(excluded) + len(filtered),
        'in_scope': len(in_scope),
        'succeeded': len(succeeded),
        'failed': len(failed),
        'pending': len(pending),
        'result': 'complete' if passed and not failed else 'incomplete',
    }
    for label, ok in checks:
        if not ok:
            logger.warning(f'{job["name"]}: check failed - {label}')

    statistics = []
    groups = (
        ('court', lambda r: r['court']),
        ('year', lambda r: r['judgment_date'][:4]),
        ('case_type', lambda r: r['case_type']),
        ('document_type', lambda r: r['document_kind']),
        ('cause', lambda r: r['cause']),
    )
    for group, key in groups:
        for value, count in sorted(Counter(map(key, succeeded)).items(), key=lambda x: (-x[1], x[0])):
            statistics.append({'name': job['name'], 'group': group, 'value': value, 'count': count})
    return overview, statistics


def resume_point(job):
    """(done, total) if an identical, verified search was interrupted mid-download."""
    _, validation_dir = job_dirs(job)
    try:
        summary = json.loads((validation_dir / 'search_summary.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    unchanged = (
        summary.get('ready')
        and summary.get('conditions') == conditions_of(job)
        and str(summary.get('expected_count')) == str(job['expected_count'])
        and (validation_dir / 'search_results.csv').exists()
    )
    if not unchanged:
        return None
    done = sum(
        r['download_status'] in ('success', 'excluded_after_check') for r in read_csv(validation_dir / 'manifest.csv')
    )
    return (done, summary['included']) if done < summary['included'] else None


def verify():
    """Step 1: search and verify the result count."""
    jobs, _ = load_config()
    for job in jobs:
        try:
            point = resume_point(job)
            if point:
                logger.info(f'\n== {job["name"]}')
                logger.info(f'Resuming: {point[0]}/{point[1]} done; reusing the verified listing.')
                continue
            run_search(job)
        except SiteBlocked as error:
            logger.error(str(error))
            break
        except Exception as error:
            logger.error(f'{job["name"]}: search failed - {error}')


def download():
    """Step 2: download TXT and PDF for verified searches."""
    jobs, trial_limit = load_config()
    for job in jobs:
        try:
            run_download(job, trial_limit)
        except SiteBlocked as error:
            logger.error(str(error))
            break
        except Exception as error:
            logger.error(f'{job["name"]}: download interrupted - {error}')


def report():
    """Step 3: reconcile and summarise."""
    jobs, _ = load_config()
    results = [result for result in map(reconcile, jobs) if result]
    if not results:
        logger.warning('Nothing to report.')
        return
    overview = [item for item, _ in results]
    statistics = [item for _, items in results for item in items]
    columns = list(overview[0])
    totals = {'name': 'TOTAL', 'expected': '', 'result': ''}
    for column in ('site_total', 'duplicate', 'excluded', 'in_scope', 'succeeded', 'failed', 'pending'):
        totals[column] = sum(item[column] for item in overview)
    table = pd.DataFrame(overview + [totals])[columns]
    write_csv(OUTPUT_ROOT / RECORD_FOLDER / 'summary.csv', columns, overview + [totals])
    logger.info('\n== Summary')
    logger.info(table.to_string(index=False))
    if statistics:
        frame = pd.DataFrame(statistics)
        for group in ('court', 'year', 'case_type'):
            logger.info(f'\nDownloaded cases by {group}')
            pivot = frame[frame['group'] == group].pivot_table(
                index='value', columns='name', values='count', aggfunc='sum', fill_value=0
            )
            logger.info(pivot.to_string())
    logger.info(f'\nSummary: {OUTPUT_ROOT / RECORD_FOLDER / "summary.csv"}')
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler):
            logger.info(f'Log: {handler.baseFilename}')


def run_all():
    verify()
    download()
    report()
    process()
