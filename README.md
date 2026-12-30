# Taiwan Judgment Scraper

[![CI](https://github.com/royliang12/taiwan-judgment-scraper/actions/workflows/ci.yml/badge.svg)](https://github.com/royliang12/taiwan-judgment-scraper/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Batch retrieval of court decisions from the Judicial Yuan
[Judgment Search System](https://judgment.judicial.gov.tw/FJUD/Default_AD.aspx) (裁判書系統),
built for research datasets where completeness must be auditable.

## What it does

- Takes search criteria from a YAML file
- Checks the result count against a manual search before downloading
- Splits queries that exceed the site's 500-result limit
- Saves the full text (TXT) and official PDF of every decision
- Filters by document type and by words in the full text
- Resumes interrupted downloads and reconciles the counts at the end of each run
- Cleans the text, splits it into sections, and builds rule-based tables of defendants and judges

## Install and run

Python 3.10 or later is required.

1. Download the repository (Code → Download ZIP) and unzip it.
2. Run step 1, then step 2.

| Step | Windows (double-click) | macOS | Command line |
|---|---|---|---|
| 1. Download | `run_scraper.bat` | `run_scraper.command` | `python -m judgment_scraper download` |
| 2. Structure | `run_structure.bat` | `run_structure.command` | `python -m judgment_scraper structure` |

The first run of step 1 installs the dependencies into a separate environment
(`%LOCALAPPDATA%\judgment-scraper` on Windows, `~/.judgment-scraper` on macOS) and creates
`config.yaml` from `config.example.yaml`. Step 2 reads only files already on disk and can be repeated.

On macOS, a downloaded script is not opened by double-clicking the first time. In Terminal, go to the
folder and run `bash run_scraper.command`.

For the command line, install first:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
cp config.example.yaml config.yaml
```

To run your own search:

1. Perform it manually on the website and note the total number of results.
2. Enter the same criteria and that total (`expected_count`) in `config.yaml`.
3. The sample configuration downloads three cases (`trial_limit: 3`). Set it to `0` for a full run.

## Updating and removing

To update, download the new version into a new folder, move `config.yaml` and `output/` into it,
and run step 1 as usual. Packages are reused; new ones are installed when `requirements.txt` changes.
Setting `output_dir` to a folder outside the project means only `config.yaml` has to be moved.

To remove the tool, delete the project folder and the environment folder
(`%LOCALAPPDATA%\judgment-scraper` on Windows, `~/.judgment-scraper` on macOS).

## Example

The values below are invented.

```yaml
trial_limit: 0
output_dir: output
searches:
  - name: example
    expected_count: 1
    case_types: 刑事
    courts: 地方法院
    date_from: 2024/01/01
    date_to: 2024/12/31
    main_text: 虛構保護法
    include_types: 判決
```

For a decision whose 主文 reads 「王大明犯非法獵捕野生動物罪，處有期徒刑參月，如易科罰金，以新臺幣
壹仟元折算壹日。扣案獵具壹組沒收。」, `output/example/defendants.csv` contains (selected columns):

| defendant_id | defendant_name | counsel_count | verdict | prison_months | commute_ntd_per_day | forfeiture | judges |
|---|---|---|---|---|---|---|---|
| D000001 | 王大明 | 1 | 有罪 | 3 | 1000 | 扣案獵具壹組沒收。 | 李中立 |

## Configuration

| Key | Description |
|---|---|
| `trial_limit` | Maximum cases per search; `0` for no limit |
| `output_dir` | Where files are saved; default `output`. Keep it outside the repository or git-ignored |
| `name` | Required; output folder name |
| `expected_count` | Required; total from the manual search |
| `case_types` | 憲法, 民事, 家事, 刑事, 行政, 懲戒 |
| `courts` | Court names as shown on the website, or a preset: 最高法院, 高等法院, 地方法院, 最高行政法院, 高等行政法院, 行政訴訟地方庭, 懲戒法院 |
| `date_from`, `date_to` | Judgment date range, Gregorian or ROC |
| `case_year`, `case_code`, `number_from`, `number_to` | Case number fields |
| `cause`, `main_text`, `full_text` | Keyword fields of the search form |
| `include_types`, `exclude_types` | Document types to keep, or to drop, e.g. 判決, 裁定, 宣示筆錄 |
| `require_text`, `exclude_text` | Words that each decision's full text must, or must not, contain |
| `save_html` | Also keep the source HTML |

Empty values impose no restriction. List values may be separated by `、` or commas, or written as YAML lists.

## Output

```
output/
  1_原始檔/<name>/      one TXT and one PDF per decision, as downloaded
  2_整理全文/<name>/    cleaned copy of every TXT
  3_編碼/<name>/        defendants.csv, judges.csv, sections.csv
  紀錄/                 logs, summary.csv, defendant_ids.csv and the files used to resume
```

Files are named `court_casenumber_type_date`, so sorting by name groups them by court. A trailing
sequence number separates documents issued on the same day. Keep `紀錄/`: without it, a run starts
over and defendant IDs are assigned again.

## Text processing

The cleaned copy rejoins hard-wrapped lines, removes layout spacing and drops the site's line-number
column; wording is unchanged and the original files are not modified. `sections.csv` has one row per
case: `preamble` (parties), `main_text` (主文), `facts` (事實), `reasoning` (理由 or 事實及理由),
`closing` (date and signatures), `appendix` (附錄, 附件). Splitting relies on headings; review rows
with an empty `main_text`. Excel shows at most 32,767 characters per cell.

## Structured tables

| File | One row per |
|---|---|
| `defendants.csv` | defendant in a judgment |
| `judges.csv` | judge and defendant (`judge_id` is the judge's name) |

| Columns | Meaning |
|---|---|
| `judgment_id`, `defendant_id` | Identifiers |
| `court`, `docket`, `case_year`, `case_word`, `case_no` | 法院、字號與其年度、字別、號次 |
| `judgment_date`, `judgment_year`, `case_type`, `document_type`, `cause` | 裁判日期、裁判年、案件類別、文書類型、案由 |
| `defendant_name`, `person_type`, `org_type` | 被告；自然人／法人／非法人團體／政府機關；公司、社團法人、財團法人等（依名稱判斷） |
| `counsel_count`, `counsel_appointment`, `counsel_names` | 辯護人數、選任方式、姓名 |
| `verdict`, `prison_months`, `prison_days`, `detention_days`, `fine_ntd`, `probation_months` | 從主文判讀的結果與刑度 |
| `commutable`, `commute_ntd_per_day`, `labor_ntd_per_day` | 得否易科罰金、易科與易服勞役每日折算金額 |
| `service_hours`, `treasury_payment_ntd`, `protective_supervision`, `forfeiture` | 義務勞務時數、向公庫支付金額、保護管束、沒收 |
| `judges`, `prosecutor_indict`, `prosecutor_trial` | 法官、起訴及蒞庭檢察官（判決有寫才有） |
| `txt_filename`, `txt_link`, `source_url` | 原始 TXT 的相對路徑、在 Excel 點擊開啟的連結、司法院網址 |
| `needs_review` | 需要人工確認的原因 |

Blank means not stated or not recognised. Check a sample against the source before analysis.

- The rules were developed on criminal judgments under the Wildlife Conservation Act. Accuracy has not
  been measured, and civil and administrative decisions have had little testing.
- When 主文 masks names (甲○○) but the party list does not, rows are flagged in `needs_review`; where it
  cannot be told who is who, the columns that differ are left blank.
- `forfeiture` lists what 主文 orders forfeited in connection with a defendant. A shared paragraph appears
  on every convicted defendant; it does not establish ownership.
- A term such as 3 月又 15 日 is recorded as `prison_months` 3 and `prison_days` 15.
- `defendant_id` is a running number recorded in `defendant_ids.csv`; keep that file, or the numbers
  are assigned again. The same name gets the same ID when judgments share an investigation number
  (偵字, with its district) or a first-instance case. Masked names are not linked across judgments,
  and the same person in different cases gets different IDs. Judges who share a name are not distinguished.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

Tests run offline and use invented data.

## Data source and intended use

本工具僅為協助學術研究取得公開資料。所有裁判書均由[司法院裁判書系統](https://judgment.judicial.gov.tw/FJUD/Default_AD.aspx)公開提供，
內容以司法院公告為準；本專案不持有、不代管、也不散布任何裁判書。整理出的表格由程式自動判讀，可能有誤，
引用前請與原文核對，且不構成法律意見。

This tool is intended for academic research. All decisions are published by, and retrieved from, the
Judicial Yuan, whose version is authoritative. The project does not own, host or redistribute any
decision. The structured tables are produced automatically, may contain errors, and are not legal advice.

## Disclaimer

- This is an unofficial tool, not affiliated with or endorsed by the Judicial Yuan, written against the website's page structure at the time of development. Changes to the site may break it, and long-term maintenance is not guaranteed.
- 403/429 responses or a CAPTCHA and does not attempt to circumvent them. Do not lower the limit
  or run several instances in parallel.
- Decisions may contain personal data. Handle and share them in accordance with applicable
  law and research ethics, and do not commit downloaded files to a public repository.
