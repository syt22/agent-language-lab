import hashlib, re

def split_diff(text, source_field='patch'):
    """Split unified diffs by file and hunk, retaining exact source text."""
    if not text: return []
    lines=text.splitlines(keepends=True); out=[]; file_path='(unknown)'; pre=[]; hunk=[]; idx=-1
    def emit(content, hidx):
        raw=''.join(content)
        if raw: out.append({'source_field':source_field,'file_path':file_path,'hunk_index':hidx,'content':raw,'sha256':hashlib.sha256(raw.encode()).hexdigest()})
    for line in lines:
        if line.startswith('diff --git '):
            emit(hunk,idx); emit(pre,-1); hunk=[]; pre=[]; idx=-1; file_path='(unknown)'
        if line.startswith('+++ '):
            p=line[4:].strip().split('\t')[0]; file_path=p[2:] if p.startswith('b/') else p
        if line.startswith('@@ '):
            emit(hunk,idx); emit(pre,-1); pre=[]; hunk=[line]; idx+=1
        elif idx>=0: hunk.append(line)
        else: pre.append(line)
    emit(hunk,idx); emit(pre,-1)
    return out

def is_test_file(path):
    p=path.lower()
    return bool(re.search(r'(^|/)(tests?|specs?)(/|$)|(^|/)test_[^/]+|\.(test|spec)\.[^.]+$',p) or p.endswith(('_test.go','_spec.rb')))

def pack_chunks(segments, max_chars):
    chunks=[]; current=[]; size=0; oversized=[]
    for seg in segments:
        n=len(seg['content'])
        if n>max_chars: oversized.append(seg); continue
        if current and size+n>max_chars: chunks.append(current); current=[]; size=0
        current.append(seg); size+=n
    if current: chunks.append(current)
    return chunks,oversized
