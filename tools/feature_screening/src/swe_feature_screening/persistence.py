import json, os, tempfile, hashlib
from pathlib import Path

def write_json(path,value):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
    fd,tmp=tempfile.mkstemp(prefix='.'+p.name+'.',dir=p.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def write_text(path,text):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.'+p.name+'.',dir=p.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def task_dir(run_dir,instance_id):
    # Dataset identifiers are treated as data and cannot escape the task root.
    safe=''.join(c if c.isalnum() or c in '._-' else '_' for c in instance_id)
    return Path(run_dir)/'tasks'/safe
