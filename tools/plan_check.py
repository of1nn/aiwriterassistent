"""Validate thesis plan cards, outline order and section contexts.

Checks the rules that Planner and Context Builder otherwise apply by reading:
closed ``opening`` list, scenario budget, distinct neighbour modes and openings,
``anchor_scenarios`` limits, uneven subsection budgets, prerequisite cycles,
filled ``already_said``/``forbidden_restatements`` and the build order.

Card syntax is tolerant: ``field: value`` lines (also as list items, in YAML
front matter or as ``| field | value |`` table rows) and list fields given as a
field line or a ``## field`` heading followed by list items.
"""

import json
import re
import sys
from pathlib import Path

OPENINGS = ('normative_fact', 'definition_or_quote', 'data_limitation', 'table_or_figure',
            'code_or_config', 'measured_result', 'scenario')
SCENARIO_LIMIT = 2
ANCHOR_SECTION_LIMIT = 2
LIST_FIELDS = ('already_said', 'forbidden_restatements', 'source_quotes', 'anchor_scenarios',
               'prerequisite_ids', 'order', 'questions', 'task_ids', 'excluded_topics')
SCALAR_FIELDS = ('id', 'parent_id', 'title', 'text_path', 'context_path', 'summary_path', 'goal',
                 'opening', 'rhetorical_mode', 'word_budget', 'budget', 'words', 'volume',
                 'acceptance', 'expected_findings', 'needed_sources', 'revision', 'target_id',
                 'opening_summary', 'openings', 'opening_types', 'genre')
KNOWN_FIELDS = set(LIST_FIELDS) | set(SCALAR_FIELDS)
REQUIRED_PATHS = ('text_path', 'context_path', 'summary_path')
RECOMMENDED = ('title', 'goal', 'acceptance')
BUDGET_FIELDS = ('word_budget', 'budget', 'words', 'volume')

FIELD = re.compile(r'^\s{0,3}(?:[-*+]\s+)?(?:\*\*|__)?`?(?P<name>[A-Za-z_]\w*)`?(?:\*\*|__)?\s*:\s*(?P<value>.*)$')
TABLE_FIELD = re.compile(r'^\s*\|\s*(?:\*\*)?`?(?P<name>[A-Za-z_]\w*)`?(?:\*\*)?\s*\|\s*(?P<value>.*?)\s*\|?\s*$')
HEADING = re.compile(r'^\s{0,3}(#{1,6})\s+(?P<title>.+?)\s*#*\s*$')
ITEM = re.compile(r'^(?P<indent>\s*)(?:[-*+]|\d{1,3}[.)])\s+(?P<text>.*)$')
FENCE = re.compile(r'^\s{0,3}(`{3,}|~{3,})')
EMPTY = re.compile(r'^\s*(?:явно\s+)?(?:\[\s*\]|пуст\w*|нет|none|empty|null|отсутству\w*|[—–-])'
                   r'\s*(?:$|[:.,;(—–-]\s*)(?P<reason>.*)$', re.IGNORECASE)


def _clean(value):
    value = re.sub(r'\*\*|__|`', '', value).strip()
    return value.strip('"\'«» ')


def parse_fields(text):
    """Return ``{name: {'value': str, 'items': [(indent, text)], 'line': int}}`` for known fields."""
    fields, current, fence, last_item = {}, None, None, False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fence = None if fence else line
            current = None
            continue
        if fence or line.strip() == '---':
            continue
        heading = HEADING.match(line)
        if heading:
            name = _clean(heading['title']).lower()
            current = name if name in KNOWN_FIELDS and name not in fields else None
            if current:
                fields[current] = {'value': '', 'items': [], 'line': number}
            last_item = False
            continue
        match = FIELD.match(line) or TABLE_FIELD.match(line)
        if match and match['name'].lower() in KNOWN_FIELDS:
            name = match['name'].lower()
            if name in fields:
                current = None
                continue
            value = match['value'].strip().rstrip('|').strip()
            fields[name] = {'value': value, 'items': [], 'line': number}
            current, last_item = name, False
            continue
        if current is None:
            continue
        item = ITEM.match(line)
        if item:
            fields[current]['items'].append((len(item['indent'].expandtabs(4)), item['text'].strip()))
            last_item = True
        elif not line.strip():
            continue
        elif last_item and line[:1].isspace():
            indent, previous = fields[current]['items'][-1]
            fields[current]['items'][-1] = (indent, previous + ' ' + line.strip())
        elif not fields[current]['items'] and not fields[current]['value']:
            fields[current]['value'] = line.strip()
        else:
            current, last_item = None, False
    return fields


def scalar(fields, name):
    entry = fields.get(name)
    if not entry:
        return None
    value = _clean(entry['value'])
    if not value and entry['items']:
        value = _clean(entry['items'][0][1])
    return value or None


def token(fields, name):
    value = scalar(fields, name)
    if value is None:
        return None
    found = re.match(r'[A-Za-z_][\w-]*', value)
    return found.group(0).lower() if found else value.lower()


def list_status(fields, name):
    """``missing``, ``empty_without_reason``, ``empty_with_reason`` or ``filled``."""
    entry = fields.get(name)
    if entry is None:
        return 'missing'
    texts = [_clean(entry['value'])] if _clean(entry['value']) else []
    texts += [_clean(text) for _, text in entry['items'] if _clean(text)]
    if not texts:
        return 'empty_without_reason'
    if len(texts) <= 2:
        joined = ' '.join(texts)
        empty = EMPTY.match(joined)
        if empty:
            reason = re.findall(r'[^\W\d_]+', empty['reason'])
            return 'empty_with_reason' if len(reason) >= 2 else 'empty_without_reason'
    return 'filled'


def ids_in(text, known):
    found = []
    for candidate in re.findall(r'(?<![\w-])[\w][\w-]*(?![\w-])', text):
        if candidate in known and candidate not in found:
            found.append(candidate)
    return found


def normalized(fields, name):
    value = scalar(fields, name)
    return re.sub(r'\s+', ' ', value).strip().lower() if value else None


def first_int(value):
    match = re.search(r'\d[\d\s ]*', value or '')
    return int(re.sub(r'\D', '', match.group(0))) if match else None


def load_plan(root):
    """Read ``plan/outline.md`` and ``plan/sections/*.md``; return cards in outline order."""
    root = Path(root)
    issues = []
    cards = {}
    for path in sorted((root / 'plan' / 'sections').glob('*.md')):
        text = path.read_text(encoding='utf-8-sig')
        fields = parse_fields(text)
        section_id = scalar(fields, 'id') or path.stem
        heading = next((HEADING.match(line) for line in text.splitlines() if HEADING.match(line)), None)
        if section_id in cards:
            issues.append(issue('error', 'DUPLICATE_ID', section_id, f'ID повторяется в {path.name}.'))
            continue
        budget = next((first_int(scalar(fields, name)) for name in BUDGET_FIELDS if scalar(fields, name)), None)
        prerequisites = fields.get('prerequisite_ids')
        prerequisite_text = ''
        if prerequisites:
            prerequisite_text = ' '.join([prerequisites['value']] + [text for _, text in prerequisites['items']])
        cards[section_id] = {
            'id': section_id, 'card_path': str(path.relative_to(root)).replace('\\', '/'), 'fields': fields,
            'title': scalar(fields, 'title') or (_clean(heading['title']) if heading else None),
            'parent_id': token(fields, 'parent_id'),
            'opening': token(fields, 'opening'), 'rhetorical_mode': normalized(fields, 'rhetorical_mode'),
            'budget': budget, 'prerequisite_text': prerequisite_text,
            **{name: scalar(fields, name) for name in REQUIRED_PATHS},
        }
    for card in cards.values():
        if card['parent_id'] in ('unknown', 'none', 'null', '-'):
            card['parent_id'] = None
        card['prerequisite_ids'] = [i for i in ids_in(card['prerequisite_text'], cards) if i != card['id']]
    parents = {card['parent_id'] for card in cards.values() if card['parent_id']}
    for card in cards.values():
        # A card with children is a container: its text (e.g. chapters/01/chapter.md) is assembled
        # from the children, so it needs no own paths and is not read as a section text.
        card['container'] = card['id'] in parents

    outline_path = root / 'plan' / 'outline.md'
    outline_text = outline_path.read_text(encoding='utf-8-sig') if outline_path.is_file() else None
    outline_fields = parse_fields(outline_text) if outline_text else {}
    order, inferred = [], False
    if outline_text is None:
        issues.append(issue('error', 'OUTLINE_MISSING', None, 'Нет plan/outline.md.'))
    elif 'order' in outline_fields:
        entry = outline_fields['order']
        order = ids_in(' '.join([entry['value']] + [text for _, text in entry['items']]), cards)
    else:
        inferred = True
        skip = ('anchor_scenarios', 'opening_summary', 'openings', 'opening_types')
        current_skip = False
        for line in outline_text.splitlines():
            heading = HEADING.match(line)
            field = FIELD.match(line) or TABLE_FIELD.match(line)
            if heading:
                current_skip = _clean(heading['title']).lower() in skip
            elif field and field['name'].lower() in KNOWN_FIELDS:
                current_skip = field['name'].lower() in skip
            elif current_skip and line.strip() and not ITEM.match(line) and not line[:1].isspace():
                current_skip = False
            if current_skip:
                continue
            for found in ids_in(line, cards)[:1]:
                if found not in order:
                    order.append(found)
    return {'root': root, 'cards': cards, 'order': order, 'order_inferred': inferred,
            'outline_fields': outline_fields, 'outline_exists': outline_text is not None, 'issues': issues}


def issue(severity, code, section_id, message, **extra):
    return {'severity': severity, 'code': code, 'section_id': section_id, 'message': message, **extra}


def chapter_of(section_id, cards):
    seen = set()
    while section_id in cards and cards[section_id]['parent_id'] in cards and section_id not in seen:
        seen.add(section_id)
        section_id = cards[section_id]['parent_id']
    return section_id


def check_plan(plan):
    cards, order = plan['cards'], plan['order']
    issues = list(plan['issues'])
    if plan['order_inferred'] and order:
        issues.append(issue('warning', 'ORDER_INFERRED', None,
                            'В outline нет поля order: порядок разделов восстановлен по первому упоминанию ID.'))
    for section_id in cards:
        if plan['outline_exists'] and section_id not in order:
            issues.append(issue('error', 'NOT_IN_OUTLINE', section_id, 'Карточка не входит в порядок outline.'))
    for section_id, card in cards.items():
        for name in REQUIRED_PATHS:
            if not card[name] and not card['container']:
                issues.append(issue('error', 'MISSING_FIELD', section_id, f'Нет поля {name}.', field=name))
        for name in RECOMMENDED:
            if not (card['title'] if name == 'title' else scalar(card['fields'], name)):
                issues.append(issue('warning', 'MISSING_FIELD', section_id, f'Нет поля {name}.', field=name))
        if card['opening'] is None:
            issues.append(issue('warning', 'LEGACY_CARD', section_id,
                                'Нет opening: старая карточка, Writer выбирает начало сам.', field='opening'))
        elif card['opening'] not in OPENINGS:
            issues.append(issue('error', 'INVALID_OPENING', section_id,
                                f'opening «{card["opening"]}» вне закрытого списка: {", ".join(OPENINGS)}.'))
        if card['rhetorical_mode'] is None:
            issues.append(issue('warning', 'LEGACY_CARD', section_id, 'Нет rhetorical_mode.', field='rhetorical_mode'))
        if card['parent_id'] and card['parent_id'] not in cards:
            issues.append(issue('error', 'UNKNOWN_PARENT', section_id, f'parent_id {card["parent_id"]} не найден.'))

    scenario = [i for i in order if cards[i]['opening'] == 'scenario']
    if len(scenario) > SCENARIO_LIMIT:
        for section_id in scenario[SCENARIO_LIMIT:]:
            issues.append(issue('error', 'SCENARIO_BUDGET', section_id,
                                f'opening scenario у {len(scenario)} разделов, допустимо {SCENARIO_LIMIT}: '
                                + ', '.join(scenario) + '.'))

    texts = [i for i in order if cards[i]['text_path'] and not cards[i]['container']]
    for name, code in (('opening', 'NEIGHBOUR_OPENING'), ('rhetorical_mode', 'NEIGHBOUR_MODE')):
        valued = [i for i in texts if cards[i][name]]
        for previous, current in zip(valued, valued[1:]):
            if cards[previous][name] == cards[current][name]:
                issues.append(issue('error', code, current,
                                    f'{name} «{cards[current][name]}» совпадает с соседним разделом {previous}.',
                                    neighbour=previous))

    outline = plan['outline_fields']
    if plan['outline_exists'] and any(c['opening'] for c in cards.values()) \
            and not any(name in outline for name in ('opening_summary', 'openings', 'opening_types')):
        issues.append(issue('warning', 'NO_OPENING_SUMMARY', None, 'В outline нет сводки типов начал (opening_summary).'))

    anchors = []
    if 'anchor_scenarios' in outline:
        entry = outline['anchor_scenarios']
        groups, base = [], None
        for indent, text in entry['items']:
            if base is None or indent <= base:
                base = indent if base is None else base
                groups.append(text)
            else:
                groups[-1] += ' ' + text
        if not groups and _clean(entry['value']) and not EMPTY.match(_clean(entry['value'])):
            groups = [entry['value']]
        by_chapter = {}
        for number, text in enumerate(groups, 1):
            bound = ids_in(text, cards)
            name = re.match(r'\s*([^:;—–-]{1,60})', text)
            label = name.group(1).strip() if name else f'#{number}'
            anchors.append({'label': label, 'sections': bound})
            if len(bound) > ANCHOR_SECTION_LIMIT:
                issues.append(issue('error', 'ANCHOR_OVERUSE', None,
                                    f'Сценарий «{label}» привязан к {len(bound)} разделам, допустимо {ANCHOR_SECTION_LIMIT}.',
                                    sections=bound))
            if not bound:
                issues.append(issue('warning', 'ANCHOR_UNBOUND', None, f'Сценарий «{label}» не привязан к разделам.'))
            for chapter in {chapter_of(i, cards) for i in bound}:
                by_chapter.setdefault(chapter, []).append(label)
        for chapter, labels in by_chapter.items():
            if len(labels) > 1:
                issues.append(issue('error', 'ANCHOR_PER_CHAPTER', chapter,
                                    f'В главе {chapter} больше одного сценария: {", ".join(labels)}.'))

    children = {}
    for section_id in order:
        card = cards[section_id]
        if card['budget'] is not None:
            children.setdefault(card['parent_id'], []).append(section_id)
    for parent, members in children.items():
        if len(members) >= 3 and len({cards[i]['budget'] for i in members}) == 1:
            issues.append(issue('warning', 'EQUAL_BUDGETS', parent,
                                f'У подразделов {", ".join(members)} одинаковый объём {cards[members[0]]["budget"]}; '
                                'допустимо только по прямому требованию методички.'))

    state, stack = {}, []

    def visit(node):
        state[node] = 'active'
        stack.append(node)
        for target in cards[node]['prerequisite_ids']:
            if state.get(target) == 'active':
                cycle = stack[stack.index(target):] + [target]
                issues.append(issue('error', 'PREREQUISITE_CYCLE', node, 'Цикл зависимостей: ' + ' → '.join(cycle) + '.'))
            elif target not in state:
                visit(target)
        stack.pop()
        state[node] = 'done'

    for section_id in cards:
        if section_id not in state:
            visit(section_id)
    for section_id, card in cards.items():
        for target in card['prerequisite_ids']:
            if target in order and section_id in order and order.index(target) > order.index(section_id):
                issues.append(issue('warning', 'PREREQUISITE_LATER', section_id,
                                    f'Предпосылка {target} стоит в outline после раздела.'))

    root = plan['root']
    drafted = []
    for section_id in order:
        card = cards[section_id]
        path = root / card['text_path'] if card['text_path'] and not card['container'] else None
        if not path or not path.is_file():
            continue
        drafted.append(section_id)
        heading = next((HEADING.match(line) for line in path.read_text(encoding='utf-8-sig').splitlines()
                        if HEADING.match(line)), None)
        if card['title'] and heading:
            normalize = lambda value: re.sub(r'^[\d.\s]+', '', _clean(value)).lower()
            if normalize(card['title']) not in normalize(heading['title']):
                issues.append(issue('warning', 'HEADING_MISMATCH', section_id,
                                    f'Заголовок «{heading["title"]}» не совпадает с названием карточки «{card["title"]}».'))
    return issues, anchors, drafted


def check_context(plan, section_id):
    card = plan['cards'].get(section_id)
    if card is None:
        return {'status': 'incomplete', 'issues': [issue('error', 'UNKNOWN_SECTION', section_id, 'Нет карточки раздела.')]}
    if not card['context_path']:
        return {'status': 'incomplete', 'issues': [issue('error', 'MISSING_FIELD', section_id, 'Нет context_path.')]}
    path = plan['root'] / card['context_path']
    if not path.is_file():
        return {'status': 'incomplete', 'context_path': card['context_path'],
                'issues': [issue('error', 'CONTEXT_MISSING', section_id, f'Нет файла {card["context_path"]}.')]}
    fields = parse_fields(path.read_text(encoding='utf-8-sig'))
    issues, statuses = [], {}
    for name in ('already_said', 'forbidden_restatements'):
        statuses[name] = list_status(fields, name)
        if statuses[name] in ('missing', 'empty_without_reason'):
            issues.append(issue('error', 'CONTEXT_INCOMPLETE', section_id,
                                f'{name}: {statuses[name]}; нужен список или явная пустота с причиной.', field=name))
    statuses['source_quotes'] = list_status(fields, 'source_quotes')
    if statuses['source_quotes'] == 'missing':
        issues.append(issue('warning', 'NO_SOURCE_QUOTES', section_id,
                            'Нет поля source_quotes; при наличии source_notes его нужно заполнить.', field='source_quotes'))
    for name in ('opening', 'rhetorical_mode'):
        value = token(fields, name) if name == 'opening' else normalized(fields, name)
        if card[name] and value and value != card[name]:
            issues.append(issue('error', 'CONTEXT_CARD_MISMATCH', section_id,
                                f'{name} в контексте «{value}», в карточке «{card[name]}».', field=name))
        elif card[name] and not value:
            issues.append(issue('warning', 'CONTEXT_FIELD_MISSING', section_id, f'В контексте нет {name}.', field=name))
    status = 'incomplete' if any(i['severity'] == 'error' for i in issues) else 'complete'
    return {'status': status, 'context_path': card['context_path'], 'lists': statuses, 'issues': issues}


def check_manifest(plan, manifest_path):
    """Compare the build list with outline order.

    Entries may be the originals (``text_path``) or derived copies from Bibliography Builder
    that keep the original relative path at the end, e.g. ``state/runs/<run>/derived/<text_path>``.
    """
    entries = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    paths = []
    for entry in entries:
        if isinstance(entry, dict):
            if entry.get('body', True) is False:
                continue
            entry = entry.get('path')
        paths.append(str(entry).replace('\\', '/'))
    expected = [(section_id, card['text_path'].replace('\\', '/')) for section_id, card, _ in ordered_texts(plan)]
    issues, matched = [], []
    for path in paths:
        hit = next((section_id for section_id, text_path in expected
                    if path == text_path or path.endswith('/' + text_path)), None)
        if hit is None:
            issues.append(issue('warning', 'MANIFEST_UNMATCHED', None,
                                f'{path} не сопоставлен с text_path карточек (ожидается исходный путь в конце).'))
        else:
            matched.append(hit)
    missing = [section_id for section_id, _ in expected if section_id not in matched]
    if missing:
        issues.append(issue('error', 'MANIFEST_MISSING', None,
                            'В списке сборки нет написанных разделов: ' + ', '.join(missing) + '.'))
    order = [section_id for section_id, _ in expected if section_id in matched]
    if matched != order:
        issues.append(issue('error', 'MANIFEST_ORDER', None, 'Порядок списка сборки не совпадает с outline.',
                            expected=order, actual=matched))
    return issues


def ordered_texts(plan):
    """``[(section_id, card, path)]`` of existing section texts in outline order."""
    result = []
    for section_id in plan['order']:
        card = plan['cards'][section_id]
        if card['text_path'] and not card['container'] and (plan['root'] / card['text_path']).is_file():
            result.append((section_id, card, plan['root'] / card['text_path']))
    return result


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('thesis_root', type=Path)
    parser.add_argument('--context', action='append', default=[], metavar='SECTION_ID',
                        help='Check the context of this section (repeatable).')
    parser.add_argument('--all-contexts', action='store_true', help='Check every existing context file.')
    parser.add_argument('--context-only', action='store_true',
                        help='Report and gate only on the requested contexts, not on plan-wide issues.')
    parser.add_argument('--manifest', type=Path, help='Build manifest JSON to compare with outline order.')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    plan = load_plan(args.thesis_root)
    issues, anchors, drafted = check_plan(plan)
    if args.context_only:
        issues = []
    contexts = {}
    targets = list(args.context)
    if args.all_contexts:
        targets += [i for i in plan['order'] if plan['cards'][i]['context_path']
                    and (plan['root'] / plan['cards'][i]['context_path']).is_file() and i not in targets]
    for section_id in targets:
        contexts[section_id] = check_context(plan, section_id)
        issues += contexts[section_id]['issues']
    if args.manifest:
        issues += check_manifest(plan, args.manifest)
    errors = sum(i['severity'] == 'error' for i in issues)
    cards = plan['cards']
    report = {
        'thesis_root': str(args.thesis_root),
        'status': 'fail' if errors else 'warnings' if issues else 'pass',
        'order': plan['order'], 'order_inferred': plan['order_inferred'],
        'openings': {i: cards[i]['opening'] for i in plan['order']},
        'opening_counts': {name: sum(cards[i]['opening'] == name for i in plan['order']) for name in OPENINGS},
        'rhetorical_modes': {i: cards[i]['rhetorical_mode'] for i in plan['order']},
        'anchor_scenarios': anchors, 'drafted_sections': drafted,
        'contexts': {i: {k: v for k, v in c.items() if k != 'issues'} for i, c in contexts.items()},
        'issues': issues,
        'method': 'Tolerant Markdown field parsing; see docs/contracts.md, sections B and E.',
    }
    result = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding='utf-8')
    else:
        sys.stdout.write(result)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
