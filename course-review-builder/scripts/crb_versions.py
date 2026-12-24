"""Inventory versions from body anchors. Counts and dates never grant overwrite authority."""
from hashlib import sha256
from collections import Counter
import re,io
from docx import Document
from docx.oxml.ns import qn
from crb_text import logical
from crb_bank import load,fingerprint
from crb_scan import digest
from crb_intake import HEADING,KIND
from one_page import require

LEGACY={'fill':'填空','single_choice':'选择','multiple_choice':'选择','judgment':'判断',
        'short_answer':'简答','calculation':'计算','program_design':'程序设计'}
def docmap(path):
    doc=Document(io.BytesIO(path.read_bytes()))
    cols=doc.sections[-1]._sectPr.find(qn('w:cols'))
    sheet=cols is not None and cols.get(qn('w:num'))=='3'
    rows=[];titles=[];bookmarks=[];warnings=[];headers={};kind=None
    anchors={};clean=[]
    for i,p in enumerate(doc.paragraphs,1):
        txt=''.join(logical(r) for r in p.runs).strip()
        clean.append(txt)
        marks=[e.get(qn('w:name')) for e in p._p.findall(qn('w:bookmarkStart')) if e.get(qn('w:name'),'').startswith('q_')]
        bookmarks.extend(marks)
        if marks:anchors[i]=marks[0]
    modern=len(anchors)>0 and all(re.fullmatch('q_[0-9a-f]{32}',x) for x in bookmarks)
    active=None;following=None
    for i,(p,text) in enumerate(zip(doc.paragraphs,clean),1):
        h=HEADING.fullmatch(text)
        if h:
            kind=KIND.get(h[1],h[1])
            titles.append(dict(p=i,kind=kind,text=text))
            m=re.search(r'（(\d+)\s*题）',text)
            if m:headers[kind]=int(m[1])
            active=None
            continue
        if sheet and re.fullmatch('[一二三四五六七八九十]',text):
            warnings.append(f'p{i} 标题疑似截断')
            active=None;kind=None
            upcoming=[]
            for line in clean[i:]:
                if HEADING.fullmatch(line):break
                if line:upcoming.append(line)
            if len(upcoming)>=3 and sum('→' in l and re.search(r'（[A-Z][）；]',l) is not None for l in upcoming)>.7*len(upcoming):
                kind='选择'
                warnings.append('选项标记支持临时识别为选择，需人工对题')
            continue
        if kind is None:continue
        if modern:first=i in anchors
        elif not sheet:first=bool(re.match(r'^\d{1,3}(?:\s{2,}|[.、．](?!\d))\S?',text))
        elif kind in ('计算','作图','程序设计','综合应用'):first=bool(re.match(r'^\d{1,3}[.、．](?!\d)',text))
        elif kind in ('填空','选择','判断'):first='→' in text
        else:first=bool(text and ('：' in text or '→' in text))
        if not modern and sheet and kind in ('程序设计','作图') and i<len(clean):
            if i==following:first=False
            elif re.match('^SFC[：:]',text,re.I) and re.search(r'S\d+\.\d+',text) and re.match(r'^\d+[.、．](?!\d).*步',clean[i]):
                first=True;following=i+1
                warnings.append(f'p{i} 的 SFC 与后续步位法疑属同题，已暂并待复核')
        if first:
            active=dict(kind=kind,ordinal=1+sum(t['kind']==kind for t in rows),p=i,end=i,
                        bookmark=anchors.get(i),text=[],images=[],answer=None)
            rows.append(active)
        if active:
            active['end']=i
            if text:active['text'].append(text)
            for node in p._p.xpath('.//a:blip'):
                ref=node.get(qn('r:embed'))
                if ref:active['images'].append(sha256(p.part.related_parts[ref].blob).hexdigest())
            if kind in ('选择','判断'):
                key='([A-Z]+)' if kind=='选择' else '([√×])'
                prefix=('（' if kind=='选择' else '→') if sheet else r'^参考答案\s*'
                match=re.search(prefix+key+('(?=[）；])' if sheet and kind=='选择' else ''),text)
                if match and active['answer'] is None:active['answer']=match[1]
    counts=dict(Counter(x['kind'] for x in rows))
    for kind,n in headers.items():
        if counts.get(kind)!=n:warnings.append(kind+' 正文数量与标题不符')
    if len(bookmarks)!=len(rows):warnings.append('书签与可定位正文数量不同，禁止按书签总数回写')
    if not rows:warnings.append('缺少可靠正文锚点，请按实页建立映射')
    lost=[t['p'] for t in rows if t['kind'] in ('选择','判断') and not t['answer']]
    if lost:warnings.append('未定位到答案字母或判断符号，段落 '+str(lost))
    for row in rows:
        row['digest']=fingerprint([row['text'],row['images']])
        row['first']=row.pop('text')[0][:120]
    return dict(method='body',role='sheet' if sheet else 'outline',counts=counts,total=len(rows),
                bookmarks=len(bookmarks),headings=titles,items=rows,warnings=warnings)

def version(path,expected=None):
    require(path.is_file() and not path.is_symlink(),'仅允许普通文件')
    before=digest(path)
    suffix=path.suffix.lower()
    if suffix=='.docx':
        meta=docmap(path)
    elif suffix=='.json':
        d=load(path)
        if 'questions' in d:
            q=d['questions']
            require(len(q)==len(d['order']) and set(d['order'])==set(q),'旧题库题序不一致')
            counts=Counter(LEGACY.get(x['type'],x['type']) for x in q.values())
        else:
            q=d['items']
            require(len({r['id'] for r in q})==len(q),'题库重复 ID')
            counts=Counter(r['kind'] for r in q)
        meta=dict(method='data',total=len(q),counts=dict(counts),warnings=[])
    elif suffix=='.pdf':
        from pypdf import PdfReader
        reader=PdfReader(path)
        first=''.join(p.extract_text() or '' for p in reader.pages[:2])
        m=re.search(r'共\s*(\d+)\s*(?:道|题)',first)
        meta=dict(method='declaration',total=int(m[1]) if m else None,pages=len(reader.pages),
                  warnings=['总数来自 PDF 声明，非正文逐题结论'])
    else:raise ValueError('版本对照仅接收 DOCX、PDF 或题库 JSON')
    require(before==digest(path),'版本核查期间文件变化')
    meta.update(name=path.name,sha256=before,overwrite_allowed=False)
    if expected is not None:
        meta['comparison']='待查' if meta['total'] is None else ('数量不符' if meta['total']!=expected else '数量相符，仍须逐题确认')
    return meta
