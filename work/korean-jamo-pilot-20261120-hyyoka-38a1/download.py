"""Fetch pinned artifacts for the isolated Korean CTC crop experiment."""
import hashlib
import json
from pathlib import Path
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
REVISION = '9c00dc1ccac66c7486406bbd8ab89a92d38966f7'
REPO = 'hyyoka/wav2vec2-xlsr-korean-senior'
TARGET = ROOT / 'work' / 'models' / 'korean-jamo-ctc' / REVISION
assert TARGET.resolve() == TARGET.absolute() and TARGET.resolve().is_relative_to(ROOT / 'work')
TARGET.mkdir(parents=True, exist_ok=True)

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(8 * 1024 * 1024): h.update(block)
    return h.hexdigest()

api_url = 'https://huggingface.co/api/models/' + REPO + '/revision/' + REVISION + '?blobs=true'
with urllib.request.urlopen(api_url, timeout=30) as stream: metadata = json.load(stream)
assert metadata['sha'] == REVISION
assert metadata['cardData']['license'] == 'apache-2.0'
files = ['README.md', 'config.json', 'vocab.json', 'tokenizer_config.json',
         'special_tokens_map.json', 'added_tokens.json', 'preprocessor_config.json', 'pytorch_model.bin']
specs = {item['rfilename']: item for item in metadata['siblings']}
manifest = {'repository': REPO, 'revision': REVISION, 'api_url': api_url,
            'license': metadata['cardData']['license'], 'purpose': 'WORK_ONLY_EXACT_KOREAN_CROP_EXPERIMENT',
            'remote_python_executed': False, 'files': []}
for name in files:
    spec = specs[name]
    expected_size = spec['size']
    expected_hash = spec.get('lfs', {}).get('sha256')
    path = TARGET / name
    assert path.resolve().is_relative_to(TARGET.resolve())
    if not path.exists():
        temporary = path.with_name(name + '.partial')
        last_report = 0.
        failures = 0
        while not temporary.exists() or temporary.stat().st_size < expected_size:
            offset = temporary.stat().st_size if temporary.exists() else 0
            headers = {'Range': f'bytes={offset}-'} if offset else {}
            request = urllib.request.Request('https://huggingface.co/' + REPO + '/resolve/' + REVISION + '/' + name, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=35) as stream:
                    if offset: assert stream.status == 206, 'Resume must honor Range; partial preserved.'
                    with temporary.open('ab' if offset else 'xb') as output:
                        while block := stream.read(1024 * 1024):
                            output.write(block)
                            if time.monotonic() - last_report > 15:
                                output.flush()
                                print(json.dumps({'file': name, 'received': output.tell(), 'expected': expected_size}), flush=True)
                                last_report = time.monotonic()
                failures = 0
            except Exception as error:
                failures += 1
                print(json.dumps({'file': name, 'retry': failures, 'error': str(error)}), flush=True)
                if failures >= 5: raise
                time.sleep(2)
        assert temporary.stat().st_size == expected_size
        if expected_hash: assert digest(temporary) == expected_hash
        temporary.rename(path)
    assert path.stat().st_size == expected_size
    actual_hash = digest(path)
    if expected_hash: assert actual_hash == expected_hash
    manifest['files'].append({'name': name, 'bytes': expected_size, 'sha256': actual_hash, 'hub_lfs_sha256': expected_hash})
    print(json.dumps({'verified': name, 'bytes': expected_size, 'sha256': actual_hash}), flush=True)
with (TARGET / 'download-manifest.json').open('x', encoding='utf-8') as stream: json.dump(manifest, stream, indent=2)
print(json.dumps({'status': 'COMPLETE', 'target': str(TARGET)}), flush=True)
