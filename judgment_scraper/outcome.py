"""Sentences and conditions in 主文, and which words concern which defendant."""

import re
import unicodedata

DIGITS = {
    '零': 0,
    '〇': 0,
    '○': 0,
    '一': 1,
    '壹': 1,
    '二': 2,
    '貳': 2,
    '兩': 2,
    '三': 3,
    '參': 3,
    '叁': 3,
    '四': 4,
    '肆': 4,
    '五': 5,
    '伍': 5,
    '六': 6,
    '陸': 6,
    '七': 7,
    '柒': 7,
    '八': 8,
    '捌': 8,
    '九': 9,
    '玖': 9,
}
UNITS = {'十': 10, '拾': 10, '百': 100, '佰': 100, '千': 1000, '仟': 1000}
NUMBER = r'[0-9０-９,，零〇○一壹二貳兩三參叁四肆五伍六陸七柒八捌九玖十拾百佰千仟萬億廿卅]+'


def to_int(text):
    """Arabic, Chinese and formal numerals, e.g. 貳拾伍萬 -> 250000."""
    total = section = digit = 0
    text = text.replace('廿', '二十').replace('卅', '三十')
    for ch in unicodedata.normalize('NFKC', text).replace(',', ''):
        if ch.isdigit():
            digit = digit * 10 + int(ch)
        elif ch in DIGITS:
            digit = DIGITS[ch]
        elif ch in UNITS:
            section += (digit or 1) * UNITS[ch]
            digit = 0
        elif ch in '萬億':
            total += (section + digit or 1) * (10000 if ch == '萬' else 100000000)
            section = digit = 0
    return total + section + digit


def one_value(values, sentence_text):
    """A single value, the last 應執行 value, or None when several compete."""
    if len(set(values)) <= 1:
        return values[0] if values else ''
    return None if '應執行' not in sentence_text else values[-1]


EXTRA_KEYS = [
    'commutable',
    'commute_ntd_per_day',
    'labor_ntd_per_day',
    'service_hours',
    'treasury_payment_ntd',
    'protective_supervision',
    'forfeiture',
]


PENALTY_CLAUSE = re.compile(
    r'處(?:有期徒刑|拘役|罰金|無期|死刑)|^(?:各|均)?處|減為|易科|易服|折算|緩刑|應執行|罪$|累犯'
    r'|保護管束|義務勞務|支付|繳納|併科|科罰金|免刑|無罪|駁回|撤銷'
)


def read_forfeiture(flat):
    found = []
    for segment in re.split('[。；]', flat):
        clauses = segment.split('，')
        hits = [i for i, c in enumerate(clauses) if re.search('沒收|追徵|抵償|銷燬', c)]
        if '沒收' not in segment or not hits:
            continue
        start = max((i + 1 for i in range(hits[0]) if PENALTY_CLAUSE.search(clauses[i])), default=0)
        found.append('，'.join(clauses[start : hits[-1] + 1]))
    return ''.join(s + '。' for s in dict.fromkeys(found))


def read_conditions(flat, result):
    """易科罰金、易服勞役、緩刑條件與沒收, as stated in 主文."""
    custodial = result['prison_months'] != '' or result['detention_days'] != ''
    result['commutable'] = (
        '是' if '易科罰金' in flat else '否' if custodial and result['prison_months'] != '無期徒刑' else ''
    )
    rates = {'commute_ntd_per_day': [], 'labor_ntd_per_day': []}
    for sentence in re.split(r'[。]', flat):
        start = 0
        for found in re.finditer(
            rf'({NUMBER})元(?:[（(]?即(?:新臺幣|新台幣)({NUMBER})元[）)]?|[（(]?即[^，；。）)]{{0,12}}[）)]?)?折?折算',
            sentence,
        ):
            before, start = sentence[start : found.start()], found.end()
            if '易科罰金' in before:
                rates['commute_ntd_per_day'].append(to_int(found[2] or found[1]))
            if '勞役' in before:
                rates['labor_ntd_per_day'].append(to_int(found[2] or found[1]))
    rates['service_hours'] = [
        to_int(v)
        for v in re.findall(rf'({NUMBER})小時(?:之)?義務勞務', flat) + re.findall(rf'義務勞務({NUMBER})小時', flat)
    ]
    money = r'(?:新臺幣|新台幣)'
    paid = (
        rf'(?:公庫|國庫)[^。]{{0,90}}?(?:支付|繳納|繳交|給付){money}?({NUMBER})元'
        rf'|(?:支付|繳納|給付)[^。，]{{0,20}}?(?:公庫|國庫){money}({NUMBER})元'
    )
    rates['treasury_payment_ntd'] = []
    for found in re.finditer(paid, flat):
        total = re.match(rf'，(?:合)?共(?:計)?{money}?({NUMBER})元', flat[found.end() :])  # instalments
        rates['treasury_payment_ntd'].append(to_int(total[1] if total else found[1] or found[2]))
    for key, values in rates.items():
        value = one_value(values, flat)
        result[key] = '' if value is None else value
        if value is None:
            result['needs_review'] = 'several sentences; see 主文'
    result['protective_supervision'] = '是' if '保護管束' in flat else ''


def read_outcome(text):
    flat = re.sub(r'\s', '', text)
    result = dict.fromkeys(
        ['verdict', 'prison_months', 'prison_days', 'detention_days', 'fine_ntd', 'probation_months'] + EXTRA_KEYS, ''
    )
    if not flat:
        return result
    flat = re.sub(r'有期徒(?!刑)', '有期徒刑', flat)
    result['forfeiture'] = read_forfeiture(flat)
    # 「處有期徒刑陸月…，減為有期徒刑參月」: only the reduced term counts
    term = rf'(?:有期徒刑|拘役)(?:{NUMBER}年)?(?:{NUMBER}(?:個)?月)?(?:又)?(?:{NUMBER}日)?'
    between = r'(?:[，。；](?:併科罰金|如易科罰金|罰金如易|如易服|以|均以|累犯)[^，。；]*)*'
    flat = re.sub(rf'{term}(?={between}[，。；](?:各|均)?減為)', '', flat)
    guilty = bool(
        re.search(r'犯.{0,80}?(?:處|科)|免刑', flat)
        or re.search(r'(?:處|科)(?:有期徒刑|拘役|罰金|無期徒刑|死刑)', flat)
        or re.search(r'應執行(?:有期徒刑|拘役|罰金)', flat)
        or re.search(r'^.{0,40}處(?:有期徒刑|拘役|罰金)', flat)
    )
    kinds = [k for k in ('無罪', '免訴', '不受理', '管轄錯誤') if k in flat]
    if guilty:
        result['verdict'] = '有罪' if not kinds else f'有罪（部分{"、".join(kinds)}）'
    elif kinds:
        result['verdict'] = '、'.join(kinds)
    elif '上訴駁回' in flat:
        result['verdict'] = '上訴駁回'
    if '無期徒刑' in flat:
        result['prison_months'] = '無期徒刑'
    executed = ''.join(re.findall(r'應執行[^。；]*', flat))

    def months(match):
        years, rest = (match[1] or ''), (match[2] or '')
        return (to_int(years) * 12 if years else 0) + (to_int(rest) if rest else 0)

    def prison(block):  # (months, days), e.g. 參月又拾伍日 -> (3, 15)
        pattern = rf'有期徒刑(?:({NUMBER})年)?(?:又)?(?:({NUMBER})(?:個)?月)?(?:又)?(?:({NUMBER})日)?'
        return [(months(m), to_int(m[3]) if m[3] else '') for m in re.finditer(pattern, block) if m[1] or m[2] or m[3]]

    def detention(block):
        return [to_int(v) for v in re.findall(rf'拘役({NUMBER})日', block)]

    def fine(block):
        return [to_int(v) for v in re.findall(rf'(?:併科|科|處|應執行)罰金(?:新臺幣|新台幣)?({NUMBER})元', block)]

    probation = [
        months(m) for m in re.finditer(rf'緩刑(?:({NUMBER})年)?(?:({NUMBER})(?:個)?月)?', flat) if m[1] or m[2]
    ]
    for key, find in (
        ('prison_months', prison),
        ('probation_months', None),
        ('detention_days', detention),
        ('fine_ntd', fine),
    ):
        final = find(executed) if find else []
        values = final[-1:] or (find(flat) if find else probation)
        if len(set(values)) > 1:
            result[key], result['needs_review'] = '', 'several sentences; see 主文'
        elif values and key == 'prison_months':
            result[key], result['prison_days'] = values[0]
        elif values:
            result[key] = values[0]
    read_conditions(flat, result)
    if re.search(r'(?:有期徒刑|拘役|罰金)[^，。；]{0,6}[\ue000-\uf8ff\ua000-\ua4ff\ufffd]', flat):
        result['needs_review'] = 'unreadable character in the sentence; see 主文'
    return result


STEMS = '甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥'


def resolve_aliases(main_text, names):
    """Replace 甲○○ etc. by names when the number of aliases equals the number of defendants not named."""
    flat = re.sub(r'\s', '', main_text)
    # in order of first appearance: courts list defendants in 主文 as in the party list, whatever letters mask them
    aliases = list(dict.fromkeys(re.findall(f'([{STEMS}])[○〇Ｏ]{{1,4}}', flat)))
    unnamed = [n for n in names if n.replace(' ', '') not in flat]
    if not aliases or len(aliases) != len(unnamed):
        return main_text
    for alias, name in zip(aliases, unnamed):
        flat = re.sub(alias + '[○〇Ｏ]{1,4}', lambda _: name, flat)
    return flat


def own_part(sentence, name, names):
    """「甲、乙共同犯…罪，甲處…；乙處…。」: keep the shared words and this defendant's own sentence."""
    plain = {n.replace(' ', ''): n for n in names}
    either = '|'.join(re.escape(n) for n in sorted(plain, key=len, reverse=True))
    marks = list(
        re.finditer(
            f'(?:^|[，；])((?:{either})(?:、(?:{either}))*)(?=(?:，?累犯)?，?(?:各)?(?:處|科|應執行))', sentence
        )
    )
    if len({m[1] for m in marks}) < 2:
        return sentence
    shared, own, common = sentence[: marks[0].start(1)], [], ''
    for i, mark in enumerate(marks):
        piece = sentence[mark.start(1) : marks[i + 1].start(1) if i + 1 < len(marks) else len(sentence)]
        cut = re.search('[；，。](?=均|扣案|未扣案)', piece)  # what follows applies to everyone
        if cut:
            piece, common = piece[: cut.end()], common + piece[cut.end() :]
        if name in [plain[n] for n in mark[1].split('、') if n in plain]:
            own.append(piece)
    return shared + ''.join(own) + common if own else sentence


def shared_forfeiture(main_text, names):
    """Forfeiture paragraphs after the last defendant's own paragraph, naming nobody: they apply to all."""
    lines = [re.sub(r'\s', '', line) for line in main_text.split('\n') if line.strip()]
    tail = []
    while len(lines) > 1:
        line = lines[-1]
        if (
            '沒收' not in line
            or not lines[-2].endswith('。')
            or any(n.replace(' ', '') in line for n in names)
            or re.search(f'[{STEMS}][○〇Ｏ]|處(?:有期徒刑|拘役|罰金)|犯.{{0,80}}罪|緩刑', line.replace('犯罪', ''))
        ):
            break
        tail.insert(0, lines.pop())
    return ''.join(tail)


def sentences_for(main_text, name, names):
    """The part of 主文 that concerns one defendant; '' when it cannot be told apart."""
    if len(names) == 1:
        return main_text
    flat = re.sub(r'\s', '', main_text)
    picked, current = [], []
    for sentence in filter(None, re.split(r'(?<=。)', flat)):
        named = [n for n in names if n.replace(' ', '') in sentence]
        current = named or current  # an unnamed sentence continues the previous subject
        if not current and re.match('本件|上訴駁回|原判決', sentence):
            picked.append(sentence)  # said of everyone
            continue
        if name in current:
            picked.append(own_part(sentence, name, names))
    return ''.join(picked)
