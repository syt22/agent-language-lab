import hashlib,json,os,tempfile
from pathlib import Path
import yaml

def sha256_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def write_json(path,obj):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True); data=json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.'+p.name+'.')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def load_config(path):
    p=Path(path).resolve(); c=yaml.safe_load(p.read_text()) or {}
    c['_config_path']=str(p); c['_config_sha256']=sha256_file(p)
    c.setdefault('analysis',{}); c.setdefault('provider',{})
    return c

def load_json(path): return json.loads(Path(path).read_text(encoding='utf-8'))

def read_key(provider):
    required=('name','base_url','api_mode','model','api_key_file')
    missing=[k for k in required if not str(provider.get(k,'')).strip()]
    if missing: raise ValueError('provider configuration incomplete: '+', '.join(missing))
    p=Path(provider['api_key_file']).expanduser()
    if not p.is_file(): raise ValueError('configured API key file is missing')
    if os.name!='nt' and p.stat().st_mode&0o077: raise ValueError('API key file permissions must be 600')
    key=p.read_text().strip()
    if not key: raise ValueError('configured API key file is empty')
    return key
