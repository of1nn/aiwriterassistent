"""Score a thesis export locally using the configured ONNX detector."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import statistics
import math
from collections import Counter
from functools import lru_cache
from importlib import metadata

if __package__:
    from .ai_detector_models import MODEL_REPOSITORIES, legacy_model_dir, resolve_model_dir
    from .structural_style import clean_prose, markdown_blocks, structural_report
else:
    from ai_detector_models import MODEL_REPOSITORIES, legacy_model_dir, resolve_model_dir
    from structural_style import clean_prose, markdown_blocks, structural_report


@lru_cache(maxsize=1)
def load_lemmatizer():
    """Initialize the optional analyzer once, including failed initialization."""
    try:
        import pymorphy3
    except ModuleNotFoundError as exc:
        status = 'dependency_missing' if exc.name == 'pymorphy3' else 'initialization_error'
        return None, status, str(exc)
    except Exception as exc:
        return None, 'initialization_error', str(exc)
    try:
        return pymorphy3.MorphAnalyzer(lang='ru'), None, None
    except Exception as exc:
        return None, 'initialization_error', str(exc)


def lemma_ttr(tokens):
    def version(package):
        try:
            return metadata.version(package)
        except metadata.PackageNotFoundError:
            return None

    is_russian = lambda word: re.fullmatch(r'[а-яё]+', word) is not None
    details = {'status': 'empty_text', 'reason': None, 'unique_lemmas': None,
               'non_russian_words': sum(not is_russian(word) for word in tokens),
               'analyzer_version': version('pymorphy3'),
               'dictionary_version': version('pymorphy3-dicts-ru')}
    if not tokens:
        return None, details
    analyzer, status, reason = load_lemmatizer()
    if analyzer is None:
        details.update(status=status, reason=reason)
        return None, details
    # Cache within this text to avoid retaining an unbounded vocabulary across runs.
    lemmas = {}
    try:
        for word in tokens:
            if word not in lemmas:
                lemma = analyzer.parse(word)[0].normal_form if is_russian(word) else word
                if not isinstance(lemma, str) or not lemma:
                    raise ValueError('Analyzer returned an empty or invalid normal form.')
                lemmas[word] = lemma
    except Exception as exc:
        details.update(status='analysis_error', reason=str(exc))
        return None, details
    unique = len(set(lemmas.values()))
    details.update(status='ok', unique_lemmas=unique)
    return unique / len(tokens), details


def token_ranges(count, width, stride):
    if count < 0 or width <= 0 or not 0 < stride <= width:
        raise ValueError('Require 0 < stride <= window width.')
    result = []
    for start in range(0, count, stride):
        # Anchor the final window to the document end instead of scoring a tiny tail.
        end = min(start + width, count)
        window = (max(0, end - width) if end == count else start, end)
        if not result or result[-1] != window:
            result.append(window)
        if start + width >= count:
            break
    return result


def review_decision(weighted_mean, scores, mean_threshold, max_threshold, allowed_ratio):
    values = [weighted_mean, mean_threshold, max_threshold, allowed_ratio, *scores]
    if not scores or any(not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError('Policy values and scores must be finite numbers in [0, 1].')
    ratio = sum(s >= mean_threshold for s in scores) / len(scores)
    reasons = []
    if weighted_mean >= mean_threshold:
        reasons.append('mean_threshold')
    if max(scores) >= max_threshold:
        reasons.append('peak_threshold')
    if ratio > allowed_ratio:
        reasons.append('window_ratio_limit')
    return {'requires_review': bool(reasons),
            'label': 'requires_review' if reasons else 'threshold_not_exceeded',
            'reasons': reasons, 'mean_threshold': mean_threshold,
            'max_threshold': max_threshold, 'allowed_window_ratio': allowed_ratio,
            'ratio_comparison': 'strictly_greater',
            'mean_metric': 'token_weighted_mean',
            'interpretation': 'Configured review policy, not a calibrated authorship verdict'}


def finalize_decision(primary, alternate=None, delta=0, tolerance=.2, insufficient_context=False):
    """Make observed instability visible to callers reading only the main decision."""
    decision = {**primary, 'reasons': list(primary['reasons'])}
    if insufficient_context:
        decision.update(label='insufficient_context', requires_review=True)
        decision['reasons'].append('below_minimum_context_policy')
    elif alternate is not None:
        reasons = []
        if primary['requires_review'] != alternate['requires_review']:
            reasons.append('segmentation_decision_changed')
        if abs(delta) >= tolerance:
            reasons.append('segmentation_score_shift')
        if reasons:
            decision.update(label='unstable', requires_review=True)
            decision['reasons'].extend(reasons)
    decision['summary'] = {
        'threshold_not_exceeded': 'Порог модели не превышен; авторство не установлено.',
        'requires_review': 'Обнаружены сигналы выше порога; требуется проверка.',
        'unstable': 'Результат зависит от разбиения текста; требуется проверка.',
        'insufficient_context': 'Недостаточно контекста по выбранным настройкам проверки.',
    }[decision['label']]
    return decision


def compare_decisions(reports):
    """Compare independent decisions without averaging incompatible model scores."""
    labels = [report['decision']['label'] for report in reports]
    disagree = len(set(labels)) > 1
    return {
        'status': 'disagreement' if disagree else 'agreement',
        'requires_review': disagree or any(report['decision']['requires_review'] for report in reports),
        'labels': labels,
        'interpretation': 'Independent model results; agreement does not establish authorship.',
    }


def configured_widths(config):
    local = config['max_length'] - 2
    context = config.get('read_length', config['max_length']) - 2
    if local <= 0 or context < local:
        raise ValueError('Require 2 < max_length <= read_length.')
    return local, context


def aggregate_scores(scores, ranges, count, threshold):
    # Mean window score per token; overlapping tokens contribute only once.
    if not scores or len(scores) != len(ranges) or count <= 0:
        raise ValueError('Nonempty scores and matching token ranges are required.')
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('Threshold must be in [0, 1].')
    if any(not math.isfinite(s) or not 0 <= s <= 1 for s in scores):
        raise ValueError('Scores must be finite values in [0, 1].')
    if any(not 0 <= start < end <= count for start, end in ranges):
        raise ValueError('Token range outside the document.')
    sums, coverage, flagged = [0.0]*count, [0]*count, [False]*count
    for score, (start, end) in zip(scores, ranges, strict=True):
        for index in range(start, end):
            sums[index] += score
            coverage[index] += 1
            flagged[index] |= score >= threshold
    values = [s/n for s, n in zip(sums, coverage) if n]
    ordered = sorted(scores)
    quartiles = statistics.quantiles(scores, n=4, method='inclusive') if len(scores) >= 4 else None
    return {
        'token_weighted_mean': statistics.mean(values) if values else None,
        'flagged_token_fraction': sum(flagged)/len(values) if values else None,
        'flagged_fraction_method': 'union of windows at or above threshold / evaluated tokens',
        'evaluated_tokens': len(values),
        'score_distribution': {'min': min(ordered), 'max': max(ordered),
                               'median': statistics.median(ordered),
                               'quartiles': quartiles, 'std': statistics.pstdev(ordered)},
        'windows_at_or_above_threshold': sum(s >= threshold for s in scores),
    }


def style_metrics(text, mattr_window=50):
    words = lambda value: re.findall(r'[^\W\d_]+', value.lower(), re.UNICODE)
    tokens = words(text)
    paragraphs = [p for p in re.split(r'\n\s*\n', text) if words(p)]
    sentences = [words(s) for s in re.split(r'[.!?]+(?:\s|$)', text) if words(s)]
    def variation(lengths):
        return {'mean': statistics.mean(lengths), 'variance': statistics.pvariance(lengths),
                'cv': statistics.pstdev(lengths)/statistics.mean(lengths)} if lengths else None
    repeats = {}
    for size in range(3, 7):
        grams = Counter(tuple(ws[i:i+size]) for p in paragraphs
                        for ws in [words(p)] for i in range(len(ws)-size+1))
        total = sum(grams.values())
        repeats[str(size)] = {'repeated_occurrence_fraction': sum(n for n in grams.values() if n > 1)/total if total else None,
                             'candidates': [{'text': ' '.join(g), 'count': n} for g,n in grams.most_common(20) if n > 1]}
    starts = Counter(' '.join(s[:3]) for s in sentences if len(s) >= 3)
    lexical_density, lexical_details = lemma_ttr(tokens)
    return {'word_count': len(tokens), 'sentence_count': len(sentences),
            'sentence_length_std': statistics.pstdev([len(s) for s in sentences]) if sentences else None,
            'lexical_density': lexical_density,
            'lexical_density_details': lexical_details,
            'sentence_length': variation([len(s) for s in sentences]),
            'paragraph_length': variation([len(words(p)) for p in paragraphs]),
            'mattr_window': mattr_window,
            'mattr': statistics.mean(len(set(tokens[i:i+mattr_window]))/mattr_window
                                    for i in range(len(tokens)-mattr_window+1)) if len(tokens) >= mattr_window else None,
            'repeated_ngrams': repeats,
            'repeated_sentence_starts': [{'text': s, 'count': n} for s,n in starts.most_common(20) if n > 1],
            'interpretation': 'Editorial candidates, not authorship evidence; terms and quotations are not automatically excluded.',
            'method': 'Unicode alphabetic words, lowercase; regex sentence boundaries (abbreviations may split); sentence_length_std uses population std (ddof=0). Only lexical_density uses optional Russian pymorphy3 first-parse lemmas; non-Russian words retain lowercase surface forms. TTR depends on text length; MATTR and other metrics use surface words.'}


BIBLIOGRAPHY_HEADING = re.compile(
    r'^\s*(?:#{1,6}[ \t]+)?(?:\d+(?:\.\d+)*[.)]?[ \t]+)?'
    r'(?:список (?:использованн(?:ой|ых) )?(?:литературы|источников)|'
    r'список использованных источников и литературы|библиографический список|литература)'
    r'[ \t]*:?[ \t]*(?:#+[ \t]*)?$', re.IGNORECASE)


def split_body(document):
    """Recognize a standalone bibliography heading, excluding fenced examples."""
    cursor, fence = 0, None
    for line in document.splitlines(keepends=True):
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not line[marker.end():].strip():
                fence = None
        elif marker:
            fence = marker[1]
        elif BIBLIOGRAPHY_HEADING.fullmatch(line.strip()):
            return document[:cursor], {'found': True, 'heading': line.strip(), 'start': cursor,
                                      'excluded_characters': len(document) - cursor}
        cursor += len(line)
    return document, {'found': False, 'heading': None, 'start': None, 'excluded_characters': 0}


def prepare_body(document, rules):
    body, _ = split_body(document)
    origins = [(i, i + 1) for i in range(len(body))]

    def strip_body(body, origins):
        start = len(body) - len(body.lstrip())
        end = len(body.rstrip())
        return body[start:end], origins[start:end]

    body, origins = strip_body(body, origins)
    for rule in rules:
        updated_origins = []
        cursor = 0

        def replace(match):
            nonlocal cursor
            start, end = match.span()
            updated_origins.extend(origins[cursor:start])
            cursor = end
            replacement = (rule["replacement"](match) if callable(rule["replacement"])
                           else match.expand(rule["replacement"]))
            if replacement == match.group():
                updated_origins.extend(origins[start:end])
            else:
                # A rewritten span can only be located as a whole in the export.
                boundary = origins[start][0] if start < len(origins) else (
                    origins[-1][1] if origins else 0
                )
                span = (origins[start][0], origins[end - 1][1]) if start < end else (
                    boundary, boundary
                )
                updated_origins.extend([span] * len(replacement))
            return replacement

        body = re.sub(rule["pattern"], replace, body, flags=re.MULTILINE)
        updated_origins.extend(origins[cursor:])
        origins = updated_origins
    return strip_body(body, origins)


def marker_rules(counts):
    """Map [S…] to numeric references by first use; drop [R…] and NEEDS_EVIDENCE as the export would."""
    numbers = {}

    def number_sources(match):
        def replace(source):
            counts['s_markers'] += 1
            return str(numbers.setdefault(source.group(), len(numbers) + 1))
        return re.sub(r'\bS\d{3,}\b', replace, match.group())

    def drop(name):
        def replace(match):
            counts[name] += 1
            return ''
        return replace

    return [
        {'pattern': r'\[[^\]\n]*\bS\d{3,}\b[^\]\n]*\]', 'replacement': number_sources},
        {'pattern': r'\[R\d{3,}\b[^\]\n]*\][ \t]*;[ \t]*', 'replacement': drop('r_markers')},
        {'pattern': r'[ \t]*;?[ \t]*\[R\d{3,}\b[^\]\n]*\]', 'replacement': drop('r_markers')},
        {'pattern': r'[ \t]*\[NEEDS_EVIDENCE:[^\]\n]*\]', 'replacement': drop('needs_evidence')},
    ]


def paragraph_ranges(blocks, token_positions, width):
    """Score each prose paragraph with the preceding block as context, keeping the paragraph whole when it fits."""
    located = []
    for block in blocks:
        if block['kind'] == 'heading':
            continue
        indices = [i for i, position in enumerate(token_positions)
                   if position is not None and block['start'] <= position < block['end']]
        if indices:
            located.append((block, indices[0], indices[-1] + 1))
    result = []
    for number, (block, first, last) in enumerate(located):
        if block['kind'] != 'prose':
            continue
        context = located[number - 1] if number else None
        if last - first >= width:
            ranges = [(first + start, first + end) for start, end in token_ranges(last - first, width, width)]
        else:
            ranges = [(max(context[1] if context else first, last - width), last)]
        result.append({'block': block, 'token_start': first, 'token_end': last, 'ranges': ranges,
                       'context_block_index': context[0]['index'] if context else None})
    return result


def window_offsets(offsets, origins, width, ranges=None):
    result = []
    for start, end in (ranges if ranges is not None else token_ranges(len(offsets), width, width)):
        spans = [
            origins[char_index]
            for first, last in offsets[start:end]
            for char_index in range(first, last)
        ]
        spans = [(first, last) for first, last in spans if first < last]
        result.append({
            "token_start": start,
            "token_end": end,
            "markdown_start": min((first for first, _ in spans), default=None),
            "markdown_end": max((last for _, last in spans), default=None),
        })
    return result


def score_ranges(session, config, ids, ranges, np):
    """Reuse identical windows; run large contexts individually to bound padding."""
    unique = list(dict.fromkeys(ranges))
    by_range, cursor = {}, 0
    while cursor < len(unique):
        group, padded_width = [], 0
        while cursor < len(unique) and len(group) < 8:
            first, last = unique[cursor]
            next_width = max(padded_width, last - first + 2)
            if group and next_width * (len(group) + 1) > 4096:
                break
            padded_width = next_width
            group.append((first, last))
            cursor += 1
        batch = np.full((len(group), padded_width), config['pad_id'], dtype=np.int64)
        mask = np.zeros_like(batch)
        for index, (first, last) in enumerate(group):
            window = [config['cls_id'], *ids[first:last], config['sep_id']]
            batch[index, :len(window)] = window
            mask[index, :len(window)] = 1
        logits = session.run([config['output']], {'input_ids': batch, 'attention_mask': mask})[0]
        if logits.shape != (len(group), len(config['labels'])) or not np.isfinite(logits).all():
            raise ValueError('Invalid classifier logits.')
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        ai = probabilities[:, config['labels'].index('ai')] / probabilities.sum(axis=1)
        by_range.update(zip(group, ai.tolist()))
    return [by_range[window] for window in ranges]


def analyze_document(args, model_dir, draft_bytes, model_name=None):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    config = json.loads((model_dir / "inference.json").read_text(encoding="utf-8"))
    threshold = config['threshold'] if args.mean_threshold is None else args.mean_threshold
    review_decision(0, [0], threshold, args.max_threshold, args.allowed_window_ratio)
    document = draft_bytes.decode("utf-8-sig")
    marker_counts = Counter(s_markers=0, r_markers=0, needs_evidence=0)
    rules = (marker_rules(marker_counts) if args.normalize_markers else []) + config["normalize"]
    body, origins = prepare_body(document, rules)
    tokenizer_path = model_dir / config["tokenizer"]
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    encoding = tokenizer.encode(body, add_special_tokens=False)
    ids = encoding.ids
    if not ids:
        raise ValueError('The draft body is empty.')

    width, context_width = configured_widths(config)
    stride = args.stride if args.stride is not None else max(1, int(width * (1 - (args.overlap_ratio if args.overlap_ratio is not None else .5))))
    baseline_ranges = token_ranges(len(ids), width, stride)
    alternate_stride = max(1, width // 2) if stride == width else width
    alternate_ranges = token_ranges(len(ids), width, alternate_stride) if args.stability else []
    context_ranges = token_ranges(len(ids), context_width, context_width) if context_width > width else []
    all_ranges = baseline_ranges + alternate_ranges + context_ranges
    model_path = model_dir / config["file"]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    scores = score_ranges(session, config, ids, all_ranges, np)
    alternate_end = len(baseline_ranges) + len(alternate_ranges)
    context_scores = scores[alternate_end:]
    alternate_scores = scores[len(baseline_ranges):alternate_end]
    scores = scores[:len(baseline_ranges)]
    raw_body, bibliography = split_body(document)
    provenance_path = model_dir / 'provenance.json'
    provenance = json.loads(provenance_path.read_text(encoding='utf-8')) if provenance_path.is_file() else None
    mean = float(np.mean(np.asarray(scores, dtype=np.float32)))
    report = {
        'model': {'name': model_name, 'directory': str(model_dir), 'provenance': provenance},
        "draft": str(args.draft),
        "draft_sha256": hashlib.sha256(draft_bytes).hexdigest(),
        "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "tokenizer_sha256": hashlib.sha256(tokenizer_path.read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256((model_dir / "inference.json").read_bytes()).hexdigest(),
        'scope': 'body_before_bibliography_heading' if bibliography['found'] else 'entire_input_no_bibliography_heading_found',
        "threshold": threshold,
        'threshold_policy': {
            'source': 'model_configuration' if args.mean_threshold is None else 'review_override',
            'configured_model_threshold': config['threshold'],
            'effective_review_threshold': threshold,
            'calibrated_on_target_corpus': False,
            'interpretation': 'A review-routing threshold, not an authorship probability cutoff.',
        },
        "tokens": len(ids),
        "windows": scores,
        "window_offsets": window_offsets(encoding.offsets, origins, width, baseline_ranges),
        "mean": mean,
        'mean_threshold_exceeded': mean >= threshold,
    }
    metrics = aggregate_scores(scores, baseline_ranges, len(ids), threshold)
    report.update(metrics)
    report["schema_version"] = 4
    report["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["window_token_counts"] = [end-start for start,end in baseline_ranges]
    report["first_window_score"] = scores[0]
    report["highest_window_score"] = max(scores)
    report['max_window_score'] = max(scores)
    report['flagged_window_ratio'] = metrics['windows_at_or_above_threshold'] / len(scores)
    report['windowing'] = {'width': width, 'stride': stride, 'overlap_ratio': 1-stride/width,
                           'tail_policy': 'anchor_full_window_to_document_end',
                           'overlap_note': 'The end-anchored final window may overlap even at stride=width.'}
    report['local_decision'] = review_decision(metrics['token_weighted_mean'], scores, threshold,
                                         args.max_threshold, args.allowed_window_ratio)
    report['weighted_threshold_exceeded'] = metrics['token_weighted_mean'] >= threshold
    report["calibration"] = {"status": "not_validated_for_document_aggregation",
                             'model_id': provenance['repository'] if provenance else config.get('model_id'),
                             "configured_long_texts": config.get("long_texts"),
                             "configured_max_windows": config.get("max_windows"),
                             "actual_policy": "all_windows",
                             "interpretation": "Scores and threshold labels are diagnostics, not probabilities of authorship."}
    report["analysis_coverage"] = {"input_characters": len(document),
                                   "body_characters_before_normalization": len(raw_body),
                                   "bibliography_and_following_characters_excluded": len(document)-len(raw_body),
                                   "normalized_characters": len(body),
                                   "evaluated_token_fraction": metrics["evaluated_tokens"]/len(ids),
                                   "partial_windows": sum(end-start < width for start,end in baseline_ranges),
                                   "minimum_window_tokens": min(end-start for start,end in baseline_ranges),
                                   'bibliography': bibliography,
                                   'content_policy': 'Body includes quotes, tables and code. Only a recognized bibliography heading and following content are excluded.',
                                   'minimum_context_tokens_policy': args.min_context_tokens,
                                   'minimum_reliable_length': None}
    report['marker_normalization'] = {
        'enabled': args.normalize_markers, **marker_counts,
        'policy': '[S…] become numeric references by first use; [R…] and [NEEDS_EVIDENCE:…] are removed. '
                  'Applied to model input only; leaks are reported by structural_style.'}
    report["style_metrics"] = style_metrics(raw_body)
    blocks = markdown_blocks(raw_body)
    prose = [clean_prose(block['text']) for block in blocks if block['kind'] == 'prose']
    report['style_metrics_prose'] = {**style_metrics('\n\n'.join(prose)),
                                     'scope': 'authored prose blocks only; tables, lists, headings, code, quotes and captions excluded'}
    report["high_score_spans"] = []
    sources = ['local'] * len(baseline_ranges) + ['alternate'] * len(alternate_ranges) + ['context'] * len(context_ranges)
    for source, score, offset in zip(sources, scores + alternate_scores + context_scores,
                                      window_offsets(encoding.offsets, origins, width, all_ranges)):
        if score >= threshold or score >= args.max_threshold:
            start, end = offset["markdown_start"], offset["markdown_end"]
            report["high_score_spans"].append({**offset, "score": score, 'source': source,
                "excerpt": document[start:end] if start is not None else None})
    report["offset_unit"] = "Python Unicode code points in UTF-8 decoded document, BOM removed; end exclusive"
    headings = list(re.finditer(r"^#{1,6}[ \t]+(.+?)\r?$", raw_body, re.MULTILINE))
    sections = [(0, headings[0].start() if headings else len(raw_body), "Preamble")]
    sections += [(h.start(), headings[i+1].start() if i+1 < len(headings) else len(raw_body), h.group(1))
                 for i,h in enumerate(headings)]
    token_positions = [origins[first][0] if first < len(origins) else None for first,last in encoding.offsets]
    report["section_scores"] = []
    token_sums, token_coverage = [0.0]*len(ids), [0]*len(ids)
    for score, (start, end) in zip(scores, baseline_ranges):
        for index in range(start, end):
            token_sums[index] += score
            token_coverage[index] += 1
    for first,last,title in sections:
        indices = [i for i,pos in enumerate(token_positions) if pos is not None and first <= pos < last]
        if indices:
            report["section_scores"].append({"title": title, "tokens": len(indices),
                "markdown_start": first, "markdown_end": last,
                "score": statistics.mean(token_sums[i]/token_coverage[i] for i in indices),
                "method": "Projection of containing window scores, not independent section inference"})
    report['paragraph_scores'] = []
    if args.paragraph_scores:
        targets = paragraph_ranges(blocks, token_positions, width)
        flat = [window for target in targets for window in target['ranges']]
        flat_scores = iter(score_ranges(session, config, ids, flat, np) if flat else [])
        for target in targets:
            block = target['block']
            values = [next(flat_scores) for _ in target['ranges']]
            report['paragraph_scores'].append({
                'block_index': block['index'], 'section': block['section'],
                'markdown_start': block['start'], 'markdown_end': block['end'],
                'tokens': target['token_end'] - target['token_start'],
                'scored_tokens': sum(end - start for start, end in target['ranges']),
                'context_block_index': target['context_block_index'],
                'score': statistics.mean(values), 'excerpt': block['text'][:160]})
    report['paragraph_scores_method'] = ('Independent inference on each prose paragraph preceded by the neighbouring '
                                         'block as context, up to the local window width; long paragraphs are averaged '
                                         'over full windows.')
    report["segmentation_stability"] = {"status": "not_requested"}
    alternate_decision, delta = None, 0
    if args.stability:
        alternate = aggregate_scores(alternate_scores, alternate_ranges, len(ids), threshold)
        delta = alternate["token_weighted_mean"]-metrics["token_weighted_mean"]
        alternate_decision = review_decision(alternate['token_weighted_mean'], alternate_scores,
                                             threshold, args.max_threshold, args.allowed_window_ratio)
        report["segmentation_stability"] = {'status': 'measured' if alternate_ranges != baseline_ranges else 'same_windows', "stride": alternate_stride,
            'decision': alternate_decision,
            'policy_label_changed': alternate_decision['label'] != report['local_decision']['label'],
            "windows": alternate_scores, "token_ranges": alternate_ranges,
            'window_offsets': window_offsets(encoding.offsets, origins, width, alternate_ranges),
            "token_weighted_mean": alternate["token_weighted_mean"], "score_delta": delta,
            "label_changed": (alternate["token_weighted_mean"] >= threshold) != (metrics["token_weighted_mean"] >= threshold),
            'score_shift_tolerance': args.stability_tolerance,
            "interpretation": "Sensitivity to segmentation, not a confidence interval"}
    report['decision'] = finalize_decision(report['local_decision'], alternate_decision, delta,
                                           args.stability_tolerance, len(ids) < args.min_context_tokens)
    report['context_analysis'] = {'status': 'same_as_local_width', 'width': context_width}
    if context_ranges:
        context_metrics = aggregate_scores(context_scores, context_ranges, len(ids), threshold)
        context_decision = review_decision(context_metrics['token_weighted_mean'], context_scores,
                                           threshold, args.max_threshold, args.allowed_window_ratio)
        report['context_analysis'] = {'status': 'measured', 'width': context_width,
            'windows': context_scores, 'token_ranges': context_ranges, **context_metrics,
            'window_offsets': window_offsets(encoding.offsets, origins, context_width, context_ranges),
            'decision': context_decision,
            'local_policy_disagrees': context_decision['requires_review'] != report['local_decision']['requires_review'],
            'interpretation': 'Large contexts scored separately; not averaged with local scores.'}
        if context_decision['requires_review']:
            report['decision']['reasons'].append('context_threshold')
            if report['decision']['label'] == 'threshold_not_exceeded':
                report['decision'] = finalize_decision({**report['decision'], 'label': 'requires_review', 'requires_review': True})
    report['label'] = report['decision']['label']
    return report


def argument_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--quiet', action='store_true', help='Write the JSON report without echoing it to stdout.')
    parser.add_argument('--model', choices=MODEL_REPOSITORIES, default='mini-frida')
    parser.add_argument('--model-dir', type=Path, help='Override the primary model directory.')
    parser.add_argument('--compare-model', action='append', choices=MODEL_REPOSITORIES, default=[])
    parser.add_argument('--compare-model-dir', action='append', type=Path, default=[])
    parser.add_argument('--deps-dir', type=Path, help='Optional directory containing numpy, tokenizers and onnxruntime.')
    parser.add_argument('--stability', action=argparse.BooleanOptionalAction, default=True,
                        help='Compare window grids (on by default).')
    parser.add_argument('--stability-tolerance', type=float, default=.2,
                        help='Absolute mean score shift triggering unstable; an operational policy, not a confidence interval.')
    parser.add_argument('--min-context-tokens', type=int, default=128,
                        help='Operational short-input guard, not a validated minimum reliable length.')
    window_group = parser.add_mutually_exclusive_group()
    window_group.add_argument('--stride', type=int, help='Local window step; default: half the width.')
    window_group.add_argument('--overlap-ratio', type=float, help='Overlap in [0, 1); default: 0.5.')
    threshold_group = parser.add_mutually_exclusive_group()
    threshold_group.add_argument('--mean-threshold', type=float,
                                 help='Mean/window review threshold; default: 0.15 (sensitive, not calibrated).')
    threshold_group.add_argument('--use-model-threshold', dest='mean_threshold', action='store_const', const=None,
                                 help='Use each model configuration threshold instead of the sensitive review default.')
    parser.set_defaults(mean_threshold=.15)
    parser.add_argument('--max-threshold', type=float, default=.75)
    parser.add_argument('--allowed-window-ratio', type=float, default=0)
    parser.add_argument('--normalize-markers', action=argparse.BooleanOptionalAction, default=True,
                        help='Turn [S…] into numeric references and drop [R…] before scoring (on by default).')
    parser.add_argument('--paragraph-scores', action=argparse.BooleanOptionalAction, default=True,
                        help='Score each prose paragraph with its neighbouring block as context (on by default).')
    parser.add_argument('--structural', action=argparse.BooleanOptionalAction, default=True,
                        help='Add structural prose metrics and auto-generated style findings (on by default).')
    return parser


def paragraph_ranking(reports, structural, high_threshold):
    """Rank prose paragraphs by agreement of model peaks and structural findings."""
    names = [report['model'].get('name') or Path(report['model'].get('directory', 'model')).name
             for report in reports]
    scores = {}
    for name, report in zip(names, reports):
        for item in report.get('paragraph_scores', []):
            scores.setdefault(item['markdown_start'], {})[name] = item['score']
    codes = {item['markdown_start']: item['codes'] for item in structural['paragraphs']} if structural else {}
    sections = {item['markdown_start']: item['section'] for item in structural['paragraphs']} if structural else {}
    for report in reports:
        for item in report.get('paragraph_scores', []):
            sections.setdefault(item['markdown_start'], item['section'])
    ranking = []
    for start in set(scores) | set(codes):
        model_scores = scores.get(start, {})
        high = sorted(name for name, score in model_scores.items() if score >= high_threshold)
        found = sorted(set(codes.get(start, [])))
        if not high and not found:
            continue
        both = len(high) == len(names) and len(names) > 1
        tier = 'A' if both and found else 'B' if both or (high and found) else 'C'
        ranking.append({'markdown_start': start, 'section': sections.get(start), 'tier': tier,
                        'model_scores': model_scores, 'models_at_or_above_high_threshold': high,
                        'structural_codes': found})
    ranking.sort(key=lambda item: (item['tier'], -len(item['models_at_or_above_high_threshold']),
                                   -len(item['structural_codes']), -max(item['model_scores'].values(), default=0)))
    return {'high_threshold': high_threshold, 'models': names, 'paragraphs': ranking,
            'policy': 'Edit tier A first, then B. At most two editing iterations per paragraph; '
                      'then hand the open questions to the author.',
            'interpretation': 'Editing priority, not an authorship verdict.'}


def run_analysis(args):
    if args.draft.resolve() == args.output.resolve():
        raise ValueError('The report must have a different path from the draft.')
    if args.overlap_ratio is not None and (not math.isfinite(args.overlap_ratio) or not 0 <= args.overlap_ratio < 1):
        raise ValueError('Overlap ratio must be in [0, 1).')
    if not math.isfinite(args.stability_tolerance) or not 0 < args.stability_tolerance <= 1:
        raise ValueError('Stability tolerance must be in (0, 1].')
    if args.min_context_tokens <= 0:
        raise ValueError('Minimum context must be positive.')
    primary = resolve_model_dir(args.model, args.model_dir)
    models = [(None if args.model_dir else args.model, primary)]
    models += [(name, resolve_model_dir(name)) for name in args.compare_model]
    models += [(None, path) for path in args.compare_model_dir]
    if len({path.resolve() for _, path in models}) != len(models):
        raise ValueError('Each compared model directory must be distinct.')
    for _, path in models:
        if not (path / 'inference.json').is_file():
            raise ValueError(f'Local detector missing: {path}. Run tools/install_ai_detector.py or pass --model-dir.')
    # Preserve the existing standalone installation; regular site-packages also work.
    dependencies = [args.deps_dir, primary / 'deps', resolve_model_dir('mini-frida') / 'deps', legacy_model_dir() / 'deps']
    for path in reversed([p for p in dependencies if p is not None and p.is_dir()]):
        sys.path.insert(0, str(path))
    os.environ.setdefault('ORT_DISABLE_TELEMETRY', '1')
    draft_bytes = args.draft.read_bytes()
    reports = [analyze_document(args, path, draft_bytes, name) for name, path in models]
    report = reports[0]
    if len(reports) > 1:
        comparison = compare_decisions(reports)
        report['primary_decision'] = report['decision']
        report['comparison'] = {**comparison, 'primary_model': report['model'], 'models': reports[1:]}
        if comparison['status'] == 'disagreement':
            report['decision'] = {**report['decision'], 'label': 'model_disagreement', 'requires_review': True,
                                  'reasons': [*report['decision']['reasons'], 'model_disagreement'],
                                  'summary': 'Модели расходятся; требуется проверка. Авторство не установлено.'}
            report['label'] = report['decision']['label']
    if args.structural:
        body, _ = split_body(draft_bytes.decode('utf-8-sig'))
        report['structural_style'] = structural_report(body)
        report['paragraph_ranking'] = paragraph_ranking(reports, report['structural_style'], args.max_threshold)
    return report


def main():
    parser = argument_parser()
    args = parser.parse_args()
    try:
        report = run_analysis(args)
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))
    result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result, encoding="utf-8")
    if not args.quiet:
        print(result, end="")


if __name__ == "__main__":
    main()
