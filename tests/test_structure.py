from judgment_scraper.tables import defendant_rows
from judgment_scraper.text import clean_text, split_sections

# invented judgment: the court, people and case do not exist
JUDGMENT = """臺灣虛構地方法院刑事判決
113年度訴字第1號
公　訴　人　臺灣虛構地方檢察署檢察官
被　　　告　王大明
選任辯護人　陳小華律師
上列被告因違反虛構保護法案件，經檢察官提起公訴，本院判決如下：
　　　　主　文
王大明犯非法獵捕野生動物罪，處有期徒刑參月，如易科罰金，以新臺幣壹仟元折算壹日。扣案獵具壹組沒收。
　　　　事實及理由
一、本件事實為測試用之虛構內容。
中　　華　　民　　國　　113　　年　　3　　月　　15　　日
刑事第一庭　法　官　李中立
"""


class Ids:
    def get(self, keys):
        return 'D000001', []


def test_cleaned_text_is_split_at_headings():
    sections = split_sections(clean_text(JUDGMENT))

    assert '王大明' in sections['preamble']
    assert sections['main_text'].startswith('王大明犯')
    assert '虛構內容' in sections['reasoning']
    assert '李中立' in sections['closing']


def test_one_row_per_defendant_with_the_sentence():
    record = {
        'txt_filename': '虛構.txt',
        'case_number': '113年度訴字第1號',
        'court': '臺灣虛構地方法院',
        'judgment_date': '2024-03-15',
        'case_type': '刑事',
        'document_kind': '判決',
        'cause': '違反虛構保護法',
        'source_url': '',
    }
    rows = defendant_rows(record, clean_text(JUDGMENT), Ids())

    assert len(rows) == 1
    row = rows[0]
    assert row['defendant_name'] == '王大明'
    assert row['counsel_count'] == 1
    assert row['verdict'].startswith('有罪')
    assert row['prison_months'] == 3
    assert row['commute_ntd_per_day'] == 1000
    assert '獵具' in row['forfeiture']
    print({k: v for k, v in row.items() if v != ''})
