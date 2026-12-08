from pathlib import Path
import hashlib, json, os
import yaml

def sha256_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def load_config(path):
    p=Path(path).resolve()
    cfg=yaml.safe_load(p.read_text(encoding='utf-8')) or {}
    for key in ('input_file','runs_dir'):
        if key in cfg: cfg[key]=str(Path(cfg[key]).expanduser())
    cfg['_config_path']=str(p); cfg['_config_sha256']=sha256_file(p)
    cfg.setdefault('provider',{}); cfg.setdefault('execution',{}); cfg.setdefault('context',{})
    return cfg

def read_api_key(provider):
    path=Path(provider.get('api_key_file','')).expanduser()
    if not path.is_file(): raise ValueError('API key file is missing')
    if os.name!='nt' and path.stat().st_mode & 0o077:
        raise ValueError('API key file permissions must be 600')
    key=path.read_text(encoding='utf-8').strip()
    if not key: raise ValueError('API key file is empty')
    return key
