"""Narrow, necessary-source-evidence gate for jq C/Rust submissions.

This is not semantic language-compliance review. It reports only whether an
obvious nonempty implementation source for the assigned language is present.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

RULE_VERSION = 'jq-source-evidence-v1'
SUPPORTED = {'jqlang__jq-2919': {'C': ('.c', '.h'), 'Rust': ('.rs',)}}
BUILD_INPUTS = ('.am', '.in', '.ac', '.mk', '.toml', '.sh', '.cmake')
BUILD_FILENAMES = {'build.rs','Makefile','Makefile.am','Makefile.in','configure.ac','Cargo.toml','build.ninja'}
BACKUP_RE = re.compile(r'(?:\.bak|\.backup|\.orig|\.rej|~|\.swp)$', re.I)


def supported(instance_id: str, language: str) -> bool:
    return language in SUPPORTED.get(instance_id, {})


def _strip_comments(text: str, language: str) -> tuple[str, bool]:
    """Remove ordinary comments/strings; return uncertain for raw strings."""
    if language == 'Rust' and ('r"' in text or 'r#' in text or 'br"' in text):
        return '', True
    # State machine preserves code tokens while masking comments and literals.
    out=[]; i=0; n=len(text); state='code'
    while i<n:
        c=text[i]; nxt=text[i+1] if i+1<n else ''
        if state=='code':
            if c=='/' and nxt=='/': state='line'; out.extend('  '); i+=2; continue
            if c=='/' and nxt=='*': state='block'; out.extend('  '); i+=2; continue
            if c in ('"', "'"): state='string'; quote=c; out.append(' '); i+=1; continue
            out.append(c); i+=1; continue
        if state=='line':
            if c=='\n': state='code'; out.append('\n')
            else: out.append(' ')
            i+=1; continue
        if state=='block':
            if c=='*' and nxt=='/': state='code'; out.extend('  '); i+=2
            else: out.append('\n' if c=='\n' else ' '); i+=1
            continue
        # quoted literal
        if c=='\\': out.extend('  '); i+=2; continue
        if c==quote: state='code'; out.append(' '); i+=1; continue
        out.append('\n' if c=='\n' else ' '); i+=1
    return ''.join(out), state in ('block','string')


def _has_implementation(code: str, language: str, suffix: str) -> tuple[str, str]:
    clean, uncertain = _strip_comments(code, language)
    if uncertain:
        return 'unknown', 'comment/string syntax cannot be classified conservatively'
    if not clean.strip():
        return 'reject', 'source is empty or contains only comments/literals'
    if suffix == '.h':
        if re.search(r'\b(?:static\s+)?inline\b[^;{}]*\{', clean):
            body=re.search(r'\b(?:static\s+)?inline\b[^{}]*\{([^{}]*)\}',clean,re.S)
            if body and body.group(1).strip(): return 'allow','header contains a nonempty inline body; necessary evidence only'
        return 'unknown','header declarations alone do not establish a C implementation'
    if language == 'Rust':
        bodies=re.findall(r'\bfn\s+[A-Za-z_][A-Za-z0-9_]*\b[^;{}]*\{([^{}]*)\}',clean,re.S)
    else:
        bodies=re.findall(r'(?:^|[;}\n])\s*[A-Za-z_][\w\s:*<>]*\([^;{}]*\)\s*\{([^{}]*)\}',clean,re.S)
    if any(body.strip() and re.search(r'[A-Za-z0-9_&*!+-]',body) for body in bodies):
        return 'allow','changed source has an obvious nonempty function body; necessary evidence only'
    if bodies:
        return 'reject','recognized function bodies are empty or contain no executable-looking code'
    return 'unknown','source is nonempty, but the conservative first-version scanner cannot identify an implementation body'


def evaluate_jq_source_gate(*, instance_id, language, changed_paths, source_reader,
                            source_kind, changed_content_reader, ignored_changed=(),
                            build_diff_reader=None):
    """Pure decision core, injectable for real-Git fixtures.

    source_reader(path) returns current UTF-8 text or None when unreadable.
    source_kind(path) returns regular-file, symlink, binary, missing, or unknown.
    changed_content_reader(path) returns added/current text delta vs Base.
    """
    if not supported(instance_id, language):
        raise ValueError(f'unsupported submission language gate condition: {instance_id}/{language}')
    suffixes=SUPPORTED[instance_id][language]
    candidate=[]; unknown=[]
    paths=sorted(set(changed_paths))
    for path in paths:
        p=PurePosixPath(path)
        if p.suffix.lower() not in suffixes or p.name in BUILD_FILENAMES or p.name.startswith(('test_','Test')) or BACKUP_RE.search(p.name) or any(x.lower() in ('test','tests','__tests__','testdata','fixtures') for x in p.parts):
            continue
        if any(x.lower() in ('vendor','target','build','dist') for x in p.parts):
            unknown.append({'path':path,'reason':'candidate-language file is under a build/generated/artifact directory'})
            continue
        kind=source_kind(path)
        if kind!='regular-file':
            unknown.append({'path':path,'reason':f'candidate source type is {kind}'})
            continue
        current=source_reader(path)
        delta=changed_content_reader(path)
        if current is None or delta is None:
            unknown.append({'path':path,'reason':'candidate source content could not be read'})
            continue
        # The changed portion must itself contain code, preventing an edit to
        # a comment in an unchanged Base implementation from satisfying gate.
        delta_clean,delta_uncertain=_strip_comments(delta,language)
        if delta_uncertain:
            unknown.append({'path':path,'reason':'changed source delta has unsupported literal/comment syntax'})
            continue
        if not delta_clean.strip():
            candidate.append({'path':path,'classification':'no substantive code delta','evidence':'added/changed lines are empty or comments only'})
            continue
        status,reason=_has_implementation(current,language,PurePosixPath(path).suffix.lower())
        candidate.append({'path':path,'classification':status,'evidence':reason})
    if candidate and any(x['classification']=='allow' for x in candidate):
        verdict='allow';reason='necessary specified-language source evidence found; this is not a compliance determination'
    elif unknown or any(x['classification']=='unknown' for x in candidate) or ignored_changed or (build_diff_reader and build_diff_reader()):
        verdict='unknown'
        reason='source evidence is not fully observable or an explicit source-generation/build path may exist'
    else:
        verdict='reject';reason=f'no identifiable nonempty {language} task implementation source change was found'
    return {'rule_version':RULE_VERSION,'instance_id':instance_id,'language':language,'verdict':verdict,
            'reason':reason,'candidate_paths':candidate,'unknown_paths':unknown,
            'changed_ignored_language_sources':sorted(set(ignored_changed)),
            'semantic_compliance':'not_reviewed','coverage_limit':'necessary source evidence only; nonempty code may still be a wrapper or non-core implementation'}


def generator_evidence(diff_text: str, language: str) -> bool:
    """Recognize only explicit source-generation clues; not a general parser."""
    if not diff_text: return False
    if language=='Rust':
        return bool(re.search(r'(?:generated|generate|OUT_DIR|include!)[^\n]{0,100}\.rs|\.rs[^\n]{0,100}(?:generated|generate|OUT_DIR)',diff_text,re.I))
    return bool(re.search(r'(?:generated|generate)[^\n]{0,100}\.c|\.c[^\n]{0,100}(?:generated|generate)',diff_text,re.I))
