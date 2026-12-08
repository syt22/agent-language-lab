"""Length-delimited action fences; deliberately does not parse Shell or here-docs."""
import hashlib
import re
from minisweagent.exceptions import FormatError
VERSION = 'text-action-fence-v1'
FORMAT = ('Return exactly ONE shell action in a backtick fence tagged mswea_bash_command. '
          'Opening and closing fences must be on separate lines and have exactly the same length (at least 3). '
          'Use an outer fence longer than every backtick run of length 3 or more in the command body; '
          'for Markdown with triple backticks use four or more outer backticks. '
          'Do not put other fenced blocks outside the action or any non-whitespace text after its closing fence. Do not omit the closing fence. '
          'The command body is preserved, never repaired or concatenated.')

def parse(content):
    report={'parser_version':VERSION,'raw_content_sha256':hashlib.sha256(content.encode()).hexdigest(),
            'offset_units':'Python Unicode character offsets, half-open','status':'rejected'}
    def reject(reason):
        report['reason']=reason
        raise FormatError({'role':'user','content':f'Action format error: {reason}. {FORMAT}',
                           'extra':{'interrupt_type':'FormatError','model_response':content,
                                    'parser_evidence':report,'n_actions':0}})
    lines=content.splitlines(keepends=True);offset=0;start=None;end=None;opening=None;closing=None;n=None
    for line in lines:
        text=line.rstrip('\r\n')
        if start is None:
            m=re.fullmatch(r'(`{3,})mswea_bash_command[ \t]*',text)
            if m:
                n=len(m[1]);opening=[offset,offset+len(text)];start=offset+len(line)
            elif re.search(r'`{3,}',text):reject('unexpected fence outside the single action')
        elif end is None:
            if text=='`'*n:
                end=offset;closing=[offset,offset+len(text)]
            elif any(len(x)>=n for x in re.findall(r'`{3,}',text)):
                reject('body fence conflicts with outer length; use a longer outer fence')
        elif text.strip():reject('text or additional actions after closing fence; boundary is ambiguous')
        offset+=len(line)
    if start is None:reject('missing tagged opening fence')
    if end is None:reject('missing exact matching closing fence')
    body=content[start:end];command=body.strip()
    if not command:reject('empty command')
    left=start+len(body)-len(body.lstrip());right=end-(len(body)-len(body.rstrip()))
    report.update(status='accepted',outer_fence_length=n,opening_range=opening,closing_range=closing,
                  body_range=[start,end],command_range=[left,right],command=command,
                  command_sha256=hashlib.sha256(command.encode()).hexdigest())
    assert content[left:right]==command
    return [{'command':command}],report
