"""Download model artifacts only, using the existing Hugging Face cache."""
import argparse
import json
from pathlib import Path

PATTERNS = ['*.json', '*.safetensors', '*.model', '*.txt', '*.jinja', '*.tiktoken', '*.vocab', '*.merges']


def complete_snapshot(path):
    path = Path(path)
    if not (path/'config.json').is_file() or not (path/'tokenizer_config.json').is_file():
        return False
    if not any((path/name).is_file() for name in ('tokenizer.json', 'tokenizer.model', 'tekken.json', 'vocab.json')):
        return False
    index = path/'model.safetensors.index.json'
    if index.is_file():
        try:
            files = set(json.loads(index.read_text())['weight_map'].values())
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return bool(files) and all((path/name).is_file() for name in files)
    return (path/'model.safetensors').is_file()


def main():
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('repo')
    args = p.parse_args()
    try:
        local = snapshot_download(args.repo, local_files_only=True)
    except LocalEntryNotFoundError:
        local = None
    if local and complete_snapshot(local):
        print('Cached:', local)
        return 0
    path = snapshot_download(args.repo, allow_patterns=PATTERNS)
    if not complete_snapshot(path):
        raise RuntimeError('Model snapshot lacks expected weights or tokenizer: '+path)
    print('Ready:', path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
