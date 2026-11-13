"""Structural style metrics for authored prose of a thesis Markdown body."""

import re
import statistics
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
    r'(?<![\w-])(?:не\s+[^.;:!?,]{1,80},\s+а\s+|тогда\s+как|напротив|в\s+отличие\s+от|,\s*а\s+не\s+)',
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


def opening_type(first, second):
    lowered = first.lower()
    if '?' in first:
        kind = 'question'
    elif starts_with(first, SCENARIO_STARTS):
        kind = 'scenario'
    elif re.search(r'таблиц|рисун|схем|листинг', lowered[:80]):
        kind = 'table_or_figure_reference'
    elif re.search(r'\b(?:19|20)\d{2}\b|\bфз\b|\bст\.\s*\d|\bгк\b|закон|постановлен|стандарт|гост', lowered):
        kind = 'normative_fact'
    elif re.search(r'\s\u2014\s|называ|понима|определя', lowered):
        kind = 'definition'
    elif CODE_IDENTIFIER.search(first) or '`' in first:
        kind = 'code_or_configuration'
    else:
        kind = 'statement'
    return kind, bool(second and starts_with(second, PIVOT_STARTS))


def budget_hits(positions, window):
    """Occurrences that make some window of ``window`` words hold more than one hit."""
    return [i for i in range(1, len(positions)) if positions[i] - positions[i - 1] < window]


def structural_report(body, analyzer=None, use_default_analyzer=True):
    """Measure authored prose only: tables, lists, headings, code, quotes and captions are excluded."""
    if analyzer is None and use_default_analyzer:
        analyzer, status, reason = load_morph()
    else:
        status, reason = ('ok', None) if analyzer is not None else ('disabled', None)
    morph = Morphology(analyzer)
    blocks = markdown_blocks(body)
    paragraphs, findings = [], []
    global_words = 0
    sequence = []

    def add(code, paragraph, detail, excerpt=None, **extra):
        findings.append({'code': code, 'scope': 'paragraph' if paragraph else 'document',
                         'paragraph_index': paragraph['index'] if paragraph else None,
                         'section': paragraph['section'] if paragraph else None,
                         'markdown_start': paragraph['markdown_start'] if paragraph else None,
                         'markdown_end': paragraph['markdown_end'] if paragraph else None,
                         'excerpt': excerpt, 'detail': detail, **extra})

    for block in blocks:
        if block['kind'] != 'prose':
            continue
        sentences = split_sentences(clean_prose(block['text']))
        if not sentences:
            continue
        paragraph = {'index': len(paragraphs), 'block_index': block['index'], 'chapter': block['chapter'],
                     'section': block['section'], 'markdown_start': block['start'],
                     'markdown_end': block['end'], 'sentences': [], 'codes': []}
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
    contrast_positions, intensifier_positions = [], []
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
    for index in budget_hits([p for p, _, _ in contrast_positions], 300):
        _, paragraph, text = contrast_positions[index]
        add('CONTRAST_FRAME', paragraph, 'Больше одной антитезы на 300 слов.', text, over_budget=True)
    for index in budget_hits([p for p, _, _ in intensifier_positions], 500):
        _, paragraph, phrase = intensifier_positions[index]
        add('INTENSIFIER', paragraph, 'Больше одного усилителя на 500 слов.', phrase, over_budget=True)

    # Paragraph closers and section openings.
    closers = sum(1 for p in paragraphs if len(p['sentences']) >= 2 and starts_with(p['sentences'][-1]['text'], CONCLUSION_STARTS))
    openings, seen_sections = [], set()
    for paragraph in paragraphs:
        key = (paragraph['chapter'], paragraph['section'])
        if key in seen_sections or paragraph['section'] is None:
            continue
        seen_sections.add(key)
        sentences = paragraph['sentences']
        kind, pivot = opening_type(sentences[0]['text'], sentences[1]['text'] if len(sentences) > 1 else None)
        openings.append({'section': paragraph['section'], 'paragraph_index': paragraph['index'],
                         'type': kind, 'pivot_to_generalization': pivot})
        if kind in ('scenario', 'question') and sum(o['type'] in ('scenario', 'question') for o in openings) > 2:
            add('HOOK_PIVOT', paragraph, 'Больше двух разделов работы открываются сценарием или вопросом.' +
                (' Второе предложение сразу обобщает сценарий.' if pivot else ''), sentences[0]['text'])
    opening_types = Counter(o['type'] for o in openings)

    # Internal identifiers anywhere outside code.
    leaks = Counter()
    for block in blocks:
        if block['kind'] in ('code', 'heading'):
            continue
        plain = INLINE_CODE.sub(' ', block['text'])
        found = {name: len(pattern.findall(plain)) for name, pattern in INTERNAL_IDS.items()}
        found = {name: count for name, count in found.items() if count}
        if found:
            leaks.update(found)
            add('INTERNAL_ID_LEAK', {'index': None, 'section': block['section'], 'markdown_start': block['start'],
                                     'markdown_end': block['end']},
                'Служебные идентификаторы в чистовом тексте: ' + ', '.join(f'{k}={v}' for k, v in found.items()) + '.',
                block['text'][:200], block_kind=block['kind'], counts=found)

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
            paragraphs[finding['paragraph_index']]['codes'].append(finding['code'])

    per = lambda count, size: count * size / global_words if global_words else None
    return {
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
            'conclusion_closer_share': closers / len(paragraphs) if paragraphs else None,
            'punchline_closers': sum(f['code'] == 'PUNCHLINE_CLOSER' for f in findings),
            'short_after_long': sum(1 for a, b in zip(sequence, sequence[1:])
                                    if a['paragraph'] == b['paragraph'] and a['words'] >= 20 and b['words'] <= SHORT_SENTENCE),
        },
        'budgets': {
            'gerund_tail': {'limit': '1 per 300 words', 'observed_per_300_words': per(len(tails), 300) if morphology_ok else None},
            'contrast_frame': {'limit': '1 per 300 words', 'count': contrasts, 'observed_per_300_words': per(contrasts, 300)},
            'intensifier': {'limit': '1 per 500 words', 'count': intensifier_hits, 'observed_per_1000_words': per(intensifier_hits, 1000)},
            'parenthetical_enumeration': {'limit': '1 per paragraph', 'count': enumerations},
        },
        'section_openings': openings,
        'opening_types': dict(opening_types),
        'internal_ids': dict(leaks),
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


def main():
    import argparse
    import hashlib
    import json
    from pathlib import Path
    from check_ai_detector import split_body

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.draft.read_bytes()
    body, bibliography = split_body(data.decode('utf-8-sig'))
    report = {'draft': str(args.draft), 'draft_sha256': hashlib.sha256(data).hexdigest(),
              'bibliography': bibliography, **structural_report(body)}
    result = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding='utf-8')
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
