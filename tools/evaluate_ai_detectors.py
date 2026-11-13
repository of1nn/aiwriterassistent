"""Compare local detectors on a JSONL manifest with explicitly known provenance."""

import json
from pathlib import Path

if __package__:
    from .check_ai_detector import argument_parser, run_analysis
else:
    from check_ai_detector import argument_parser, run_analysis


def load_manifest(path):
    samples, seen = [], set()
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        sample = json.loads(line)
        if not isinstance(sample.get('id'), str) or not sample['id'] or sample['id'] in seen:
            raise ValueError(f'Line {number}: require a unique nonempty id.')
        if sample.get('label') not in ('human', 'ai', 'mixed', 'unknown'):
            raise ValueError(f'Line {number}: label must be human, ai, mixed or unknown.')
        if sample['label'] != 'unknown' and not sample.get('provenance'):
            raise ValueError(f'Line {number}: known labels require provenance, not another detector score.')
        candidate = Path(sample['path'])
        sample['path'] = (candidate if candidate.is_absolute() else path.parent / candidate).resolve()
        if not sample['path'].is_file():
            raise ValueError(f'Line {number}: input file does not exist: {sample["path"]}')
        seen.add(sample['id'])
        samples.append(sample)
    if not samples:
        raise ValueError('The manifest is empty.')
    return samples


def model_result(report, primary=False):
    decision = report.get('primary_decision', report['decision']) if primary else report['decision']
    return {
        'model': report['model'], 'model_sha256': report['model_sha256'],
        'config_sha256': report['config_sha256'], 'tokenizer_sha256': report['tokenizer_sha256'],
        'decision': decision, 'local_decision': report['local_decision'],
        'mean': report['token_weighted_mean'], 'peak': report['max_window_score'],
        'context': report['context_analysis'],
        'segmentation_status': report['segmentation_stability']['status'],
        'segmentation_delta': report['segmentation_stability'].get('score_delta'),
    }


def summarize(samples):
    models = {}
    for sample in samples:
        for result in sample['models']:
            # A custom local model need not have a registry name.
            key = result['model']['directory']
            summary = models.setdefault(key, {'model': result['model'], 'counts': {}})
            label = sample['label']
            counts = summary['counts'].setdefault(label, {'total': 0, 'review': 0, 'unstable': 0, 'insufficient_context': 0})
            counts['total'] += 1
            counts['review'] += int(result['decision']['requires_review'])
            counts['unstable'] += int(result['decision']['label'] == 'unstable')
            counts['insufficient_context'] += int(result['decision']['label'] == 'insufficient_context')
    for summary in models.values():
        summary['rates'] = {}
        for label in ('human', 'ai', 'mixed'):
            counts = summary['counts'].get(label)
            summary['rates'][label + '_review_fraction'] = counts['review'] / counts['total'] if counts else None
        ai = summary['counts'].get('ai')
        summary['rates']['ai_not_flagged_fraction'] = (ai['total'] - ai['review']) / ai['total'] if ai else None
    return list(models.values())


def main():
    parser = argument_parser()
    parser.description = __doc__ + ' The positional argument is the manifest, not a draft.'
    args = parser.parse_args()
    manifest = args.draft.resolve()
    try:
        if manifest == args.output.resolve():
            raise ValueError('The output must not overwrite the manifest.')
        samples = load_manifest(manifest)
        if any(sample['path'] == args.output.resolve() for sample in samples):
            raise ValueError('The output must not overwrite any sample.')
        results = []
        for sample in samples:
            args.draft = sample['path']
            report = run_analysis(args)
            results.append({
                'id': sample['id'], 'path': str(sample['path']), 'label': sample['label'],
                'provenance': sample.get('provenance'), 'draft_sha256': report['draft_sha256'],
                'models': [model_result(report, primary=True)] + [model_result(other) for other in report.get('comparison', {}).get('models', [])],
            })
        result = {'schema_version': 1, 'manifest': str(manifest),
                  'interpretation': 'Review-routing rates, not authorship accuracy. Unknown samples are excluded from rates. Mixed samples are reported separately. Small samples do not validate rare-error rates.',
                  'summaries': summarize(results), 'samples': results}
        output = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding='utf-8')
    except (ValueError, OSError, ImportError, KeyError) as exc:
        parser.error(str(exc))
    if not args.quiet:
        print(output, end='')


if __name__ == '__main__':
    main()
