"""Conservative extraction of labelled financial figures; amounts are normalized to RUB."""
import csv
import re
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO

import pdfplumber

ALIASES = {
    'marketCap': ['marketcap', 'market capitalization', 'рыночная капитализация', 'капитализация'],
    'netIncome': ['netincome', 'net income', 'net profit', 'profit', 'чистая прибыль', 'чистая прибыль за год', 'чистая прибыль (убыток)', 'прибыль (убыток) за год', 'прибыль за год'],
    'revenue': ['revenue', 'выручка', 'выручка за год'],
    'equity': ['equity', 'total equity', 'капитал', 'капитал на конец периода', 'итого капитал', 'капитал и резервы'],
    'averageEquity': ['averageequity', 'average equity', 'средний капитал', 'средний капитал за год'],
    'debt': ['debt', 'total debt', 'процентный долг', 'долг'],
    'cash': ['cash', 'cash and cash equivalents', 'денежные средства', 'денежные средства и их эквиваленты'],
    'ebitda': ['ebitda', 'ebitda за год'],
}

def normalize(value):
    return re.sub(r'\s+', ' ', value.strip().lower().replace('ё', 'е'))

LOOKUP = {normalize(alias): key for key, aliases in ALIASES.items() for alias in aliases}
PDF_ALIASES = sorted(LOOKUP, key=len, reverse=True)
LINE_CODES = {'revenue': '2110', 'netIncome': '2400', 'equity': '1300', 'cash': '1250'}
FOREIGN_CURRENCY = r'(?:\b(?:usd|eur|cny|gbp|доллар\w*|евро|юан\w*|dollars?|euros?)\b|[$€¥£])'
RUBLES = r'(?:(?:российск\w*\s+)?руб(?:л\w*)?\.?|(?:russian\s+)?rou?bles?\b|rub\b|₽)'
SCALES = {
    r'(?:тыс\.?|тысяч\w*|thousands?)': Decimal(1000),
    r'(?:млн\.?|миллион\w*|millions?)': Decimal(1000000),
    r'(?:млрд\.?|миллиард\w*|billions?)': Decimal(1000000000),
}
SCALE_PATTERN = '|'.join(SCALES)
PDF_UNITS = re.compile(
    rf'^(?:отч[еe]т\s+)?\(?\s*(?:в\s+|in\s+)?(?:(?P<scale>{SCALE_PATTERN})\s*(?:of\s+)?)?'
    rf'(?:(?P<rub>{RUBLES})|(?P<foreign>{FOREIGN_CURRENCY}))(?=$|[\s.,;)])'
)
PDF_STATEMENT = re.compile(
    r'(?m)^(?:(?:раскрываемый|обобщенный|консолидированный) )*отч[еe]т о '
    r'(?:финансовом положении|прибыл(?:и и убытках|ях и убытках|и или убытке))'
    r'|^(?:consolidated )?(?:statement of financial position|statement of profit or loss|income statement)'
)
PDF_YEARS = r'(?<!\d)(?:(?:19|20)\d{2}|2 0\d{2})(?: года| г\.)?(?!\d)'
CURRENCY_ERROR = ('В отчёте указаны суммы в иностранной валюте. Для автозаполнения '
                  'выберите версию отчёта в рублях или введите показатели вручную.')


def reporting_scale(text):
    if re.search(FOREIGN_CURRENCY, text):
        raise ValueError(CURRENCY_ERROR)
    scales = {scale for pattern, scale in SCALES.items() if re.search(rf'\b{pattern}\s*(?:of\s+)?{RUBLES}', text)}
    if len(scales) > 1:
        raise ValueError('В файле несколько масштабов сумм. Подготовьте таблицу с единым масштабом в рублях.')
    return next(iter(scales), Decimal(1))


def statement_rows(page, unit_line, units):
    # Compare the positions of right-aligned year and amount columns. Space
    # alone cannot distinguish thousands, adjacent periods and note numbers.
    line = re.escape(unit_line.strip())
    prefix = re.escape(unit_line.strip()[:len(units[0])])
    header = next(iter(page.search(f'({prefix}){line[len(prefix):]}', main_group=1, x_tolerance=2)), None)
    if header is None:
        return None
    years = [hit for hit in page.search(PDF_YEARS, x_tolerance=2)
             if hit['x0'] > header['x1'] and abs(hit['top'] - header['top']) <= 2]
    if len(years) < 2:
        return None
    notes = next((hit for hit in page.search(r'\b(?:прим(?:ечани[ея])?|notes?)\b', case=False, x_tolerance=2)
                  if header['x1'] < hit['x0'] < years[0]['x0'] and abs(hit['top'] - header['top']) <= 2), None)
    rows = []
    for line in page.extract_text_lines(x_tolerance=2):
        if line['top'] <= header['top'] or re.search(FOREIGN_CURRENCY, normalize(line['text'])):
            continue
        for alias in PDF_ALIASES:
            if not re.match(re.escape(alias) + r'\s+[\s\d.,()−+–-]+$', normalize(line['text'])):
                continue
            # The label and amounts are on the same line; ignore any notes in between.
            chars = [char for char in line['chars'] if char['text'].strip()]
            left = max(chars[len(alias.replace(' ', '')) - 1]['x1'], notes['x1'] + 2 if notes else 0)
            values = []
            for year in years:
                right = year['x1'] + 3
                cell = [char for char in line['chars'] if left - 0.1 <= char['x0'] and char['x1'] <= right]
                value = ''.join(char['text'] for char in cell)
                values.append(value if cell and abs(cell[-1]['x1'] - year['x1']) <= 4 else '')
                left = right
            rows.append([alias, *values])
            break
    return rows


def pdf_rows(page, text):
    rows = [row for table in page.extract_tables() for row in table
            if row and normalize(str(row[0] or '')) in LOOKUP]
    rows = [[str(cell or '').replace('\n', ' ') for cell in row] for row in rows
            if not re.search(FOREIGN_CURRENCY, normalize(' '.join(str(cell or '') for cell in row)))]
    table_labels = {normalize(row[0]) for row in rows}
    for line in text.splitlines():
        line = normalize(line)
        for alias in PDF_ALIASES:
            if line.startswith(alias) and len(line) > len(alias) and line[len(alias)] in ' :;|':
                tail = line[len(alias):].strip(' :;|')
                if alias in table_labels or re.search(FOREIGN_CURRENCY, tail):
                    break
                code = LINE_CODES.get(LOOKUP[alias])
                if code:
                    tail = re.sub(r'^' + code + r'\s+(?=[(\-\d])', '', tail)
                values = re.findall(r'\(?[−\-+]?(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,]\d+)?\)?', tail)
                rows.append([alias, *values])
                break
    return rows


def read_pdf(content):
    try:
        with pdfplumber.open(BytesIO(content)) as document:
            if len(document.pages) > 150:
                raise ValueError('Для распознавания выберите PDF не длиннее 150 страниц')
            pages = []
            for page in document.pages:
                pages.append((page, page.extract_text(x_tolerance=2) or ''))
                page.close()
            if not any(text.strip() for _, text in pages):
                raise ValueError('В PDF нет текстового слоя. Загрузите текстовый PDF или CSV.')
            statements = [(page, text) for page, text in pages
                          if PDF_STATEMENT.search('\n'.join(normalize(line) for line in text.splitlines()[:8]))
                          and 'содержание' not in normalize(' '.join(text.splitlines()[:2]))
                          and '...' not in text[:700]]
            # Use declared units in the primary statements, where disclosures
            # in footnotes and tables in the appendix cannot change the scale.
            declared = [(page, text, line, match) for page, text in (statements or pages)
                        for line in text.splitlines() if (match := PDF_UNITS.match(line.strip().lower().replace('ё', 'е')))]
            if not declared:
                scale = reporting_scale(normalize(' '.join(text for _, text in pages)))
                return [row for page, text in pages for row in pdf_rows(page, text)], scale
            if any(re.search(FOREIGN_CURRENCY, normalize(line)) for _, _, line, _ in declared):
                raise ValueError(CURRENCY_ERROR)
            scale = reporting_scale(' '.join(match[0] for _, _, _, match in declared))
            if scale != 1 and any(not match['scale'] for _, _, _, match in declared):
                raise ValueError('В файле несколько масштабов сумм. Подготовьте таблицу с единым масштабом в рублях.')
            rows = []
            for page, text, line, units in declared:
                if statements:
                    positioned = statement_rows(page, line, units)
                    if positioned is not None:
                        rows.extend(positioned)
                        continue
                rows.extend(pdf_rows(page, text))
            return rows, scale
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Не удалось прочитать PDF. Проверьте, что он не повреждён и не защищён паролем.') from exc


def amount(raw):
    raw = raw.strip().replace('\u2212', '-').replace('\u00a0', '').replace(' ', '')
    raw = re.sub(r'(₽|руб\.?|rub)$', '', raw, flags=re.I)
    if raw.startswith('(') and raw.endswith(')'):
        raw = '-' + raw[1:-1]
    if ',' in raw and '.' in raw:
        raw = raw.replace(',', '') if raw.rfind('.') > raw.rfind(',') else raw.replace('.', '').replace(',', '.')
    else:
        raw = raw.replace(',', '.')
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def extract_figures(content: bytes, suffix: str, value_column: int = 0):
    warnings = []
    if suffix == '.csv':
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = content.decode('cp1251')
        if '\x00' in text:
            raise ValueError('Выберите текстовый CSV')
        try:
            sample = text[:8192]
            # A truncated last row can hide an otherwise consistent delimiter in large CSVs.
            if len(text) > len(sample) and '\n' in sample:
                sample = sample.rsplit('\n', 1)[0]
            dialect = csv.Sniffer().sniff(sample, delimiters=';,\t')
            rows = list(csv.reader(StringIO(text), dialect))
        except csv.Error:
            raise ValueError('Не удалось прочитать CSV. Используйте разделитель ; или запятую.')
        scale = reporting_scale(normalize(text))
    elif suffix == '.pdf':
        rows, scale = read_pdf(content)
    else:
        raise ValueError('Автозаполнение поддерживает PDF и CSV. Для XLSX введите показатели вручную.')

    candidates = {key: set() for key in ALIASES}
    def add(label, raw):
        key = LOOKUP.get(normalize(label))
        value = amount(raw)
        if key and value is not None:
            value *= scale
            if abs(value) <= 10**15 and (key not in {'marketCap', 'revenue', 'debt', 'cash'} or value >= 0):
                candidates[key].add(value)
    # Wide CSV: marketCap;netIncome;revenue / 1000;100;500.
    if suffix == '.csv' and rows and sum(normalize(cell) in LOOKUP for cell in rows[0]) >= 2:
        for row in rows[1:]:
            for label, raw in zip(rows[0], row):
                add(label, raw)
    else:
        for row in rows:
            if len(row) >= 2 and normalize(row[0]) in LOOKUP:
                numeric = row[1:]
                if suffix == '.pdf' and len(numeric) > 1 and numeric[0].strip() == LINE_CODES.get(LOOKUP[normalize(row[0])]):
                    numeric = numeric[1:]
                if len(numeric) > value_column and amount(numeric[value_column]) is not None:
                    add(row[0], numeric[value_column])
                    if len(numeric) > 1:
                        warnings.append(f'Несколько колонок сумм: использована колонка №{value_column + 1}. Проверьте, что она соответствует нужному периоду.')
                elif numeric:
                    warnings.append(f'«{row[0]}»: колонка №{value_column + 1} отсутствует — показатель не заполнен.')
    figures = {}
    for key, values in candidates.items():
        if len(values) == 1:
            figures[key] = str(next(iter(values)))
        elif len(values) > 1:
            warnings.append(f'«{ALIASES[key][0]}»: противоречивые значения — показатель не заполнен.')
    if not figures:
        raise ValueError('Не найдены однозначные показатели. Используйте CSV «Показатель;Значение» с одной колонкой сумм за нужный период.')
    warnings.append('Проверьте период и распознанные суммы перед сохранением. Ненайденные поля оставлены пустыми.')
    return {'metrics': figures, 'warnings': list(dict.fromkeys(warnings)), 'scale': str(scale)}
