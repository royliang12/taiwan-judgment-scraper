"""Parties, counsel, judges and prosecutors."""

import re

PARTY_LABEL = re.compile(
    r'^(?P<label>(?:上訴人即|上訴人兼|即|兼上?[一二三]?人?)?被告|受刑人|(?:選任|指定|義務|公設|共同)?(?:之)?辯護人'
    r'|公訴人|上訴人|聲請人|原告|被上訴人|代表人|代理人|輔佐人|告訴人|參與人)'
)
# (pattern on the party's name, person_type, org_type); the first match wins, anything else is 自然人
PARTY_TYPES = [
    (re.compile(pattern), person, org)
    for pattern, person, org in [
        (r'財團法人|基金會$', '法人', '財團法人'),
        (r'社團法人', '法人', '社團法人'),
        (r'行政法人', '法人', '行政法人'),
        (r'公司', '法人', '公司'),
        (r'合作社$', '法人', '合作社'),
        (r'管理委員會$', '非法人團體', '管理委員會'),
        (r'祭祀公業|俱樂部$|自救會$|管理會$', '非法人團體', '其他團體'),
        (r'^.{2,}(?:政府|公所|委員會|法院|檢察署)$|^.{3,}(?:局|署|部|處)$', '政府機關', '政府機關'),
        (r'(?:農會|漁會|工會|公會|協會|學會|聯合會|促進會)$', '法人', '社團法人'),
        (
            r'^(?:臺|台|新|桃|高|基|嘉|彰|南|雲|屏|宜|花|苗|澎|金|連)[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f][市縣]$',  # noqa: E501
            '法人',
            '公法人',
        ),
        (r'(?:商行|企業社|企業行|商號|工廠|農場|牧場|事務所|工作室|行號)$', '非法人團體', '商號或事業'),
        (r'^.{3,}(?:宮|寺|廟)$', '非法人團體', '寺廟'),
    ]
]
# organisation names can be much longer than personal names
ORG_NAME = re.compile(
    r'^([\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f○〇Ｏ0-9]{1,40}?(?:公司|合作社|基金會|協會|公會|工會|農會|漁會|學會|聯合會|促進會'  # noqa: E501
    r'|委員會|管理會|自救會|俱樂部|政府|公所|法院|檢察署|局|署|部|處|商行|企業社|企業行|商號|工廠|農場|牧場'
    r'|事務所|工作室|宮|寺|廟))(?=$|[\s（(，,、]|兼)'
)


def party_type(name):
    return next(((person, org) for pattern, person, org in PARTY_TYPES if pattern.search(name)), ('自然人', ''))


NOT_A_NAME = re.compile(
    r'^(設|營業所|事務所|樓|之|兼|共同|前列|男|女|住|居|身分|國民|民國|出生|指定|選任|現|籍|上|右|律師|送達|年籍|護照|[0-9０-９（(])'
)
NAME = re.compile(
    r'^([A-Za-z][A-Za-z .\'’-]*[A-Za-z]|[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f○〇Ｏ．·‧]{2,12})(?=$|[\s（(，,、0-9.．]|男$|女$)'  # noqa: E501
)


# a company's representative who is also charged: 「兼代表人 王大明」, 「被告兼上一人代表人 王大明」
BOTH_ROLES = re.compile(
    r'^(?:被\s*告)?\s*兼\s*(?:上\s*列?\s*[一二三四]?\s*人)?\s*(?:之\s*)?(?:代\s*表\s*人|負\s*責\s*人)\s*(.+)$'
)


def read_parties(preamble):
    """Return [{name, counsel: {name: appointment}}] from the block before 「上列」."""
    people, block, shared, group_size, appellant, joint = [], '', [], 0, '', False
    for line in preamble.split('\n'):
        # join labels typed with spaces, e.g. 「即 被 告 王大明」
        line = re.sub(
            r'(?<!\S)([\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f])\s+(?=[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f○〇Ｏ](?:\s|即|$))',  # noqa: E501
            r'\1',
            line.strip(),
        )
        line = re.sub(r'^上\s*訴\s*人\s*(.+?)\s*即\s*被\s*告', r'上訴人即被告 \1', line)
        group = re.match(r'(?:上|前|右)列?\s*([二三四五六兩2-6])\s*人', line)
        if group:
            group_size = {'二': 2, '兩': 2, '三': 3, '四': 4, '五': 5, '六': 6}.get(group[1]) or int(group[1])
        lead = re.match(r'(?:(?:上|前|右)列?[^，。]{0,20}?)?(?:之\s*)?共\s*同(?:\s*之)?\s*', line)
        if lead:
            joint = True
            rest_of_line = line[lead.end() :]
            if not rest_of_line:
                continue
            if re.match(r'(?:選任|指定|義務|公設)?(?:之)?辯護人', rest_of_line):
                line = rest_of_line
        line = re.sub(r'^(?:上|前|右)列?[二三四五六兩]人(?:之)?(?:共同)?(?=(?:選任|指定|義務)?(?:之)?辯護人)', '', line)
        if line.startswith('上列') or re.match(r'(?:右|前)列(?:被告|上訴|當事|聲請)', line):
            break
        both = BOTH_ROLES.match(line)
        if both:
            block, line = 'defendant', both[1]
        label = PARTY_LABEL.match(line)
        if label:
            word = label['label']
            block = (
                'defendant'
                if ('被告' in word and '被上訴' not in word) or word == '受刑人'
                else 'counsel'
                if '辯護人' in word
                else 'other'
            )
            rest = line[label.end() :].strip()
            if word == '上訴人':
                appellant = rest
            elif word == '即被告' and not rest:  # the name stood on the 上訴人 line above
                rest = appellant
            if block == 'counsel':
                if joint and not group_size:
                    shared = [p for p in people if not p['counsel']] or people[-1:]
                else:
                    shared = people[-(group_size or 1) :]
                group_size, joint = 0, False
        else:
            rest = line
        if block == 'defendant':
            found = ORG_NAME.match(rest)
            if not found or party_type(found[1])[0] == '自然人':
                found = NAME.match(rest)
            if found and not NOT_A_NAME.match(found[1]) and not any(p['name'] == found[1] for p in people):
                people.append({'name': found[1], 'counsel': {}})
        elif block == 'counsel' and '解除' not in line and '終止' not in line:
            text = re.sub(
                r'法律扶助(?:基金會)?(?:指派)?(?:律師)?|本院|公設辯護人|義務辯護人?|上[二三四五兩]人|共同', '', rest
            )
            found = re.match(
                r'\s*([\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0003134f○]{2,4}?)\s*(?:律師|$|[（(])', text
            )
            if found:
                role = '指定' if re.search(r'指定|義務|公設', line) else '選任' if '選任' in line else ''
                for person in shared:
                    person['counsel'][found[1]] = role or person['counsel'].get(found[1], '不詳')
    return people


JUDGE = re.compile(
    r'(?:審判長法官|審判長|法官|評事)([\u4e00-\u9fff\u3400-\u4dbf\U00020000-\U0003134f○．·‧]{2,8}?)(?=審判長|受命|陪席|法官|評事|右|以上|本件|上正|\n|$)'  # noqa: E501
)

INDICT = re.compile(r'(?:經|由)檢察官([^，。、；：]{2,4}?)(?:向本院|偵查後)?(?:提起公訴|偵查起訴|追加起訴|聲請)')
TRIAL = re.compile(r'檢察官([^，。、；：]{2,4}?)(?:到庭|蒞庭)')
FALSE_NAME = re.compile(r'偵查|起訴|聲請|提起|追加|移送|^(?:依|於|之|後|到|等|認|以)|[後到]$')


def officials(text):
    lines = [re.sub(r'\s', '', line) for line in text.split('\n')]
    dated = r'^中華民國.{1,6}?年.{1,3}?月.{1,4}?日'
    judges = []
    for i, line in enumerate(lines):
        if not (re.match(dated, line) and re.search('法官|評事', ''.join(lines[i : i + 4]))):
            continue
        block = re.sub(dated, '', line)
        for following in lines[i + 1 :]:
            if (
                re.match(dated, following)
                or following.startswith(('附', '以上'))
                or ('書記官' in following and JUDGE.search(block))
            ):
                break
            if '書記官' in following:
                continue
            block += '\n' + following
        judges = JUDGE.findall(block)
        if judges:
            break
    if not judges:  # older rulings sign before the date
        judges = [
            m[1]
            for m in (
                re.fullmatch(r'(?:審判長)?(?:法官|評事)([\u4e00-\u9fff\u3400-\u4dbf○]{2,4})', line)
                for line in lines[-40:]
            )
            if m
        ]
    flat = ''.join(lines)

    def unique(names):
        return '；'.join(dict.fromkeys(n for n in names if not FALSE_NAME.search(n)))

    return {
        'judges': '；'.join(dict.fromkeys(judges)),
        'prosecutor_indict': unique(INDICT.findall(flat)),
        'prosecutor_trial': unique(TRIAL.findall(flat)),
    }
