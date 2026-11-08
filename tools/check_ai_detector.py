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
    if width <= 0 or not 0 < stride <= width:
        raise ValueError('Require 0 < stride <= window width.')
    result = []
    for start in range(0, count, stride):
        result.append((start, min(start + width, count)))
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
            'label': 'requires_review' if reasons else 'within_policy',
            'reasons': reasons, 'mean_threshold': mean_threshold,
            'max_threshold': max_threshold, 'allowed_window_ratio': allowed_ratio,
            'ratio_comparison': 'strictly_greater',
            'mean_metric': 'token_weighted_mean',
            'interpretation': 'Configured review policy, not a calibrated authorship verdict'}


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


def prepare_body(document, rules):
    body = re.split(
        r"^#{1,6}[ \t]+Список литературы[ \t]*\r?$",
        document,
        maxsplit=1,
        flags=re.MULTILINE,
    )[0]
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
            replacement = match.expand(rule["replacement"])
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--stability", action="store_true", help="Compare with non-overlapping windows (or half-step when main stride equals width).")
    window_group = parser.add_mutually_exclusive_group()
    window_group.add_argument('--stride', type=int, help='Window step in tokens; default: half the width.')
    window_group.add_argument('--overlap-ratio', type=float, help='Overlap in [0, 1); default: 0.5.')
    parser.add_argument('--mean-threshold', type=float, help='Mean and window flag threshold; default: model configuration.')
    parser.add_argument('--max-threshold', type=float, default=.75)
    parser.add_argument('--allowed-window-ratio', type=float, default=0,
                        help='Maximum allowed flagged window fraction, inclusive (default: 0).')
    args = parser.parse_args()
    model_dir = args.model_dir
    if model_dir is None:
        configured = os.environ.get("THESIS_AI_DETECTOR_DIR")
        if configured:
            model_dir = Path(configured)
        elif os.name == "nt":
            model_dir = Path.home() / "AppData" / "Local" / "Temp" / "codex-ru-detector"
    if model_dir is None or not (model_dir / "inference.json").is_file():
        parser.error("Local detector missing. Set THESIS_AI_DETECTOR_DIR or pass --model-dir.")
    if args.draft.resolve() == args.output.resolve():
        parser.error("The report must have a different path from the draft.")

    sys.path.insert(0, str(model_dir / "deps"))
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    config = json.loads((model_dir / "inference.json").read_text(encoding="utf-8"))
    threshold = config['threshold'] if args.mean_threshold is None else args.mean_threshold
    try:
        review_decision(0, [0], threshold, args.max_threshold, args.allowed_window_ratio)
    except ValueError as exc:
        parser.error(str(exc))
    draft_bytes = args.draft.read_bytes()
    document = draft_bytes.decode("utf-8-sig")
    body, origins = prepare_body(document, config["normalize"])
    tokenizer_path = model_dir / config["tokenizer"]
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    encoding = tokenizer.encode(body, add_special_tokens=False)
    ids = encoding.ids
    if not ids:
        parser.error("The draft body is empty.")

    width = config.get("read_length", config["max_length"]) - 2
    if width <= 0 or width + 2 > config["max_length"]:
        parser.error("Invalid configured window length.")
    if args.overlap_ratio is not None and (not math.isfinite(args.overlap_ratio) or not 0 <= args.overlap_ratio < 1):
        parser.error('Overlap ratio must be in [0, 1).')
    stride = args.stride if args.stride is not None else max(1, int(width * (1 - (args.overlap_ratio if args.overlap_ratio is not None else .5))))
    try:
        baseline_ranges = token_ranges(len(ids), width, stride)
    except ValueError as exc:
        parser.error(str(exc))
    alternate_stride = max(1, width // 2) if stride == width else width
    alternate_ranges = token_ranges(len(ids), width, alternate_stride) if args.stability else []
    all_ranges = baseline_ranges + alternate_ranges
    windows = [
        [config["cls_id"], *ids[first:last], config["sep_id"]]
        for first, last in all_ranges
    ]
    model_path = model_dir / config["file"]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    scores = []
    for start in range(0, len(windows), 8):
        group = windows[start : start + 8]
        batch = np.full((len(group), max(map(len, group))), config["pad_id"], dtype=np.int64)
        mask = np.zeros_like(batch)
        for i, window in enumerate(group):
            batch[i, : len(window)] = window
            mask[i, : len(window)] = 1
        logits = session.run([config["output"]], {"input_ids": batch, "attention_mask": mask})[0]
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        ai = probabilities[:, config["labels"].index("ai")] / probabilities.sum(axis=1)
        scores.extend(ai.tolist())

    alternate_scores = scores[len(baseline_ranges):]
    scores = scores[:len(baseline_ranges)]
    mean = float(np.mean(np.asarray(scores, dtype=np.float32)))
    report = {
        "draft": str(args.draft),
        "draft_sha256": hashlib.sha256(draft_bytes).hexdigest(),
        "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "tokenizer_sha256": hashlib.sha256(tokenizer_path.read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256((model_dir / "inference.json").read_bytes()).hexdigest(),
        "scope": "all token windows, excluding the bibliography",
        "threshold": threshold,
        "tokens": len(ids),
        "windows": scores,
        "window_offsets": window_offsets(encoding.offsets, origins, width, baseline_ranges),
        "mean": mean,
        "label_at_mean_threshold": "ai" if mean >= threshold else "human",
    }
    metrics = aggregate_scores(scores, baseline_ranges, len(ids), threshold)
    report.update(metrics)
    report["schema_version"] = 2
    report["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["window_token_counts"] = [end-start for start,end in baseline_ranges]
    report["first_window_score"] = scores[0]
    report["highest_window_score"] = max(scores)
    report['max_window_score'] = max(scores)
    report['flagged_window_ratio'] = metrics['windows_at_or_above_threshold'] / len(scores)
    report['windowing'] = {'width': width, 'stride': stride, 'overlap_ratio': 1-stride/width}
    report['decision'] = review_decision(metrics['token_weighted_mean'], scores, threshold,
                                         args.max_threshold, args.allowed_window_ratio)
    report['label'] = report['decision']['label']
    report["label_at_weighted_threshold"] = "ai" if metrics["token_weighted_mean"] >= threshold else "human"
    report["calibration"] = {"status": "not_validated_for_document_aggregation",
                             "model_id": config.get("model_id"),
                             "configured_long_texts": config.get("long_texts"),
                             "configured_max_windows": config.get("max_windows"),
                             "actual_policy": "all_windows",
                             "interpretation": "Scores and threshold labels are diagnostics, not probabilities of authorship."}
    raw_body = re.split(r"^#{1,6}[ \t]+Список литературы[ \t]*\r?$", document,
                        maxsplit=1, flags=re.MULTILINE)[0]
    report["analysis_coverage"] = {"input_characters": len(document),
                                   "body_characters_before_normalization": len(raw_body),
                                   "bibliography_and_following_characters_excluded": len(document)-len(raw_body),
                                   "normalized_characters": len(body),
                                   "evaluated_token_fraction": metrics["evaluated_tokens"]/len(ids),
                                   "partial_windows": sum(end-start < width for start,end in baseline_ranges),
                                   "minimum_window_tokens": min(end-start for start,end in baseline_ranges),
                                   "content_policy": "All body content including quotes, tables and code; bibliography and following content excluded.",
                                   "minimum_reliable_length": None}
    report["style_metrics"] = style_metrics(raw_body)
    report["high_score_spans"] = []
    for score, offset in zip(scores, report["window_offsets"]):
        if score >= threshold or score >= args.max_threshold:
            start, end = offset["markdown_start"], offset["markdown_end"]
            report["high_score_spans"].append({**offset, "score": score,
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
    report["segmentation_stability"] = {"status": "not_requested"}
    if args.stability:
        alternate = aggregate_scores(alternate_scores, alternate_ranges, len(ids), threshold)
        delta = alternate["token_weighted_mean"]-metrics["token_weighted_mean"]
        alternate_decision = review_decision(alternate['token_weighted_mean'], alternate_scores,
                                             threshold, args.max_threshold, args.allowed_window_ratio)
        report["segmentation_stability"] = {"status": "measured", "stride": alternate_stride,
            'decision': alternate_decision,
            'policy_label_changed': alternate_decision['label'] != report['label'],
            "windows": alternate_scores, "token_ranges": alternate_ranges,
            "token_weighted_mean": alternate["token_weighted_mean"], "score_delta": delta,
            "label_changed": (alternate["token_weighted_mean"] >= threshold) != (metrics["token_weighted_mean"] >= threshold),
            "interpretation": "Sensitivity to segmentation, not a confidence interval"}
    result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
