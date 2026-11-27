"""Download an explicitly pinned research model without executing repository code."""
from pathlib import Path
from hashlib import sha256
import urllib.request, json, os, time
ROOT=Path(__file__).resolve().parents[2]
TARGET=ROOT/'work/models/echora-mms-300m/701595f1be1125cce835d4e32fd432358ea8ed9f'
MODEL='hcX02/echora-mms-300m-multilingual-lyrics-forced-aligner'
REV='701595f1be1125cce835d4e32fd432358ea8ed9f'
assert TARGET.resolve()==TARGET.absolute() and TARGET.is_relative_to(ROOT/'work/models')
api=f'https://huggingface.co/api/models/{MODEL}/revision/{REV}?blobs=true'
metadata=json.load(urllib.request.urlopen(api,timeout=30))
assert metadata['sha']==REV
names=['README.md','config.json','processor_config.json','tokenizer_config.json','vocab.json','added_tokens.json','model.safetensors']
records={}
for name in names:
    info=next(item for item in metadata['siblings'] if item['rfilename']==name)
    expected_size=info['size']
    expected_hash=info.get('lfs',{}).get('sha256')
    destination=TARGET/name
    scratch=TARGET/(name+'.partial')
    assert not destination.exists() and not scratch.exists()
    digest=sha256()
    size=0
    mark=0
    url=f'https://huggingface.co/{MODEL}/resolve/{REV}/{name}?download=true'
    print('START '+name,flush=True)
    with urllib.request.urlopen(url,timeout=60) as response, scratch.open('xb') as output:
        while True:
            chunk=response.read(8*1024*1024)
            if not chunk: break
            output.write(chunk);digest.update(chunk);size+=len(chunk)
            if size-mark>=128*1024*1024:
                print(f'{name} {size//(1024*1024)} MB',flush=True);mark=size
        output.flush();os.fsync(output.fileno())
    assert size==expected_size,(name,size,expected_size)
    measured_hash=digest.hexdigest()
    if expected_hash: assert measured_hash==expected_hash
    scratch.rename(destination)
    records[name]={'size':size,'sha256':measured_hash,'lfs_expected_sha256':expected_hash,'url':url}
    print('DONE '+name+' '+str(size)+' '+measured_hash,flush=True)
with (TARGET/'download-manifest.json').open('x',encoding='utf-8') as stream:
    json.dump({'model_id':MODEL,'revision':REV,'files':records,'remote_code_executed':False},stream,indent=2)
print('COMPLETE '+str(TARGET),flush=True)

