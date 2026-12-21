"""Structural style metrics for authored prose of a thesis Markdown body."""

import re
import statistics
import sys
from collections import Counter
from functools import lru_cache
from importlib import metadata


FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$')
LIST_ITEM = re.compile(r'^\s*(?:[-*+\u2022]|\d{1,3}[.)])\s+')
CAPTION = re.compile(r'^\s*(?:Таблица|Рисунок|Рис\.|Листинг|Схема|Продолжение таблицы)\s+[\w.]+', re.IGNORECASE)
INLINE_CODE = re.compile(r'`+([^`\n]*)`+')
INTERNAL_MARKER = re.compile(r'\[[^\]\n]*\b[SR]\d{3,}\b[^\]\n]*\]|\[NEEDS_EVIDENCE:[^\]\n]*\]')
NUMERIC_REF = re.compile(r'\[\d+(?:\s*[,;\u2013-]\s*\d+)*(?:,\s*(?:с|c|p|pp|стр)\.\s*[\d\u2013-]+)?\]')
WORD = re.compile(r'[^\W_]+(?:[-\u2010\u2011][^\W_]+)*')
BOUNDARY = re.compile(r'[.!?\u2026]+[\u00bb"\')\]]*\s+')
ABBREVIATIONS = {
    'т', 'е', 'д', 'п', 'к', 'др', 'ст', 'гл', 'ч', 'пп', 'с', 'г', 'гг', 'рис', 'табл', 'см',
    'напр', 'им', 'руб', 'млн', 'млрд', 'тыс', 'ок', 'англ', 'стр', 'прим', 'ред', 'изд', 'вып',
    'eg', 'ie', 'etc', 'vs', 'al', 'no', 'p', 'pp', 'cf', 'fig',
}

CONNECTIVE_STARTS = (
    'это', 'эти', 'этот', 'эта', 'такой', 'такая', 'такое', 'такие', 'поэтому', 'при этом',
    'на практике', 'тем самым', 'таким образом', 'кроме того', 'однако', 'в результате',
    'следовательно', 'именно', 'в итоге', 'отсюда', 'благодаря этому', 'вместе с тем',
)
CONCLUSION_STARTS = ('поэтому', 'таким образом', 'следовательно', 'тем самым', 'в итоге', 'итак',
                     'значит', 'отсюда', 'в результате')
SCENARIO_STARTS = ('если', 'когда', 'при', 'представим', 'допустим', 'предположим', 'пусть')
PIVOT_STARTS = ('это', 'эта', 'этот', 'эти', 'такой', 'такая', 'такое', 'такие', 'подобн',
                'в таких', 'в этом', 'в такой', 'именно', 'выбор')
INTENSIFIERS = re.compile(
    r'(?<![\w-])(?:именно|прежде\s+всего|ч[её]тк\w*|принципиальн\w*|ж[её]стк\w*|ключев\w*|крайне|'
    r'по-настоящему|действительно)(?![\w-])', re.IGNORECASE)
CONTRAST_FRAMES = re.compile(
    r'(?:(?<![\w-])(?:не\s+[^.;:!?,]{1,80},\s+а\s+|тогда\s+как|напротив|в\s+отличие\s+от)|,\s*а\s+не\s+)',
    re.IGNORECASE)
META_ASSURANCE = re.compile(
    r'(?<![\w-])(?:(?:что|как)\s+мы\s+(?:проверили|убедились|установили|выяснили)|'
    r'мы\s+(?:проверили|сверили)\s+(?:по|с)\s+|'
    r'(?:проверен\w*|подтвержден\w*|подтвержда\w+|сверен\w*)\s+(?:по|с|в)\s+(?:исходному\s+|исходным\s+)?'
    r'(?:коду|кодом|коде|репозитори\w+)|'
    r'с\s+уверенностью|без\s+сомнени\w+|не\s+вызывает\s+сомнени\w+)', re.IGNORECASE)
INTERNAL_IDS = {
    's_markers': re.compile(r'\[[^\]\n]*\bS\d{3,}\b[^\]\n]*\]'),
    'r_markers': re.compile(r'\[[^\]\n]*\bR\d{3,}\b[^\]\n]*\]'),
    'needs_evidence': re.compile(r'NEEDS_EVIDENCE'),
    'rq_codes': re.compile(r'(?<![\w-])RQ\d{1,3}(?![\w-])'),
    'task_codes': re.compile(r'(?<![\w-])T\d{2,3}(?:[\u2013-]T\d{2,3})?(?![\w-])'),
    'claim_ids': re.compile(r'(?<![\w-])(?:C|E)-\d{2}_\d{2}-\d{3}(?![\w-])|(?<![\w-])TERM-\d{3,}(?![\w-])'),
}
# Requirement codes copied from project documentation; the thesis numbers requirements itself.
# Kept out of INTERNAL_IDS so that build_final.py does not refuse on them: they are review candidates.
REQUIREMENT_CODES = re.compile(r'(?<![\w-])(?:FR|NFR|UC|US|REQ)-\d{1,3}(?:\.\d{1,3})?(?![\w-])')
PROJECT_META = {
    'agent_instruction_files': re.compile(r'(?<![\w.-])(?:CLAUDE|AGENTS|GEMINI|SKILL)\.md(?![\w-])', re.IGNORECASE),
    'commit_refs': re.compile(r'(?<![\w-])(?:коммит\w*|commit\w*)[)\]»"]?\s*(?:№\s*)?[`"«(]?[0-9a-f]{7,40}(?![\w-])'
                              r'|(?<![\w-])[0-9a-f]{40}(?![\w-])', re.IGNORECASE),
    'local_paths': re.compile(r'(?<![\w/\\])[A-Za-z]:[\\/][^\s`)\]»"|]+|(?<![\w.:/])/(?:home|Users|mnt|c|d)/[^\s`)\]»"|]+'),
}
CITATION = re.compile(INTERNAL_MARKER.pattern + '|' + NUMERIC_REF.pattern)
SOURCE_COLUMN_HEADERS = {'источник', 'источники', 'основание', 'основания', 'ссылка', 'ссылки', 'литература',
                         'источник данных', 'источники данных', 'source', 'sources', 'reference', 'references'}
TABLE_SEPARATOR = re.compile(r'\s*:?-{3,}:?\s*')
WEAK_MODALS = re.compile(
    r'(?<![\w-])(?:можно\s+предположить|можно\s+(?:было\s+бы\s+)?(?:сказать|утверждать|говорить)|'
    r'(?:следует|стоит|необходимо|нужно)\s+(?:учитывать|принимать\s+во\s+внимание)\s+(?:возможность|то,?\s+что)|'
    r'не\s+исключено|представляется,?\s+что|по-видимому|в\s+(?:определ[её]нной|некоторой|известной)\s+(?:степени|мере)|'
    r'в\s+той\s+или\s+иной\s+(?:степени|мере)|в\s+целом\s+можно)(?![\w-])', re.IGNORECASE)
TEMPLATE_PHRASES = re.compile(
    r'(?<![\w-])(?:(?:важно|стоит|следует|необходимо|нужно)\s+(?:также\s+)?(?:отметить|подчеркнуть|сказать|упомянуть)|'
    r'нельзя\s+не\s+(?:отметить|сказать|упомянуть|подчеркнуть)|немаловажн\w*\s+(?:является|значение|роль)|'
    r'как\s+известно|в\s+современном\s+мире|на\s+сегодняшний\s+день|в\s+настоящее\s+время|'
    r'подводя\s+итоги?(?:\s+всему\s+вышесказанному)?|(?:в\s+заключение|в\s+завершение)\s+(?:стоит|следует|можно)\s+сказать|'
    r'игра\w*\s+(?:вс[её]\s+более\s+)?(?:ключев|важн|значительн|огромн|существенн)\w*\s+роль|'
    r'явля\w*\s+неотъемлемой\s+частью|име\w*\s+(?:большое|огромное|важное|немаловажное)\s+значение|'
    r'(?:данн|эт)\w*\s+тем\w*\s+явля\w*\s+актуальн\w*|актуальн\w*\s+и\s+значим\w*|'
    r'(?:данн|этот|эта|это)\w*\s+(?:метод|подход|решение)\s+позволяет)(?![\w-])',
    re.IGNORECASE)
PARENTHETICAL_MODALS = re.compile(r'(?<![\w-])(?:по\s+всей\s+видимости|вероятно|возможно|видимо|безусловно)(?=\s*[,)])',
                                  re.IGNORECASE)
FALSE_BALANCE = (re.compile(r'(?<![\w-])одни\s+(?:считают|полагают|утверждают|уверены)', re.IGNORECASE),
                 re.compile(r'(?<![\w-])другие\s+(?:считают|полагают|утверждают|уверены|же)', re.IGNORECASE))
MIDDLE_TRUTH = re.compile(r'истина\s+(?:\w+\s+){0,4}посередине|где-то\s+посередине', re.IGNORECASE)
ANNOUNCEMENT = re.compile(
    r'(?<![\w-])(?:в\s+(?:данн\w+|настоящ\w+|эт\w+)\s+(?:работе|главе|разделе|параграфе|подразделе|статье)\s+'
    r'(?:мы\s+)?(?:будут?\s+(?:рассмотрен\w*|проанализирован\w*|изучен\w*|описан\w*|представлен\w*)|рассмотрим|рассматрива\w+|'
    r'(?:будет\s+)?(?:предпринята|сделана)\s+попытка)|'
    r'в\s+работе\s+будут?\s+(?:рассмотрен\w*|проанализирован\w*|изучен\w*)|'
    r'ниже\s+(?:мы\s+)?(?:рассмотрим|представлен\w*|приведен\w*|рассмотрен\w*|описан\w*)|'
    r'(?:будет\s+)?предпринята\s+попытка|'
    r'(?:настоящая|данная)\s+(?:работа|глава|статья)\s+посвящена|'
    r'целью\s+(?:(?:данн|настоящ|эт)\w*\s+)?(?:работы|главы|раздела|статьи)\s+является\s+'
    r'(?:рассмотрение|изучение|освещение|описание|обзор))', re.IGNORECASE)
SPECIFICITY_CITATION = re.compile(r'\[[^\]\n]*\b[SR]\d{3,}\b[^\]\n]*\]|\[\d+(?:[^\]\n]{0,30})\]|'
                                  r'\([А-ЯЁA-Z][^()\n]{1,60},\s*(?:19|20)\d{2}[а-яa-z]?\)')
SPECIFICITY_LIMIT = 5
TEMPLATE_PHRASE_WINDOW = 500
BALANCE_PAIR = (re.compile(r'(?<![\w-])с\s+одной\s+стороны(?![\w-])', re.IGNORECASE),
                re.compile(r'(?<![\w-])с\s+другой\s+стороны(?![\w-])', re.IGNORECASE))
# Opening markers use the closed ``opening`` list of plan cards (docs/contracts.md, section B).
TABLE_OPENING = re.compile(r'^(?:\W*(?:в|на|из|по|согласно|как\s+видно\s+из)\s+)?(?:таблиц|рисун|схем|листинг|диаграмм)',
                           re.IGNORECASE)
NORMATIVE_STRONG = re.compile(r'\bфз\b|федеральн\w*\s+закон|\bст\.\s*\d|стать[яеи]\s+\d|\bгк\b|кодекс|постановлени|'
                              r'приказ\w*\s|\bгост\b|стандарт\w*\s|регламент|\bзакон\w*\b|\biso\b|\brfc\b', re.IGNORECASE)
YEAR = re.compile(r'\b(?:19|20)\d{2}\b')
DEFINITION_STRONG = re.compile(r'«[^»]{3,}»|\s[—–]\s|называ\w+|понима\w+\s+(?:как|под)|под\s+\S+(?:\s+\S+){0,3}\s+понима|'
                               r'определя\w+\s+как|определени\w+', re.IGNORECASE)
LIMITATION = re.compile(r'огранич|за\s+пределами|границ\w*\s+(?:исследован|работ|анализ)|рассматрива\w+\s+только|'
                        r'не\s+(?:рассматрива|включа|учитыва|охватыва)|выборк|доступн\w+\s+данн|данн\w+\s+(?:нет|отсутству)|'
                        r'не\s+удалось', re.IGNORECASE)
MEASUREMENT_UNIT = re.compile(r'\d+(?:[.,]\d+)?\s*(?:%|процент\w*|мс\b|ms\b|сек\w*|с\b|мин\w*|ч\b|час\w*|кб\b|мб\b|гб\b|'
                              r'kb\b|mb\b|gb\b|байт\w*|rps\b|запрос\w*|раз[а]?\b)', re.IGNORECASE)
MEASUREMENT_VERB = re.compile(r'измер|составил|составля|сократил|увеличил|снизил|выросл|достиг|занял|средн|медиан|'
                              r'задержк|врем\w+\s+(?:обработки|ответа|отклика)', re.IGNORECASE)
CLOSER_SHARE_LIMIT = .3
REPEAT_MIN_COUNT = 3
REFERENCE_SENTENCE = re.compile(r'таблиц|рисун|листинг|приложени|схем[аеуы]\s+\d', re.IGNORECASE)
PAREN_GROUP = re.compile(r'\([^()\n]{1,120}\)')
CODE_IDENTIFIER = re.compile(r'(?<![\w.])(?:[A-Z][a-z0-9]+){2,}(?![\w])|(?<![\w.])[a-z]+(?:_[a-z0-9]+)+(?![\w])')
BAND = (12, 30)
SHORT_SENTENCE = 8
MORPH_TAGS = ('NOUN', 'ADJF', 'ADJS', 'VERB', 'INFN', 'PRTF', 'PRTS', 'GRND', 'ADVB', 'NPRO', 'PREP',
              'CONJ', 'PRCL', 'NUMR', 'COMP', 'PRED', 'INTJ')
CONTENT_TAGS = {'NOUN', 'ADJF', 'ADJS', 'VERB', 'INFN', 'PRTF', 'PRTS', 'LATN', 'NUMB'}


@lru_cache(maxsize=1)
def load_morph():
    try:
        import pymorphy3
        return pymorphy3.MorphAnalyzer(lang='ru'), 'ok', None
    except ModuleNotFoundError as exc:
        return None, 'dependency_missing', str(exc)
    except Exception as exc:
        return None, 'initialization_error', str(exc)


class Morphology:
    """First-parse POS tags with a per-text cache; degrades to None without pymorphy3."""

    def __init__(self, analyzer):
        self.analyzer = analyzer
        self.cache = {}

    def pos(self, word):
        word = word.lower()
        if not re.fullmatch(r'[а-яё-]+', word):
            return 'NUMB' if word[:1].isdigit() else 'LATN'
        if self.analyzer is None:
            return None
        if word not in self.cache:
            parse = self.analyzer.parse(word)[0]
            self.cache[word] = (str(parse.tag.POS or 'UNKN'), parse.normal_form)
        return self.cache[word][0]

    def lemma(self, word):
        word = word.lower()
        if self.analyzer is None or not re.fullmatch(r'[а-яё-]+', word):
            return word[:6] if self.analyzer is None else word
        self.pos(word)
        return self.cache[word][1]


def markdown_blocks(text):
    """Split Markdown into typed blocks with code point offsets in ``text``."""
    blocks, current, fence = [], None, None
    chapter = section = None
    cursor = 0

    def flush():
        nonlocal current
        if current is not None:
            current['text'] = text[current['start']:current['end']]
            current['index'] = len(blocks)
            blocks.append(current)
        current = None

    def start(kind, position, end):
        nonlocal current
        flush()
        current = {'kind': kind, 'start': position, 'end': end, 'chapter': chapter, 'section': section}

    for line in text.splitlines(keepends=True):
        content = line.rstrip('\r\n')
        line_start, line_end = cursor, cursor + len(content)
        cursor += len(line)
        marker = FENCE.match(content)
        if fence:
            current['end'] = line_end
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not content[marker.end():].strip():
                fence = None
                flush()
            continue
        if marker:
            fence = marker[1]
            start('code', line_start, line_end)
            continue
        if not content.strip():
            flush()
            continue
        heading = HEADING.match(content)
        if heading:
            title = heading[2].strip()
            if len(heading[1]) == 1:
                chapter = section = title
            else:
                section = title
            start('heading', line_start, line_end)
            current['level'] = len(heading[1])
            flush()
            continue
        stripped = content.lstrip()
        if stripped.startswith('|'):
            kind = 'table'
        elif stripped.startswith('>'):
            kind = 'quote'
        elif LIST_ITEM.match(content):
            kind = 'list'
        elif current is not None and current['kind'] in ('list', 'quote', 'table'):
            kind = current['kind']
        elif stripped.startswith('!['):
            kind = 'figure'
        elif CAPTION.match(content) and (current is None or current['kind'] != 'prose'):
            kind = 'caption'
        elif stripped.startswith('<') or stripped.startswith('$$'):
            kind = 'markup'
        else:
            kind = 'prose'
        if current is not None and current['kind'] == kind and kind != 'caption':
            current['end'] = line_end
        else:
            start(kind, line_start, line_end)
    flush()
    return blocks


def clean_prose(text):
    text = INLINE_CODE.sub(r'\1', text)
    text = re.sub(r'!\[([^\]\n]*)\]\([^)\n]*\)', r'\1', text)
    text = re.sub(r'\[([^\]\n]+)\]\([^)\n]*\)', r'\1', text)
    text = re.sub(r'\s*\[(?:[^\]\n]*\b[SR]\d{3,}\b[^\]\n]*|NEEDS_EVIDENCE:[^\]\n]*)\]\s*;?', ' ', text)
    text = NUMERIC_REF.sub(' ', text)
    text = re.sub(r'\*\*|__|(?<!\w)[*_]|[*_](?!\w)', '', text)
    text = re.sub(r'\(\s*[,;]?\s*\)', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return re.sub(r'\s+([.,;:!?])', r'\1', text).strip()


def split_sentences(text):
    sentences, begin = [], 0
    for match in BOUNDARY.finditer(text):
        following = text[match.end():match.end() + 1]
        if following and following.islower():
            continue
        if text[match.start()] == '.':
            previous = re.search(r'(\w+)$', text[:match.start()])
            if previous:
                word = previous[1]
                if word.lower() in ABBREVIATIONS or (len(word) == 1 and word.isupper()):
                    continue
        sentence = text[begin:match.end()].strip()
        if WORD.search(sentence):
            sentences.append(sentence)
        begin = match.end()
    tail = text[begin:].strip()
    if WORD.search(tail):
        sentences.append(tail)
    return sentences


def words(text):
    return WORD.findall(text)


def variation(lengths):
    if not lengths:
        return None
    mean = statistics.mean(lengths)
    return statistics.pstdev(lengths) / mean if mean else None


def starts_with(sentence, phrases):
    lowered = sentence.lower().lstrip('«"(\u2014- ')
    return next((phrase for phrase in phrases
                 if lowered.startswith(phrase) and not lowered[len(phrase):len(phrase) + 1].isalnum()), None)


def gerund_tail(sentence, morph):
    tokens = words(sentence)
    if len(tokens) < 6:
        return None
    candidate = None
    for match in re.finditer(r',\s+(?:(?:не|лишь|тем\s+самым|тем\s+не\s+менее|при\s+этом)\s+)?([а-яёА-ЯЁ]+)', sentence):
        if morph.pos(match[1]) == 'GRND':
            position = len(words(sentence[:match.start()]))
            if position >= 0.4 * len(tokens):
                candidate = sentence[match.start() + 1:].strip()
    return candidate


def opening_type(first, second, raw=None):
    """Classify a section opening in the plan vocabulary.

    Returns ``(type, confidence, form, pivot, candidates)``. ``type`` is the first matching
    type by priority; ``candidates`` lists every type whose markers fire, so a planned type
    among them counts as a match. ``confidence`` is ``high`` for explicit markers and
    ``low`` for weak ones; ``unclassified`` has ``None``.
    """
    pivot = bool(second and starts_with(second, PIVOT_STARTS))
    raw_sentences = split_sentences(raw) if raw else []
    raw_first = raw_sentences[0] if raw_sentences else first
    found = []
    if '?' in first:
        found.append(('scenario', 'high', 'question'))
    elif starts_with(first, SCENARIO_STARTS):
        found.append(('scenario', 'high', 'condition'))
    if TABLE_OPENING.search(first[:80]):
        found.append(('table_or_figure', 'high', None))
    identifiers = CODE_IDENTIFIER.findall(first)
    if '`' in raw_first:
        found.append(('code_or_config', 'high', None))
    elif len(identifiers) >= 2 or any('_' in name for name in identifiers):
        found.append(('code_or_config', 'low', None))
    if NORMATIVE_STRONG.search(first):
        found.append(('normative_fact', 'high', None))
    if DEFINITION_STRONG.search(first):
        found.append(('definition_or_quote', 'high', None))
    if LIMITATION.search(first):
        found.append(('data_limitation', 'high', None))
    if MEASUREMENT_UNIT.search(first):
        found.append(('measured_result', 'high' if MEASUREMENT_VERB.search(first) else 'low', None))
    if YEAR.search(first) and not any(kind == 'normative_fact' for kind, _, _ in found):
        found.append(('normative_fact', 'low', None))
    if not found:
        return 'unclassified', None, None, pivot, []
    best = next((item for item in found if item[1] == 'high'), found[0])
    return best[0], best[1], best[2], pivot, sorted({kind for kind, _, _ in found})


def ngram_counts(token_lists, sizes=range(3, 7)):
    """Count n-grams per size without crossing the boundaries of ``token_lists`` (paragraphs)."""
    return {size: Counter(tuple(tokens[i:i + size]) for tokens in token_lists
                          for i in range(len(tokens) - size + 1)) for size in sizes}


def budget_hits(positions, window):
    """Occurrences that make some window of ``window`` words hold more than one hit."""
    return [i for i in range(1, len(positions)) if positions[i] - positions[i - 1] < window]


ORIGINAL_LEAK_KINDS = ('rq_codes', 'task_codes', 'requirement_codes')


def table_cells(line):
    cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip())]
    if cells and not cells[0]:
        cells = cells[1:]
    if cells and not cells[-1]:
        cells = cells[:-1]
    return cells


def misplaced_citations(block):
    """Citations in captions or table headers, and columns that hold nothing but citations."""
    if block['kind'] == 'caption':
        return [('caption', block['text'].strip())] if CITATION.search(INLINE_CODE.sub(' ', block['text'])) else []
    if block['kind'] != 'table':
        return []
    rows = [table_cells(line) for line in block['text'].splitlines() if line.strip().startswith('|')]
    rows = [row for row in rows if row]
    if not rows:
        return []
    header = rows[0]
    body = [row for row in rows[1:] if not all(TABLE_SEPARATOR.fullmatch(cell) for cell in row)]
    issues = []
    if any(CITATION.search(INLINE_CODE.sub(' ', cell)) for cell in header):
        issues.append(('header', ' | '.join(header)))
    for column, name in enumerate(header):
        values = [row[column] for row in body if column < len(row) and row[column]]
        only_citations = bool(values) and all(not re.sub(r'[\s,;.]+', '', CITATION.sub('', value)) for value in values)
        title = re.sub(r'\s+', ' ', CITATION.sub('', name).replace('*', '')).strip().lower()
        if title in SOURCE_COLUMN_HEADERS or only_citations:
            issues.append(('source_column', name))
    return issues


def structural_report(body, analyzer=None, use_default_analyzer=True, planned_openings=None, id_policy='export'):
    """Measure authored prose only: tables, lists, headings, code, quotes and captions are excluded.

    ``planned_openings`` is an optional list of ``{'section_id', 'opening', 'markdown_start',
    'markdown_end'}`` ranges (one per section file) to compare with the detected opening.
    ``id_policy='originals'`` reports only task, question and project requirement codes as leaks: section originals
    must keep ``[S…]``, ``[R…]`` and ``NEEDS_EVIDENCE`` markers until the export.
    """
    if analyzer is None and use_default_analyzer:
        analyzer, status, reason = load_morph()
    else:
        status, reason = ('ok', None) if analyzer is not None else ('disabled', None)
    morph = Morphology(analyzer)
    blocks = markdown_blocks(body)
    paragraphs, findings = [], []
    global_words = 0
    sequence = []

    def add(code, paragraph, detail, excerpt=None, ranking=True, **extra):
        findings.append({'code': code, 'scope': 'paragraph' if paragraph else 'document',
                         'paragraph_index': paragraph['index'] if paragraph else None,
                         'section': paragraph['section'] if paragraph else None,
                         'markdown_start': paragraph['markdown_start'] if paragraph else None,
                         'markdown_end': paragraph['markdown_end'] if paragraph else None,
                         'excerpt': excerpt, 'detail': detail, 'ranking': ranking, **extra})

    for block in blocks:
        if block['kind'] != 'prose':
            continue
        sentences = split_sentences(clean_prose(block['text']))
        if not sentences:
            continue
        paragraph = {'index': len(paragraphs), 'block_index': block['index'], 'chapter': block['chapter'],
                     'section': block['section'], 'markdown_start': block['start'],
                     'markdown_end': block['end'], 'sentences': [], 'codes': [], 'advisory_codes': []}
        for sentence in sentences:
            tokens = words(sentence)
            record = {'text': sentence, 'words': len(tokens), 'position': global_words,
                      'paragraph': paragraph['index']}
            global_words += len(tokens)
            paragraph['sentences'].append(record)
            sequence.append(record)
        paragraph['words'] = sum(s['words'] for s in paragraph['sentences'])
        paragraphs.append(paragraph)

    lengths = [s['words'] for s in sequence]
    morphology_ok = analyzer is not None

    # Rhythm.
    for paragraph in paragraphs:
        counts = [s['words'] for s in paragraph['sentences']]
        paragraph['sentence_cv'] = variation(counts) if len(counts) >= 3 else None
        if len(counts) >= 4 and paragraph['sentence_cv'] is not None and paragraph['sentence_cv'] < .25:
            add('LOW_VARIATION', paragraph, f'Коэффициент вариации длины предложений в абзаце {paragraph["sentence_cv"]:.2f}.',
                paragraph['sentences'][0]['text'])
        sentences = paragraph['sentences']
        for number, record in enumerate(sentences):
            if record['words'] > SHORT_SENTENCE or REFERENCE_SENTENCE.search(record['text']):
                continue
            if number == len(sentences) - 1 and len(sentences) >= 3:
                add('PUNCHLINE_CLOSER', paragraph, 'Абзац закрывается короткой ударной фразой.', record['text'],
                    position='closer')
            elif number and sentences[number - 1]['words'] >= 20:
                add('PUNCHLINE_CLOSER', paragraph, 'Короткая ударная фраза сразу после длинной.', record['text'],
                    position='after_long')

    in_band = sum(BAND[0] <= n <= BAND[1] for n in lengths)
    cv = variation(lengths)
    paragraph_cvs = [p['sentence_cv'] for p in paragraphs if p['sentence_cv'] is not None]
    if lengths and (cv < .5 or in_band / len(lengths) > .6):
        add('LOW_VARIATION', None,
            f'По авторской прозе CV длины предложений {cv:.2f}, доля предложений в коридоре 12–30 слов '
            f'{in_band / len(lengths):.0%}. Цель: CV не ниже 0.5 и не меньше 40% предложений вне коридора.')

    # Sentence-level syntax.
    tails, gerunds, participles = [], 0, 0
    schemes = []
    for record in sequence:
        tokens = words(record['text'])
        if morphology_ok:
            tags = [morph.pos(token) for token in tokens]
            gerunds += tags.count('GRND')
            participles += tags.count('PRTF') + tags.count('PRTS')
            schemes.append(' '.join(tag or 'UNKN' for tag in tags[:2]))
            tail = gerund_tail(record['text'], morph)
            if tail:
                tails.append((record, tail))
    tail_violations = set(budget_hits([record['position'] for record, _ in tails], 300))
    for number, (record, tail) in enumerate(tails):
        paragraph = paragraphs[record['paragraph']]
        add('GERUND_TAIL', paragraph, 'Деепричастный оборот в конце фразы' +
            (' сверх бюджета 1 на 300 слов.' if number in tail_violations else '.'),
            tail, over_budget=number in tail_violations)

    same_scheme = sum(1 for a, b, x, y in zip(sequence, sequence[1:], schemes, schemes[1:])
                      if a['paragraph'] == b['paragraph'] and x == y)
    within_pairs = sum(1 for a, b in zip(sequence, sequence[1:]) if a['paragraph'] == b['paragraph'])

    # Adjacent connective starts and parallel series.
    connective_pairs = 0
    for previous, current in zip(sequence, sequence[1:]):
        same_section = paragraphs[previous['paragraph']]['section'] == paragraphs[current['paragraph']]['section']
        if same_section and starts_with(previous['text'], CONNECTIVE_STARTS) and starts_with(current['text'], CONNECTIVE_STARTS):
            connective_pairs += 1
            add('REPEATED_STRUCTURE', paragraphs[current['paragraph']],
                'Два предложения подряд начинаются со связки или анафоры.',
                f'{previous["text"]} {current["text"]}')
    run = []
    for record in sequence + [None]:
        first = words(record['text'])[0].lower() if record else None
        if run and record and first == words(run[-1]['text'])[0].lower() \
                and paragraphs[record['paragraph']]['section'] == paragraphs[run[-1]['paragraph']]['section']:
            run.append(record)
            continue
        if len(run) >= 3:
            code = 'EXCESSIVE_WE' if words(run[0]['text'])[0].lower() == 'мы' else 'PARALLEL_SERIES'
            add(code, paragraphs[run[0]['paragraph']],
                f'{len(run)} предложения подряд начинаются со слова «{words(run[0]["text"])[0]}».',
                ' '.join(item['text'] for item in run)[:400], series_length=len(run))
        run = [record] if record else []

    # Enumerations, contrast frames, intensifiers, meta assurances.
    enumerations = contrasts = intensifier_hits = 0
    contrast_positions, intensifier_positions, modal_positions, template_positions = [], [], [], []
    for paragraph in paragraphs:
        per_paragraph = 0
        for record in paragraph['sentences']:
            text = record['text']
            groups = PAREN_GROUP.findall(text)
            identifiers = CODE_IDENTIFIER.findall(text)
            coded_groups = sum(bool(CODE_IDENTIFIER.search(group)) for group in groups)
            if len(groups) >= 3 or len(identifiers) >= 4:
                per_paragraph += 1
                enumerations += 1
                over = per_paragraph > 1
                if over or coded_groups >= 2 or len(identifiers) >= 4:
                    add('EXHAUSTIVE_ENUMERATION', paragraph,
                        'Внутристрочное перечисление со скобками или идентификаторами кода; перенести в таблицу или листинг.'
                        if not over else 'Второе перечисление с пояснениями в скобках в одном абзаце.',
                        text, over_budget=over)
            for match in CONTRAST_FRAMES.finditer(text):
                contrasts += 1
                contrast_positions.append((record['position'] + len(words(text[:match.start()])), paragraph, text))
            for match in INTENSIFIERS.finditer(text):
                intensifier_hits += 1
                intensifier_positions.append((record['position'] + len(words(text[:match.start()])), paragraph,
                                              match.group(0)))
            for match in META_ASSURANCE.finditer(text):
                add('META_ASSURANCE', paragraph, 'Мета-уверение о проверке вместо самого факта.', text,
                    phrase=match.group(0))
            for match in WEAK_MODALS.finditer(text):
                modal_positions.append((record['position'] + len(words(text[:match.start()])), paragraph,
                                        match.group(0)))
            for match in PARENTHETICAL_MODALS.finditer(text):
                before = text[:match.start()].rstrip()
                if not before or before[-1] in ',(':
                    modal_positions.append((record['position'] + len(words(text[:match.start()])), paragraph,
                                            match.group(0)))
            for match in TEMPLATE_PHRASES.finditer(text):
                template_positions.append((record['position'] + len(words(text[:match.start()])), paragraph,
                                           re.sub(r'\s+', ' ', match.group(0))))
            announcement = ANNOUNCEMENT.search(text)
            if announcement:
                add('TEMPLATE_INTRO', paragraph,
                    'Объявление намерений или цель-«рассмотрение» вместо содержательного начала или результата.',
                    text, phrase=announcement.group(0))
        joined = ' '.join(record['text'] for record in paragraph['sentences'])
        if FALSE_BALANCE[0].search(joined) and FALSE_BALANCE[1].search(joined) or MIDDLE_TRUTH.search(joined):
            add('EXCESSIVE_NEUTRALITY', paragraph,
                'Искусственный баланс позиций («одни считают… другие…», «истина посередине») без источников и оценки.',
                joined[:300], pattern='false_balance')
        if BALANCE_PAIR[0].search(joined) and BALANCE_PAIR[1].search(joined):
            add('REPEATED_PHRASE', paragraph, 'Разнесённая пара «с одной стороны … с другой стороны».',
                joined[:300], pattern='balance_pair')
    for index in budget_hits([p for p, _, _ in contrast_positions], 300):
        _, paragraph, text = contrast_positions[index]
        add('CONTRAST_FRAME', paragraph, 'Больше одной антитезы на 300 слов.', text, over_budget=True)
    for index in budget_hits([p for p, _, _ in intensifier_positions], 500):
        _, paragraph, phrase = intensifier_positions[index]
        add('INTENSIFIER', paragraph, 'Больше одного усилителя на 500 слов.', phrase, over_budget=True)
    modal_positions.sort(key=lambda item: item[0])
    for index in budget_hits([p for p, _, _ in template_positions], TEMPLATE_PHRASE_WINDOW):
        _, paragraph, phrase = template_positions[index]
        add('TEMPLATE_PHRASE', paragraph, 'Пустой вводный оборот или клише сверх бюджета 1 на 500 слов.', phrase,
            over_budget=True)
    for index in budget_hits([p for p, _, _ in modal_positions], 300):
        _, paragraph, phrase = modal_positions[index]
        add('EXCESSIVE_NEUTRALITY', paragraph,
            'Больше одного слабого модального оборота в окне 300 слов; оставить, если оборот называет реальную '
            'неопределённость, условие применимости или оговорку источника.', phrase, over_budget=True)

    # Paragraph closers.
    closer_paragraphs = [p['index'] for p in paragraphs
                         if len(p['sentences']) >= 2 and starts_with(p['sentences'][-1]['text'], CONCLUSION_STARTS)]
    closers = len(closer_paragraphs)
    closer_share = closers / len(paragraphs) if paragraphs else None
    if len(paragraphs) >= 4 and closer_share > CLOSER_SHARE_LIMIT:
        add('TEMPLATE_CONCLUSION', None,
            f'{closers} из {len(paragraphs)} абзацев ({closer_share:.0%}) заканчиваются выводом-следствием '
            f'(«Таким образом…», «Поэтому…»); бюджет {CLOSER_SHARE_LIMIT:.0%}. Кандидат не блокирует готовность, '
            'пока ревьюер не сопоставит итоги с зачинами и не подтвердит пересказ.',
            None, ranking=False, over_budget=True, requires_confirmation=True, paragraph_indices=closer_paragraphs)

    # Section openings.
    def classify(paragraph):
        sentences = paragraph['sentences']
        return opening_type(sentences[0]['text'], sentences[1]['text'] if len(sentences) > 1 else None,
                            body[paragraph['markdown_start']:paragraph['markdown_end']])

    openings, seen_sections, hooks = [], set(), 0
    for paragraph in paragraphs:
        key = (paragraph['chapter'], paragraph['section'])
        if key in seen_sections or paragraph['section'] is None:
            continue
        seen_sections.add(key)
        kind, confidence, form, pivot, kinds = classify(paragraph)
        openings.append({'section': paragraph['section'], 'paragraph_index': paragraph['index'],
                         'type': kind, 'confidence': confidence, 'form': form, 'candidates': kinds,
                         'pivot_to_generalization': pivot})
        if kind != 'scenario':
            continue
        hooks += 1
        reasons = []
        if hooks > 2:
            reasons.append('Больше двух разделов работы открываются сценарием или вопросом.')
        if pivot:
            reasons.append('Второе предложение сразу обобщает сценарий; следующим шагом должен быть факт, источник или данные.')
        if reasons:
            add('HOOK_PIVOT', paragraph, ' '.join(reasons), paragraph['sentences'][0]['text'],
                over_budget=hooks > 2, pivot_to_generalization=pivot)
    opening_types = Counter(o['type'] for o in openings)

    opening_check = []
    for planned in planned_openings or []:
        first = next((p for p in paragraphs
                      if planned['markdown_start'] <= p['markdown_start'] < planned['markdown_end']), None)
        entry = {'section_id': planned['section_id'], 'planned': planned.get('opening'),
                 'detected': None, 'confidence': None}
        if first is None:
            entry['status'] = 'no_prose'
        else:
            kind, confidence, _, _, kinds = classify(first)
            entry.update(detected=kind, confidence=confidence, candidates=kinds, paragraph_index=first['index'])
            if not entry['planned']:
                entry['status'] = 'not_planned'
            elif entry['planned'] in kinds:
                entry['status'] = 'match'
            elif confidence != 'high':
                entry['status'] = 'not_verified'
            else:
                entry['status'] = 'mismatch'
                add('OPENING_MISMATCH', first,
                    f'По карточке {planned["section_id"]} раздел открывается типом «{entry["planned"]}», '
                    f'по тексту — «{kind}».', first['sentences'][0]['text'], ranking=False,
                    section_id=planned['section_id'], planned=entry['planned'], detected=kind)
        opening_check.append(entry)

    # Repeated phrases: n-grams of 3–6 words within sentences, plus known template phrases.
    sentence_tokens = [(record['paragraph'], [token.lower() for token in words(record['text'])]) for record in sequence]
    counts = ngram_counts([tokens for _, tokens in sentence_tokens])
    occurrences = {}
    for index, tokens in sentence_tokens:
        for size in counts:
            for i in range(len(tokens) - size + 1):
                occurrences.setdefault(tuple(tokens[i:i + size]), []).append(index)
    token_lists = [[token.lower() for record in p['sentences'] for token in words(record['text'])] for p in paragraphs]
    candidates = []
    for size in sorted(counts, reverse=True):
        for gram, count in counts[size].most_common():
            if count < REPEAT_MIN_COUNT:
                break
            if sum(len(t) >= 4 for t in gram) < 2:
                continue
            text = ' '.join(gram)
            if any(f' {text} ' in f' {c["text"]} ' and count <= c['count'] for c in candidates):
                continue
            candidates.append({'text': text, 'count': count, 'size': size,
                               'paragraph_indices': sorted(set(occurrences[gram]))})
    candidates.sort(key=lambda c: (-c['count'], -c['size']))
    candidates = candidates[:15]
    for candidate in candidates:
        add('REPEATED_PHRASE', None,
            f'Оборот «{candidate["text"]}» повторяется {candidate["count"]} раз(а); проверить по контексту, '
            'необходимые термины и имена исключить.', candidate['text'], ranking=False,
            count=candidate['count'], paragraph_indices=candidate['paragraph_indices'])
    sizes = {c['size'] for c in candidates}
    total_occurrences = sum(sum(counts[s].values()) for s in sizes)
    repeated_share = sum(c['count'] for c in candidates) / total_occurrences if total_occurrences else 0.0

    # Context specificity: numbers, citations, proper names, Latin terms and quotations in prose.
    specificity_totals = Counter()
    for paragraph in paragraphs:
        raw = body[paragraph['markdown_start']:paragraph['markdown_end']]
        here = Counter(citations=len(SPECIFICITY_CITATION.findall(raw)), quotes=len(re.findall(r'«[^»]{2,}»', raw)))
        for record in paragraph['sentences']:
            tokens = words(record['text'])
            here['numbers'] += sum(any(ch.isdigit() for ch in token) for token in tokens)
            here['latin_terms'] += sum(bool(re.fullmatch(r'[A-Za-z][\w-]*', token)) for token in tokens)
            here['proper_names'] += sum(1 for token in tokens[1:] if re.fullmatch(r'[А-ЯЁ][\w-]*', token))
        paragraph['specificity_anchors'] = sum(here.values())
        specificity_totals.update(here)
    anchors = sum(specificity_totals.values())
    anchors_per_1000 = anchors * 1000 / global_words if global_words else None
    bare = [p['index'] for p in paragraphs if p['words'] >= 60 and not p['specificity_anchors']]
    if global_words >= 300 and anchors_per_1000 < SPECIFICITY_LIMIT:
        add('LOW_CONTEXT_SPECIFICITY', None,
            f'{anchors} опор конкретики на {global_words} слов ({anchors_per_1000:.1f} на 1000, ориентир '
            f'не ниже {SPECIFICITY_LIMIT}): почти нет чисел, отсылок, имён, терминов на латинице и цитат. '
            'Кандидат подтверждает ревьюер по материалам проекта.',
            None, ranking=False, over_budget=True, requires_confirmation=True, paragraph_indices=bare)

    # Internal identifiers anywhere outside code.
    leaks = Counter()
    for block in blocks:
        if block['kind'] in ('code', 'heading'):
            continue
        plain = INLINE_CODE.sub(' ', block['text'])
        found = {name: len(pattern.findall(plain)) for name, pattern in INTERNAL_IDS.items()}
        found['requirement_codes'] = len(REQUIREMENT_CODES.findall(plain))
        found = {name: count for name, count in found.items() if count}
        leaks.update(found)
        if id_policy == 'originals':
            found = {name: count for name, count in found.items() if name in ORIGINAL_LEAK_KINDS}
        if found:
            add('INTERNAL_ID_LEAK', {'index': None, 'section': block['section'], 'markdown_start': block['start'],
                                     'markdown_end': block['end']},
                'Служебные идентификаторы в чистовом тексте: ' + ', '.join(f'{k}={v}' for k, v in found.items()) + '.',
                block['text'][:200], block_kind=block['kind'], counts=found)

    # Preparation metadata and misplaced citations: same rule for originals and exports, code included.
    meta = Counter()
    for block in blocks:
        where = {'index': None, 'section': block['section'], 'markdown_start': block['start'],
                 'markdown_end': block['end']}
        found = {name: len(pattern.findall(block['text'])) for name, pattern in PROJECT_META.items()}
        found = {name: count for name, count in found.items() if count}
        if found:
            meta.update(found)
            add('PROJECT_META_LEAK', where,
                'Служебные сведения о подготовке работы (файлы инструкций агентов, коммиты, локальные пути): '
                + ', '.join(f'{k}={v}' for k, v in found.items()) + '.',
                block['text'][:200], ranking=False, block_kind=block['kind'], counts=found)
        for pattern, excerpt in misplaced_citations(block):
            detail = {'caption': 'Отсылка в названии таблицы или подписи рисунка; перенести в текст или ячейку.',
                      'header': 'Отсылка в заголовке столбца; перенести в ячейки или в предложение перед таблицей.',
                      'source_column': 'Отдельный столбец отсылок; перенести отсылки в ячейки со значениями '
                                       'и удалить столбец.'}[pattern]
            add('TABLE_CITATION', where, detail, excerpt[:200], ranking=False, block_kind=block['kind'],
                pattern=pattern)

    # Cross-section restatement by content-lemma overlap.
    overlaps, recurring_pairs = [], []
    if paragraphs:
        content, nouns = [], []
        for paragraph in paragraphs:
            lemmas, terms = set(), set()
            for record in paragraph['sentences']:
                for token in words(record['text']):
                    tag = morph.pos(token)
                    if (tag in CONTENT_TAGS if morphology_ok else len(token) > 3):
                        lemmas.add(morph.lemma(token))
                    if tag in ('NOUN', 'LATN') or (tag == 'NUMB' and re.search(r'[^\W\d_]', token)):
                        terms.add(morph.lemma(token))
            content.append(lemmas)
            nouns.append(terms)
        frequency = Counter(term for terms in nouns for term in terms)
        pair_sections = {}
        for paragraph, terms in zip(paragraphs, nouns):
            rare = sorted(term for term in terms if 2 <= frequency[term] <= .25 * len(paragraphs))
            for a_index, first in enumerate(rare):
                for second in rare[a_index + 1:]:
                    pair_sections.setdefault((first, second), set()).add(paragraph['section'])
        recurring_pairs = sorted(({'terms': list(pair), 'sections': sorted(map(str, sections))}
                                  for pair, sections in pair_sections.items() if len(sections) >= 4),
                                 key=lambda item: (-len(item['sections']), item['terms']))[:20]
        for i, first in enumerate(paragraphs):
            for j in range(i + 1, len(paragraphs)):
                second = paragraphs[j]
                if first['section'] == second['section'] or min(len(content[i]), len(content[j])) < 15:
                    continue
                shared = content[i] & content[j]
                jaccard = len(shared) / len(content[i] | content[j])
                if jaccard >= .22:
                    overlaps.append({'paragraphs': [i, j], 'sections': [first['section'], second['section']],
                                     'jaccard': round(jaccard, 3), 'shared_lemmas': sorted(shared)[:25]})
        overlaps.sort(key=lambda item: -item['jaccard'])
        for item in overlaps[:20]:
            paragraph = paragraphs[item['paragraphs'][1]]
            add('CROSS_SECTION_RESTATEMENT', paragraph,
                f'Абзац пересказывает абзац {item["paragraphs"][0]} из раздела «{item["sections"][0]}» '
                f'(Jaccard содержательных лемм {item["jaccard"]}).',
                paragraph['sentences'][0]['text'], related_paragraph=item['paragraphs'][0])

    for number, finding in enumerate(findings, 1):
        finding['id'] = f'AUTO-{number:03d}'
        if finding['paragraph_index'] is not None:
            key = 'codes' if finding['ranking'] else 'advisory_codes'
            paragraphs[finding['paragraph_index']][key].append(finding['code'])

    per = lambda count, size: count * size / global_words if global_words else None
    return {
        'schema_version': 2,
        'scope': 'authored_prose',
        'excluded_block_kinds': ['heading', 'table', 'list', 'quote', 'code', 'figure', 'caption', 'markup'],
        'block_counts': dict(Counter(block['kind'] for block in blocks)),
        'morphology': {'status': status, 'reason': reason, 'analyzer_version': _version('pymorphy3')},
        'paragraph_count': len(paragraphs),
        'sentence_count': len(lengths),
        'word_count': global_words,
        'sentence_length': {
            'mean': statistics.mean(lengths) if lengths else None,
            'median': statistics.median(lengths) if lengths else None,
            'cv': cv,
            'band': list(BAND),
            'in_band_share': in_band / len(lengths) if lengths else None,
            'outside_band_share': 1 - in_band / len(lengths) if lengths else None,
            'short_share': sum(n <= SHORT_SENTENCE for n in lengths) / len(lengths) if lengths else None,
            'long_share': sum(n > BAND[1] for n in lengths) / len(lengths) if lengths else None,
        },
        'paragraph_sentence_cv_median': statistics.median(paragraph_cvs) if paragraph_cvs else None,
        'syntax': {
            'gerund_tails': len(tails),
            'gerund_tails_per_300_words': per(len(tails), 300) if morphology_ok else None,
            'gerunds_per_1000_words': per(gerunds, 1000) if morphology_ok else None,
            'participles_per_1000_words': per(participles, 1000) if morphology_ok else None,
            'adjacent_same_start_scheme_ratio': same_scheme / within_pairs if morphology_ok and within_pairs else None,
            'top_start_schemes': [{'scheme': s, 'count': n} for s, n in Counter(schemes).most_common(10)],
            'connective_chain_pairs': connective_pairs,
            'conclusion_closer_share': closer_share,
            'punchline_closers': sum(f['code'] == 'PUNCHLINE_CLOSER' for f in findings),
            'short_after_long': sum(1 for a, b in zip(sequence, sequence[1:])
                                    if a['paragraph'] == b['paragraph'] and a['words'] >= 20 and b['words'] <= SHORT_SENTENCE),
        },
        'budgets': {
            'gerund_tail': {'limit': '1 per 300 words', 'observed_per_300_words': per(len(tails), 300) if morphology_ok else None},
            'contrast_frame': {'limit': '1 per 300 words', 'count': contrasts, 'observed_per_300_words': per(contrasts, 300)},
            'intensifier': {'limit': '1 per 500 words', 'count': intensifier_hits, 'observed_per_1000_words': per(intensifier_hits, 1000)},
            'parenthetical_enumeration': {'limit': '1 per paragraph', 'count': enumerations},
            'weak_modal': {'limit': '1 per 300 words', 'count': len(modal_positions)},
            'template_phrase': {'limit': '1 per 500 words', 'count': len(template_positions),
                                'observed_per_1000_words': per(len(template_positions), 1000)},
            'conclusion_closer': {'limit': f'at most {CLOSER_SHARE_LIMIT:.0%} of prose paragraphs',
                                  'count': closers, 'share': closer_share},
        },
        'specificity': {'anchors': anchors, 'anchors_per_1000_words': anchors_per_1000,
                        'target_per_1000_words': SPECIFICITY_LIMIT, **dict(specificity_totals),
                        'paragraphs_without_anchors': bare,
                        'method': 'Per prose paragraph: tokens with digits, [S…]/[R…] or numeric references and '
                                  '(Author, year), «quotations», capitalised Cyrillic words after the first word '
                                  'of a sentence, Latin-script tokens. A proxy for context specificity, not a quality score.'},
        'section_openings': openings,
        'opening_types': dict(opening_types),
        'opening_vocabulary': 'plan card opening list (docs/contracts.md, section B) plus unclassified',
        'opening_check': opening_check,
        'repeated_phrases': {'candidates': candidates, 'candidate_occurrence_share': repeated_share,
                             'method': 'Lowercase word n-grams of 3–6 tokens within sentences, at least '
                                       f'{REPEAT_MIN_COUNT} occurrences and two words of 4+ letters, longest kept. '
                                       'Template phrases are budgeted separately (TEMPLATE_PHRASE). Terms and names '
                                       'are not excluded automatically.'},
        'internal_ids': dict(leaks),
        'internal_id_policy': id_policy,
        'project_meta': dict(meta),
        'cross_section_overlap': overlaps[:20],
        'recurring_term_pairs': recurring_pairs,
        'recurring_term_pairs_method': 'Pairs of nouns or identifiers found together in paragraphs of at least four sections; '
                                       'candidates for repeated anchor scenarios or antitheses, reviewed manually.',
        'paragraphs': [{key: value for key, value in p.items() if key != 'sentences'} |
                       {'sentence_count': len(p['sentences']), 'excerpt': p['sentences'][0]['text'][:160]}
                       for p in paragraphs],
        'findings': findings,
        'interpretation': 'Editorial candidates for review, not authorship evidence. Budgets are style policy, not detector thresholds.',
        'method': 'Prose blocks only; markers [S…]/[R…], numeric references and inline Markdown removed before counting. '
                  'Words include numbers and hyphenated forms. Sentence split skips common abbreviations and initials. '
                  'POS tags use the first pymorphy3 parse.',
    }


def _version(package):
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def main(argv=None):
    import argparse
    import hashlib
    import json
    from pathlib import Path
    from check_ai_detector import split_body
    from plan_check import load_plan, ordered_texts

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('drafts', nargs='*', type=Path,
                        help='Markdown files, concatenated in the given order. Optional with --thesis-root.')
    parser.add_argument('--thesis-root', type=Path,
                        help='Read plan cards: without drafts, take every written section in outline order; '
                             'compare section openings with the planned opening type.')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if not args.drafts and not args.thesis_root:
        parser.error('Pass at least one draft or --thesis-root.')

    plan = load_plan(args.thesis_root) if args.thesis_root else None
    if plan and not args.drafts:
        files = [(section_id, card, path) for section_id, card, path in ordered_texts(plan)]
        if not files:
            parser.error('No written section texts found through plan cards.')
    else:
        by_path = {}
        if plan:
            for section_id, card in plan['cards'].items():
                if card['text_path']:
                    by_path[(plan['root'] / card['text_path']).resolve()] = (section_id, card)
        files = [(*by_path.get(path.resolve(), (None, None)), path) for path in args.drafts]

    if len(files) == 1 and not plan:
        data = files[0][2].read_bytes()
        body, bibliography = split_body(data.decode('utf-8-sig'))
        report = {'draft': str(files[0][2]), 'draft_sha256': hashlib.sha256(data).hexdigest(),
                  'bibliography': bibliography, **structural_report(body)}
    else:
        parts, sources, cursor = [], [], 0
        for section_id, card, path in files:
            data = path.read_bytes()
            text = data.decode('utf-8-sig').strip('\n')
            if parts:
                cursor += 2
            sources.append({'path': str(path), 'section_id': section_id,
                            'opening': card['opening'] if card else None,
                            'sha256': hashlib.sha256(data).hexdigest(),
                            'markdown_start': cursor, 'markdown_end': cursor + len(text)})
            parts.append(text)
            cursor += len(text)
        document = '\n\n'.join(parts) + '\n'
        body, bibliography = split_body(document)
        planned = [{'section_id': s['section_id'], 'opening': s['opening'],
                    'markdown_start': s['markdown_start'], 'markdown_end': s['markdown_end']}
                   for s in sources if s['section_id']]
        policy = 'originals' if sources and all(s['section_id'] for s in sources) else 'export'
        report = {'draft': None, 'sources': sources,
                  'draft_sha256': hashlib.sha256(document.encode('utf-8')).hexdigest(),
                  'draft_sha256_method': 'UTF-8 bytes of the sources joined by a blank line, as in tools/build_final.py',
                  'thesis_root': str(args.thesis_root) if args.thesis_root else None,
                  'bibliography': bibliography,
                  **structural_report(body, planned_openings=planned, id_policy=policy)}
    result = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding='utf-8')
    else:
        sys.stdout.write(result)


if __name__ == '__main__':
    main()
