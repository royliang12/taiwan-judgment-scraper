"""Defendant IDs and the defendants.csv and judges.csv tables."""

import re
import unicodedata
from pathlib import Path

from .config import (
    RAW_FOLDER,
    RECORD_FOLDER,
    TABLE_FOLDER,
    job_dirs,
    job_folder,
    load_config,
    logger,
    output_root,
    read_csv,
    write_csv,
)
from .outcome import STEMS, read_outcome, resolve_aliases, sentences_for, shared_forfeiture
from .parse import officials, party_type, read_parties
from .text import clean_text, split_sections

CASE_COLUMNS = [
    'judgment_id',
    'court',
    'docket',
    'case_year',
    'case_word',
    'case_no',
    'judgment_date',
    'judgment_year',
    'case_type',
    'document_type',
    'cause',
]
TABLE_COLUMNS = CASE_COLUMNS + [
    'defendant_id',
    'defendant_name',
    'person_type',
    'org_type',
    'counsel_count',
    'counsel_appointment',
    'counsel_names',
    'verdict',
    'prison_months',
    'prison_days',
    'detention_days',
    'fine_ntd',
    'probation_months',
    'commutable',
    'commute_ntd_per_day',
    'labor_ntd_per_day',
    'service_hours',
    'treasury_payment_ntd',
    'protective_supervision',
    'forfeiture',
    'judges',
    'prosecutor_indict',
    'prosecutor_trial',
    'needs_review',
    'txt_filename',
    'txt_link',
    'source_url',
]


ID_COLUMNS = ['defendant_id', 'key']
OUTCOME_COLUMNS = TABLE_COLUMNS[TABLE_COLUMNS.index('verdict') : TABLE_COLUMNS.index('judges')]


def check_masked_names(rows, main_text):
    """When 主文 masks names (甲○○), flag the rows, or blank what cannot be attributed."""
    flat_main = re.sub(r'\s', '', main_text)
    masked_in_main = list(dict.fromkeys(re.findall(f'([{STEMS}])[○〇Ｏ]{{1,4}}', flat_main)))
    guessed = [r for r in rows if r['defendant_name'].replace(' ', '') not in flat_main]
    differ = [k for k in OUTCOME_COLUMNS if len({r.get(k, '') for r in guessed}) > 1]
    if len(masked_in_main) > 1 and set(differ) - {'forfeiture'}:
        # the letters usually follow the party list; when 主文 lists them in another order, nobody can tell who is who
        in_order = masked_in_main == sorted(masked_in_main, key=STEMS.index)
        for row in guessed:
            if in_order:
                row['needs_review'] = (
                    'masked names in 主文 were matched to the party list by order; check who got which'
                )
            else:
                row.update(dict.fromkeys(differ, ''))
                row['needs_review'] = (
                    'masked names in 主文 cannot be matched to people; columns that differ are left blank'
                )
    if len(masked_in_main) > len(rows):
        for row in rows:
            row['needs_review'] = row.get('needs_review') or '主文 names more people than the party list'


def case_key(record, preamble):
    """The first-instance case when an appeal names it, otherwise this judgment's own case."""
    court, number = record['court'], record['case_number']
    flat = re.split(r'起訴案號|偵查案號', re.sub(r'\s', '', preamble))[0]
    lower = re.search(r'不服(.{0,14}?(?:法院|本院))[^。]*?(\d{2,3}年度[^字。，]{1,10}字第\d+號)', flat)
    if lower:
        court, number = (court if '本院' in lower[1] else lower[1]), lower[2]
    return f'{court}|{number}'


def investigation_keys(preamble, first_court):
    """Investigation numbers (偵字) with their district; every court instance tends to quote them."""
    flat = re.sub(r'\s', '', preamble)
    default = re.search(r'(?:臺灣|福建)(.{2})地方', first_court)
    district, keys = default[1] if default else '', []
    pattern = (
        r'(?:(?:臺灣|福建)(.{2})地方(?:法院)?檢察署(?:檢察官)?)?'
        r'(\d{2,3})年度([^字。，、；：（）()]{0,6}偵[^字。，、]{0,4})字第(\d+(?:[、,]\d+)*)號'
    )
    for office, year, word, numbers in re.findall(pattern, flat):
        district = office or district  # 「、112年度偵字第2號」 keeps the office named before it
        if district:
            keys += [f'偵|{district}|{year}{word}{number}' for number in re.split('[、,]', numbers)]
    return keys


class DefendantIds:
    """Running numbers kept in one file, so that an ID never changes once it has been given."""

    def __init__(self):
        self.path = output_root() / RECORD_FOLDER / 'defendant_ids.csv'
        self.ids = {r['key']: r['defendant_id'] for r in read_csv(self.path)} if self.path.is_file() else {}

    def get(self, keys):
        """Return (ID, other IDs); any key already known reuses its ID, and all keys are remembered."""
        known = list(dict.fromkeys(self.ids[k] for k in keys if k in self.ids))
        if known:
            number = known[0]
        else:
            number = f'D{max((int(i[1:]) for i in self.ids.values()), default=0) + 1:06d}'
        for key in keys:
            self.ids.setdefault(key, number)
        return number, known[1:]

    def save(self):
        write_csv(self.path, ID_COLUMNS, [{'defendant_id': i, 'key': k} for k, i in self.ids.items()])


def defendant_rows(record, text, ids):
    sections = split_sections(text)
    judgment_id = Path(record['txt_filename']).stem
    docket = re.match(r'(\d+)年度(.+?)字第([\d-]+)號', record['case_number'])
    case = {
        'judgment_id': judgment_id,
        'court': record['court'],
        'docket': record['case_number'],
        'case_year': docket[1] if docket else '',
        'case_word': docket[2] if docket else '',
        'case_no': docket[3] if docket else '',
        'judgment_date': record['judgment_date'],
        'judgment_year': record['judgment_date'][:4],
        'case_type': record['case_type'],
        'document_type': record['document_kind'],
        'cause': record['cause'],
        'txt_filename': record['txt_filename'],
        # relative to the CSV, so the link survives moving the whole search folder
        'txt_link': f'=HYPERLINK("{Path(record["txt_filename"]).as_posix()}","開啟TXT")',
        'source_url': record['source_url'],
        **officials(text),
    }
    people = read_parties(sections['preamble'])
    if not people:
        return [{**case, 'needs_review': 'no defendant recognised'}]
    names = [p['name'] for p in people]
    main_text = resolve_aliases(sections['main_text'], names)
    shared = shared_forfeiture(sections['main_text'], names) if len(names) > 1 else ''
    first_case = case_key(record, sections['preamble'])
    rows = []
    for person in people:
        roles = set(person['counsel'].values())
        part = sentences_for(main_text, person['name'], names)
        # a masked name cannot show that two judgments concern the same person
        masked = re.search('[○〇Ｏ]', person['name'])
        if masked:
            keys = [f'{judgment_id}|{person["name"]}']
        else:
            first_court = first_case.split('|')[0]
            keys = [
                f'{case}|{person["name"]}'
                for case in [first_case] + investigation_keys(sections['preamble'], first_court)
            ]
        number, others = ids.get(keys)
        row = {
            **case,
            'defendant_id': number,
            'defendant_name': person['name'],
            **dict(zip(('person_type', 'org_type'), party_type(person['name']))),
            'counsel_count': len(person['counsel']),
            'counsel_appointment': '無' if not roles else '混合' if len(roles) > 1 else roles.pop(),
            'counsel_names': '；'.join(person['counsel']),
            **read_outcome(part),
        }
        if shared and part and shared not in part and re.match('有罪|上訴駁回', row['verdict']):
            row['forfeiture'] = read_outcome(part + shared)['forfeiture']
        if (
            row['verdict'].startswith('有罪')
            and '免刑' not in part
            and not row.get('needs_review')
            and all(row[k] == '' for k in ('prison_months', 'detention_days', 'fine_ntd'))
        ):
            row['needs_review'] = (
                'the sentence is listed in the appendix (附表)'
                if '附表' in part
                else 'guilty but no sentence read; see 主文'
            )
        if sections['main_text'] and not part:
            row['needs_review'] = 'cannot match 主文 to this defendant'
        if others:
            row['needs_review'] = f'may be the same person as {"、".join(others)}'
        rows.append(row)
    check_masked_names(rows, sections['main_text'])
    return rows


def structure_job(job, ids):
    job_dir, validation_dir = job_dirs(job)
    if not (validation_dir / 'manifest.csv').is_file():
        logger.warning(f'{job["name"]}: nothing downloaded yet - run the download step first')
        return
    rows = []
    for record in read_csv(validation_dir / 'manifest.csv'):
        source = job_dir / record['txt_filename'] if record.get('txt_filename') else None
        if record['download_status'] != 'success' or source is None or not source.is_file():
            continue
        body = source.read_text(encoding='utf-8').partition('=' * 40)[2]
        body = re.sub('[\uf900-\ufaff]', lambda m: unicodedata.normalize('NFKC', m[0]), body)
        rows += defendant_rows(record, clean_text(body), ids)
    ids.save()
    table_dir = job_folder(TABLE_FOLDER, job)
    for row in rows:
        # link from the table to the downloaded file, relative so the output folder can be moved
        target = f'../../{RAW_FOLDER}/{job_dir.name}/{row["txt_filename"]}'
        row['txt_link'] = f'=HYPERLINK("{target}","開啟TXT")'
    judges = [{'judge_id': name, **row} for row in rows for name in row.get('judges', '').split('；') if name]
    judges.sort(key=lambda r: (r['judge_id'], r['judgment_date'], r.get('defendant_id', '')))
    write_csv(table_dir / 'defendants.csv', TABLE_COLUMNS, rows)
    write_csv(table_dir / 'judges.csv', ['judge_id'] + TABLE_COLUMNS, judges)
    review = sum(bool(r.get('needs_review')) for r in rows)
    logger.info(f'{job["name"]}: {len(rows)} defendant rows | {len(judges)} judge rows | to review {review}')


def structure():
    jobs, _ = load_config()
    ids = DefendantIds()
    for job in jobs:
        try:
            structure_job(job, ids)
        except Exception as error:
            logger.error(f'{job["name"]}: structuring failed - {error}')
