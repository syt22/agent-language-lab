import ast, hashlib, json
from pathlib import Path
import pyarrow.parquet as pq

REQUIRED=['instance_id','repo','base_commit','created_at','problem_statement','hints_text','patch','test_patch','FAIL_TO_PASS','PASS_TO_PASS']
OPTIONAL=['image','eval_script','log_parser','eval_type']
EXPECTED_SHA256='92abca7cb527b41a9f66d03a26ce441ff7319e3a49f985998fd56be4bb9b08b2'

def parse_list(value):
    if value is None: return []
    if isinstance(value,list): return value
    if isinstance(value,str):
        s=value.strip()
        if not s: return []
        try:
            x=json.loads(s)
        except json.JSONDecodeError:
            try: x=ast.literal_eval(s)
            except (ValueError,SyntaxError): return [value]
        return x if isinstance(x,list) else [x]
    return list(value) if isinstance(value,tuple) else [value]

def read_dataset(path):
    table=pq.read_table(path)
    return table.to_pylist()

def inspect(path, expected_sha256=None, raw_source_path=None):
    p=Path(path); digest=hashlib.sha256(p.read_bytes()).hexdigest()
    raw_digest=hashlib.sha256(Path(raw_source_path).read_bytes()).hexdigest() if raw_source_path and Path(raw_source_path).is_file() else None
    rows=read_dataset(p); ids=[r.get('instance_id') for r in rows]
    missing=sorted({k for r in rows for k in REQUIRED if k not in r})
    nulls={k:sum(r.get(k) is None for r in rows) for k in REQUIRED}
    sizes={k:max((len(str(r.get(k) or '')) for r in rows),default=0) for k in ['problem_statement','hints_text','patch','test_patch']}
    return {'path':str(p),'sha256':digest,'expected_sha256':expected_sha256,'raw_source_path':raw_source_path,'raw_source_sha256':raw_digest,'raw_source_sha256_matches':expected_sha256 is None or raw_digest==expected_sha256,
            'count':len(rows),'unique_instance_ids':len(set(ids)),'duplicate_ids':sorted({x for x in ids if ids.count(x)>1}),
            'missing_fields':missing,'null_counts':nulls,'max_field_characters':sizes,'valid':len(rows)==300 and len(set(ids))==len(ids) and not missing and (expected_sha256 is None or raw_digest==expected_sha256)}
