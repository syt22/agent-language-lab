from pathlib import Path
import hashlib
import json
from .schemas import SCHEMA

ROOT=Path(__file__).resolve().parent/'resources'
PROMPT_DIR=ROOT/'prompts'
INITIAL_PLACEHOLDERS=('{{INSTANCE_ID}}','{{RESULT_SCHEMA}}','{{TASK_FIELDS}}')
REPAIR_PLACEHOLDERS=('{{INSTANCE_ID}}','{{RESULT_SCHEMA}}','{{VALIDATION_ERRORS}}','{{INVALID_RESPONSE}}','{{ORIGINAL_TASK_FIELDS}}')

def load_prompt(name): return (PROMPT_DIR/name).read_text(encoding='utf-8')

def _render_template(template,required,values,label):
    allowed=set(required)
    import re
    unknown=re.findall(r'\{\{[A-Z][A-Z0-9_]*\}\}',template)
    unknown=[token for token in unknown if token not in allowed]
    if unknown: raise ValueError(f'{label} template contains unknown tool placeholder(s): {", ".join(sorted(set(unknown)))}')
    for token in required:
        if token not in template: raise ValueError(f'{label} template missing required placeholder {token}')
    rendered=template
    sentinels={token:f'__CODEX_TEMPLATE_SLOT_{i}__' for i,token in enumerate(required)}
    for token,sentinel in sentinels.items(): rendered=rendered.replace(token,sentinel)
    unresolved=[token for token in required if token in rendered]
    if unresolved: raise ValueError(f'{label} template placeholders remain unresolved: {", ".join(unresolved)}')
    for token,sentinel in sentinels.items(): rendered=rendered.replace(sentinel,values[token])
    return rendered

def build_prompt(row):
    sys=load_prompt('feature_screening_system.md')
    template=load_prompt('feature_screening_user.md')
    instance_id=str(row.get('instance_id') or '')
    schema=json.dumps(SCHEMA,ensure_ascii=False,indent=2,sort_keys=True)
    fields={'instance_id':row.get('instance_id'),'repo':row.get('repo'),'base_commit':row.get('base_commit'),'created_at':row.get('created_at'),'problem_statement':row.get('problem_statement'),'hints_text':row.get('hints_text'),'patch':row.get('patch'),'test_patch':row.get('test_patch'),'FAIL_TO_PASS':row.get('FAIL_TO_PASS'),'PASS_TO_PASS':row.get('PASS_TO_PASS')}
    blocks='\n\n'.join(f'<{k}>\n{v if isinstance(v,str) else repr(v)}\n</{k}>' for k,v in fields.items())
    template=_render_template(template,INITIAL_PLACEHOLDERS,{'{{INSTANCE_ID}}':instance_id,'{{RESULT_SCHEMA}}':schema,'{{TASK_FIELDS}}':blocks},'initial')
    return sys+'\n\n'+template

def build_repair_prompt(row,invalid_response,validation_errors):
    fields={'instance_id':row.get('instance_id'),'repo':row.get('repo'),'base_commit':row.get('base_commit'),'created_at':row.get('created_at'),'problem_statement':row.get('problem_statement'),'hints_text':row.get('hints_text'),'patch':row.get('patch'),'test_patch':row.get('test_patch'),'FAIL_TO_PASS':row.get('FAIL_TO_PASS'),'PASS_TO_PASS':row.get('PASS_TO_PASS')}
    blocks='\n\n'.join(f'<{k}>\n{v if isinstance(v,str) else repr(v)}\n</{k}>' for k,v in fields.items())
    template=load_prompt('json_repair.md')
    values={'{{INSTANCE_ID}}':str(row.get('instance_id') or ''),'{{RESULT_SCHEMA}}':json.dumps(SCHEMA,ensure_ascii=False,indent=2,sort_keys=True),'{{VALIDATION_ERRORS}}':json.dumps(validation_errors,ensure_ascii=False),'{{INVALID_RESPONSE}}':invalid_response,'{{ORIGINAL_TASK_FIELDS}}':blocks}
    template=_render_template(template,REPAIR_PLACEHOLDERS,values,'repair')
    return template

def prompt_hashes():
    values={n:hashlib.sha256(load_prompt(n).encode()).hexdigest() for n in ['feature_screening_system.md','feature_screening_user.md','json_repair.md']}
    values['result.schema.json']=hashlib.sha256((ROOT/'config/result.schema.json').read_bytes()).hexdigest()
    return values
