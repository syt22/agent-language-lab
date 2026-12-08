import json
from pathlib import Path

SCHEMA_PATH=Path(__file__).resolve().parent/'resources/config/result.schema.json'
SCHEMA=json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))
CATEGORIES=['feature_addition','feature_extension','bug_fix','performance_or_refactor','test_build_documentation','unclear']

def validate_result(result, instance_id, input_row):
    errors=[]
    def resolve(s):
        if '$ref' in s and s['$ref']=='#/$defs/evidence': return SCHEMA['$defs']['evidence']
        return s
    def check(node,schema,path='$'):
        schema=resolve(schema)
        typ=schema.get('type')
        if typ:
            ok={'object':isinstance(node,dict),'array':isinstance(node,list),'string':isinstance(node,str),'boolean':type(node) is bool}.get(typ,True)
            if not ok: errors.append(f'{path}: expected {typ}'); return
        if 'enum' in schema and node not in schema['enum']: errors.append(f'{path}: invalid enum')
        if isinstance(node,dict):
            for k in schema.get('required',[]):
                if k not in node: errors.append(f'{path}.{k}: required')
            for k,v in node.items():
                if k in schema.get('properties',{}): check(v,schema['properties'][k],path+'.'+k)
                elif schema.get('additionalProperties') is False: errors.append(f'{path}.{k}: unexpected')
        if isinstance(node,list) and 'items' in schema:
            for i,v in enumerate(node): check(v,schema['items'],f'{path}[{i}]')
    check(result,SCHEMA)
    if isinstance(result,dict):
        if result.get('instance_id')!=instance_id: errors.append('instance_id mismatch')
        cat=result.get('task_category'); candidate=cat in ('feature_addition','feature_extension')
        if result.get('is_feature_candidate') is not candidate: errors.append('candidate/category inconsistency')
        available={'problem_statement','hints_text','patch','test_patch','FAIL_TO_PASS','PASS_TO_PASS'}
        for key in ('requirement_evidence','implementation_evidence','test_evidence'):
            for ev in result.get(key,[]):
                src=ev.get('source')
                if src not in available: errors.append(f'{key}: invalid evidence source')
                if src in ('FAIL_TO_PASS','PASS_TO_PASS') and not input_row.get(src): errors.append(f'{key}: evidence source absent')
                if src in ('patch','test_patch') and ev.get('file_path') and ev['file_path'] not in input_row.get('_diff_paths',{}).get(src,set()): errors.append(f'{key}: evidence file path absent')
    return errors

def extract_json(text):
    try: return json.loads(text)
    except json.JSONDecodeError: pass
    start=text.find('{'); end=text.rfind('}')
    if start<0 or end<=start: raise ValueError('response contains no JSON object')
    return json.loads(text[start:end+1])
