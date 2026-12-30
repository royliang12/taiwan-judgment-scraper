"""Settings, reference data, config.yaml, logging and file helpers."""

import csv
import datetime as dt
import hashlib
import logging
import re
import sys
import time
from pathlib import Path

import yaml
from tqdm.auto import tqdm

CONFIG_FILE = Path('config.yaml').resolve()


def output_root():
    """output_dir from config.yaml (absolute or relative to this folder); default "output"."""
    try:
        config = yaml.safe_load(CONFIG_FILE.read_text(encoding='utf-8-sig')) or {}
    except (OSError, yaml.YAMLError):
        config = {}  # load_config() reports the problem
    return Path(str(config.get('output_dir') or 'output').strip()).expanduser().resolve()


OUTPUT_ROOT = output_root()
# folders inside the output folder; each holds one sub-folder per search
RAW_FOLDER = '1_原始檔'  # TXT and PDF as downloaded
TEXT_FOLDER = '2_整理全文'  # cleaned text
TABLE_FOLDER = '3_編碼'  # defendants.csv, judges.csv, sections.csv
RECORD_FOLDER = '紀錄'  # logs, summary and the files needed to resume
BASE_URL = 'https://judgment.judicial.gov.tw/FJUD/'

REQUEST_DELAY = 1.0  # minimum seconds between requests (plus 0-1 s jitter); do not lower
MAX_ATTEMPTS = 4
TIMEOUT = 60
RESULT_CAP = 500  # the site exposes at most 500 results per query


class TqdmHandler(logging.Handler):
    """Console handler that does not break progress bars."""

    def emit(self, record):
        tqdm.write(self.format(record), file=sys.stdout)


logger = logging.getLogger('judgment')
logger.setLevel(logging.DEBUG)
logger.propagate = False


def setup_logging():
    """Log to the console and to logs/ in the output folder."""
    log_dir = OUTPUT_ROOT / RECORD_FOLDER / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    file_handler = logging.FileHandler(log_dir / f'run_{dt.datetime.now():%Y%m%d_%H%M%S}.log', encoding='utf-8')
    file_handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(file_handler)
    logger.addHandler(TqdmHandler(logging.INFO))


COURTS = {
    'JCC': '憲法法庭',
    'TPC': '司法院刑事補償法庭',
    'TPU': '司法院－訴願決定',
    'TPS': '最高法院',
    'TPA': '最高行政法院(含改制前行政法院)',
    'TPP': '懲戒法院－懲戒法庭',
    'TPJ': '懲戒法院－職務法庭',
    'TPH': '臺灣高等法院',
    '001': '臺灣高等法院－訴願決定',
    'TPB': '臺北高等行政法院 高等庭(含改制前臺北高等行政法院)',
    'TPT': '臺北高等行政法院 地方庭',
    'TCB': '臺中高等行政法院 高等庭(含改制前臺中高等行政法院)',
    'TCT': '臺中高等行政法院 地方庭',
    'KSB': '高雄高等行政法院 高等庭(含改制前高雄高等行政法院)',
    'KST': '高雄高等行政法院 地方庭',
    'IPC': '智慧財產及商業法院',
    'TCH': '臺灣高等法院 臺中分院',
    'TNH': '臺灣高等法院 臺南分院',
    'KSH': '臺灣高等法院 高雄分院',
    'HLH': '臺灣高等法院 花蓮分院',
    'TPD': '臺灣臺北地方法院',
    'SLD': '臺灣士林地方法院',
    'PCD': '臺灣新北地方法院',
    'ILD': '臺灣宜蘭地方法院',
    'KLD': '臺灣基隆地方法院',
    'TYD': '臺灣桃園地方法院',
    'SCD': '臺灣新竹地方法院',
    'MLD': '臺灣苗栗地方法院',
    'TCD': '臺灣臺中地方法院',
    'CHD': '臺灣彰化地方法院',
    'NTD': '臺灣南投地方法院',
    'ULD': '臺灣雲林地方法院',
    'CYD': '臺灣嘉義地方法院',
    'TND': '臺灣臺南地方法院',
    'KSD': '臺灣高雄地方法院',
    'CTD': '臺灣橋頭地方法院',
    'HLD': '臺灣花蓮地方法院',
    'TTD': '臺灣臺東地方法院',
    'PTD': '臺灣屏東地方法院',
    'PHD': '臺灣澎湖地方法院',
    'KMH': '福建高等法院金門分院',
    'KMD': '福建金門地方法院',
    'LCD': '福建連江地方法院',
    'KSY': '臺灣高雄少年及家事法院',
}
# Presets accepted in "courts", in addition to individual court names.
COURT_GROUPS = {
    '地方法院': [code for code in COURTS if code.endswith('D')],
    '高等法院': ['TPH', 'TCH', 'TNH', 'KSH', 'HLH', 'KMH'],
    '高等行政法院': ['TPB', 'TCB', 'KSB'],
    '行政訴訟地方庭': ['TPT', 'TCT', 'KST'],
    '懲戒法院': ['TPP', 'TPJ'],
}
CASE_TYPES = {'憲法': 'C', '民事': 'V', '家事': 'U', '刑事': 'M', '行政': 'A', '懲戒': 'P'}
CASE_TYPE_NAMES = {code: name for name, code in CASE_TYPES.items()}

LIST_KEYS = ('case_types', 'courts', 'include_types', 'exclude_types', 'require_text', 'exclude_text')
TEXT_KEYS = (
    'date_from',
    'date_to',
    'case_year',
    'case_code',
    'number_from',
    'number_to',
    'cause',
    'main_text',
    'full_text',
)
CONFIG_KEYS = ('name', 'expected_count', 'save_html') + LIST_KEYS + TEXT_KEYS
CONDITION_KEYS = LIST_KEYS + TEXT_KEYS

SEARCH_FIELDS = [
    'source_id',
    'court',
    'year',
    'case_type',
    'case_number',
    'judgment_date',
    'cause',
    'document_kind',
    'title',
    'source_url',
    'slice',
    'page',
    'inclusion_status',
    'exclusion_reason',
    'court_code',
]
MANIFEST_FIELDS = [
    'source_id',
    'court',
    'year',
    'case_type',
    'case_number',
    'judgment_date',
    'cause',
    'document_kind',
    'keyword',
    'source_url',
    'local_filename',
    'download_status',
    'validation_status',
    'error_message',
    'pdf_url',
    'txt_filename',
    'pdf_filename',
    'html_filename',
    'txt_sha256',
    'pdf_sha256',
    'text_length',
    'pdf_bytes',
    'http_status',
    'downloaded_at',
    'attempt_count',
    'court_code',
    'check_rule',
]


def normalize(text):
    return re.sub(r'\s+', '', str(text or '')).replace('台', '臺')


def as_list(value):
    if value is None or value == '':
        return []
    if not isinstance(value, list):
        value = re.split(r'[\n、,，]', str(value))
    return [str(item).strip() for item in value if item is not None and str(item).strip()]


def court_codes(names):
    lookup = {normalize(name): code for code, name in COURTS.items()}
    codes = []
    for name in names:
        key = normalize(name)
        if key in lookup:  # an exact court name takes precedence
            codes.append(lookup[key])
            continue
        if key in COURT_GROUPS:
            codes.extend(COURT_GROUPS[key])
            continue
        matches = [code for code, full in COURTS.items() if key in normalize(full)]
        if len(matches) != 1:
            candidates = [COURTS[code] for code in matches] or 'none'
            raise ValueError(f'Unknown court "{name}". Use the name shown on the website. Candidates: {candidates}')
        codes.append(matches[0])
    return list(dict.fromkeys(codes))


def case_type_codes(names):
    codes = []
    for name in names:
        key = name.replace('案件', '')
        if key not in CASE_TYPES:
            raise ValueError(f'Unknown case type "{name}". Allowed values: {", ".join(CASE_TYPES)}')
        codes.append(CASE_TYPES[key])
    return codes


def parse_date(text):
    """Accepts Gregorian (2018/01/01) or ROC (107/01/01) dates."""
    if not text:
        return None
    parts = re.findall(r'\d+', str(text))
    if len(parts) != 3:
        raise ValueError(f'Invalid date "{text}". Expected YYYY/MM/DD.')
    year, month, day = map(int, parts)
    return dt.date(year + 1911 if year < 1911 else year, month, day)


def prepare_job(item):
    unknown = [key for key in item if key not in CONFIG_KEYS]
    if unknown:
        raise ValueError(f'Unrecognised keys: {unknown}')
    job = {key: ('' if item.get(key) is None else item.get(key)) for key in CONFIG_KEYS}
    job['name'] = str(job['name']).strip()
    if not job['name']:
        raise ValueError('Every search requires a "name".')
    for key in LIST_KEYS:
        job[key] = as_list(job[key])
    for key in TEXT_KEYS:
        job[key] = str(job[key]).strip()
    job['save_html'] = str(job['save_html']).strip().lower() in ('true', 'yes')
    job['_courts'] = court_codes(job['courts'])
    job['_types'] = case_type_codes(job['case_types'])
    job['_from'], job['_to'] = parse_date(job['date_from']), parse_date(job['date_to'])
    if job['_from'] and job['_to'] and job['_from'] > job['_to']:
        raise ValueError('date_from is later than date_to.')
    return job


def load_config():
    """Re-read on every step. Returns (searches, trial_limit)."""
    try:
        config = yaml.safe_load(CONFIG_FILE.read_text(encoding='utf-8-sig')) or {}
    except yaml.YAMLError as error:
        mark = getattr(error, 'problem_mark', None)
        where = f' near line {mark.line + 1}' if mark else ''
        raise SystemExit(f'config.yaml is not valid YAML{where}. Check indentation and use half-width colons.')
    jobs, names = [], set()
    for index, item in enumerate(config.get('searches') or [], 1):
        try:
            job = prepare_job(item or {})
            if job['name'] in names:
                raise ValueError('Duplicate name.')
            names.add(job['name'])
            jobs.append(job)
        except ValueError as error:
            logger.warning(f'Search #{index} skipped: {error}')
    if not jobs:
        logger.warning('config.yaml contains no runnable search.')
    return jobs, int(config.get('trial_limit') or 0)


def conditions_of(job):
    return {key: job[key] for key in CONDITION_KEYS}


def safe_name(text):
    return re.sub(r'[\\/:*?"<>|\r\n\t]', '_', str(text)).strip() or 'untitled'


def timestamp():
    return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write_csv(path, fields, rows):
    """Atomic write; waits if the file is locked (for example, open in Excel)."""
    temp = path.with_name(path.name + '.tmp')
    with open(temp, 'w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    for attempt in range(20):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 0:
                logger.warning(f'{path.name} is locked. Close it to continue.')
            time.sleep(3)
    raise PermissionError(f'Cannot write {path}.')


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline='', encoding='utf-8-sig') as handle:
        return list(csv.DictReader(handle))


def job_dirs(job):
    """(folder of the downloaded files, folder of the records) of one search."""
    return job_folder(RAW_FOLDER, job), job_folder(RECORD_FOLDER, job)


def job_folder(kind, job):
    folder = OUTPUT_ROOT / kind / safe_name(job['name'])
    folder.mkdir(parents=True, exist_ok=True)
    return folder
