"""Clean the downloaded text and split it into sections."""

import re
import unicodedata
from collections import Counter

from .config import TABLE_FOLDER, TEXT_FOLDER, job_dirs, job_folder, load_config, logger, read_csv, write_csv

SECTION_NAMES = ['preamble', 'main_text', 'facts', 'reasoning', 'closing', 'appendix']
SECTION_FIELDS = (
    ['source_id', 'court', 'case_number', 'judgment_date', 'cause', 'document_kind'] + SECTION_NAMES + ['txt_filename']
)
HEADINGS = {
    '主文': 'main_text',
    '事實': 'facts',
    '犯罪事實': 'facts',
    '理由': 'reasoning',
    '事實及理由': 'reasoning',
    '事實理由': 'reasoning',
    '犯罪事實及理由': 'reasoning',
    '理由要領': 'reasoning',
    '事實及理由要領': 'reasoning',
}
PARTY = re.compile(
    r'^(公\s*訴\s*人|上\s*訴\s*人|聲\s*請\s*人|被\s*告|原\s*告|輔\s*佐\s*人|選任辯護人|指定辯護人)(\s+|$)'
)
NEW_PARAGRAPH = re.compile(
    r'^(?:[一二三四五六七八九十]{1,3}、|[壹貳參肆伍陸柒捌玖拾]{1,2}、|[甲乙丙丁戊]、'
    r'|[（(][一二三四五六七八九十0-9０-９]{1,3}[)）]|[㈠-㈩⑴-⒇⒈-⒛①-⑳]|[0-9]{1,2}[.．、](?![0-9])'
    r'|【|附[件表錄]|據上|上列|以上正本|如不服|中\s*華\s*民\s*國\s*[0-9○一二三四五六七八九十百]|書\s*記\s*官)'
)
TABLE_CHARS = re.compile(r'[─-╿]')
DATE_LINE = re.compile(r'^中華民國.{1,5}年.{1,3}月.{1,4}日')


def compact(text):
    return re.sub(r'\s', '', text)


def display_width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in 'WFA' else 1 for ch in text)


def wrap_width(lines):
    """Column at which an older judgment was hard-wrapped, or 0 if it was not."""
    widths = [w for w in map(display_width, lines) if w >= 40]
    if not widths:
        return 0
    width = Counter(widths).most_common(1)[0][0]
    near = sum(abs(w - width) <= 2 for w in widths)
    return width if width <= 90 and near >= max(5, 0.4 * len(widths)) else 0


def tidy_line(line):
    if TABLE_CHARS.search(line):
        return line  # keep table layout
    short = compact(line)
    if short in HEADINGS or DATE_LINE.match(short):
        return short
    line = re.sub(r'[ \t\u3000]+', ' ', line).strip()
    party = PARTY.match(line)
    if party:
        line = f'{compact(party.group(1))} {line[party.end() :]}'.strip()
    return line


def drop_line_numbers(lines):
    """The site's text sometimes carries its line-number column: 1, 2, 3 … one per line."""
    drop, i = set(), 0
    while i < len(lines):
        if lines[i].strip() == '1':
            last, want = i, 2
            for j in range(i + 1, len(lines)):
                if lines[j].strip() == str(want):
                    last, want = j, want + 1
                elif lines[j].strip():
                    break
            if want > 10:  # at least ten in a row, so a short numbered table survives
                drop.update(range(i, last + 1))
                i = last
        i += 1
    return [line for k, line in enumerate(lines) if k not in drop]


def clean_text(body):
    """Rejoin hard-wrapped lines and remove layout spacing; wording is unchanged."""
    lines = [line.rstrip() for line in body.replace('\r', '').replace('\xa0', ' ').split('\n')]
    lines = drop_line_numbers(lines)
    width = wrap_width(lines)
    result, previous = [], None  # previous: raw line that may continue
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            previous = None
            continue
        continues = (
            width
            and previous is not None
            and display_width(previous) >= width - 3
            and compact(previous) not in HEADINGS
            and compact(stripped) not in HEADINGS
            and not NEW_PARAGRAPH.match(stripped)
            and not PARTY.match(stripped)
            and not TABLE_CHARS.search(previous + stripped)
        )
        if continues:
            tail = tidy_line(stripped)
            space = ' ' if result[-1][-1:].isascii() and result[-1][-1:].isalnum() and tail[:1].isascii() else ''
            result[-1] += space + tail
        else:
            result.append(tidy_line(raw))
        previous = raw
    return '\n'.join(result)


def split_sections(text):
    """Split cleaned text on its headings. Unmatched text stays in the current section."""
    parts = {name: [] for name in SECTION_NAMES}
    current = 'preamble'
    transcript = False  # 宣示筆錄 number their headings: 一、主文：
    for line in text.split('\n'):
        if current not in ('closing', 'appendix'):
            if line in HEADINGS:
                current = HEADINGS[line]
                continue
            # 主文 sometimes ends at a numbered or unusual heading, e.g. 「二、犯罪事實：」
            if current == 'main_text':
                title = re.sub(r'^[一二三四五六]、|[：:；;]$', '', compact(line))
                if re.fullmatch(r'(?:犯罪)?事實(?:及(?:理由|證據)(?:及?理由|名稱)?)?', title):
                    current = 'reasoning' if '理由' in title else 'facts'
                    continue
            item = re.match(r'^[一二三四五六]、(.+?)[：:]?$', compact(line))
            if item and item[1] == '主文' and not parts['main_text']:
                current, transcript = 'main_text', True
                continue
            if item and transcript and item[1].endswith('事實要旨'):
                current = 'facts'
                continue
            if item and transcript and item[1].startswith('處罰條文'):
                current = 'reasoning'
                continue
        if current not in ('preamble', 'closing', 'appendix') and DATE_LINE.match(line):
            current = 'closing'
        elif current == 'closing' and re.match(r'^【?附[件表錄]', line):
            current = 'appendix'
        parts[current].append(line)
    return {name: '\n'.join(lines) for name, lines in parts.items()}


def process_job(job):
    """Write the cleaned copies and one row per case to sections.csv."""
    job_dir, validation_dir = job_dirs(job)
    text_dir, table_dir = job_folder(TEXT_FOLDER, job), job_folder(TABLE_FOLDER, job)
    rows, written = [], set()
    for record in read_csv(validation_dir / 'manifest.csv'):
        source = job_dir / record['txt_filename'] if record.get('txt_filename') else None
        if record['download_status'] != 'success' or source is None or not source.is_file():
            continue
        header, _, body = source.read_text(encoding='utf-8').partition('=' * 40)
        text = clean_text(body)
        target = text_dir / record['txt_filename']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(header + '=' * 40 + '\n\n' + text + '\n', encoding='utf-8')
        written.add(target)
        rows.append({**record, **split_sections(text)})
    for old in text_dir.rglob('*.txt'):
        if old not in written:
            old.unlink()  # derived copy of a case no longer included
    write_csv(table_dir / 'sections.csv', SECTION_FIELDS, rows)
    missing = sum(not row['main_text'] for row in rows)
    logger.info(f'{job["name"]}: cleaned {len(rows)} | without a 主文 section {missing}')


def process():
    """Step 4: clean the downloaded text and split it into sections."""
    jobs, _ = load_config()
    for job in jobs:
        try:
            process_job(job)
        except Exception as error:
            logger.error(f'{job["name"]}: processing failed - {error}')
