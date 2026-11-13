"""Explicitly download a pinned ONNX detector; never execute model repository code."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

if __package__:
    from .ai_detector_models import MODEL_REPOSITORIES, MODEL_ROOT
else:
    from ai_detector_models import MODEL_REPOSITORIES, MODEL_ROOT


def fetch(url):
    return urlopen(Request(url, headers={'User-Agent': 'thesis-detector-installer/1'}), timeout=120)


def file_digest(path, git_blob=False):
    digest = hashlib.sha1() if git_blob else hashlib.sha256()
    if git_blob:
        digest.update(f'blob {path.stat().st_size}\0'.encode())
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def expected_digest(entry):
    lfs = entry.get('lfs')
    if lfs:
        return lfs['sha256'], False
    return entry['blobId'], True


def install(name, destination, revision='main'):
    repo = MODEL_REPOSITORIES[name]
    with fetch(f'https://huggingface.co/api/models/{repo}/revision/{quote(revision, safe="")}?blobs=true') as response:
        info = json.load(response)
    commit = info['sha']
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('The model registry did not return a pinned commit.')
    files = {entry['rfilename']: entry for entry in info['siblings']}
    selected = ['inference.json', 'tokenizer.json', 'model.onnx']
    selected += [name for name in files if re.fullmatch(r'model\.onnx\.[\w.-]+', name)]
    selected += [name for name in ('README.md', 'LICENSE') if name in files]
    if any(name not in files for name in selected):
        raise ValueError('The repository is missing required inference files.')
    destination.mkdir(parents=True, exist_ok=True)
    provenance_path = destination / 'provenance.json'
    if provenance_path.exists():
        previous = json.loads(provenance_path.read_text(encoding='utf-8'))
        if previous['revision'] != commit or previous['repository'] != repo:
            raise ValueError('A different revision is installed here; use a new --output directory.')
    digests = {}
    for name in selected:
        path = destination / name
        expected, git_blob = expected_digest(files[name])
        if not path.is_file() or file_digest(path, git_blob) != expected:
            partial = path.with_name(path.name + '.part')
            print(f'Downloading {repo}@{commit[:12]}/{name}', flush=True)
            with fetch(f'https://huggingface.co/{repo}/resolve/{commit}/{name}') as response, partial.open('wb') as stream:
                for chunk in iter(lambda: response.read(1024 * 1024), b''):
                    stream.write(chunk)
            if file_digest(partial, git_blob) != expected:
                raise ValueError(f'Integrity check failed: {name}')
            partial.replace(path)
        digests[name] = file_digest(path)
    provenance = {'repository': repo, 'revision': commit, 'files_sha256': digests}
    provenance_path.write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, choices=MODEL_REPOSITORIES)
    parser.add_argument('--revision', default='main', help='Resolved to a commit before any file download.')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    destination = args.output or MODEL_ROOT / args.model
    result = install(args.model, destination, args.revision)
    print(json.dumps({'directory': str(destination), **result}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
