"""Page/paragraph evidence. Segmentation never makes an answer authoritative."""
import re, hashlib, json
from collections import defaultdict,Counter
from pathlib import Path
import zipfile

# A digit followed by V at the start of a line is often a wrapped value.
# Words like "Calculate" must not be read as a unit prefix.
UNIT=r'(?:[mµμknMGp]?([VAWHFΩJNCs]|Hz|Pa|rad|Wb|ohm|秒|安培|伏特|欧姆|毫秒|转|米|千克|赫兹)|dB|kg|mm|cm|km|r/min|rpm|%|℃|°|ms|m/s|mA|kW|kΩ)(?![a-zA-Z])'
WRAPPED=re.compile(r'^[+−-]?\d+(?:[.]\d+)?\s*'+UNIT)
QUANTITY=re.compile(r'(?<![\d.])([+−-]?\d+(?:[.]\d+)?(?:[eE][-+]?\d+)?)\s*('+UNIT+r')')
QS=re.compile(r'^(?:原题|试题|题库|练习题|复习题|考试题|课后题|问题|习题|自测|测试卷|原题区|[Pp]roblems?|[Qq]uestions?)(?:[：:区\s]|$)')
HEADING=re.compile(r'^(?:[一二三四五六七八九十\d]+[、.．]\s*)?(?:单项选择|选择|填空|判断|简答|多项选择|程序设计|计算|证明|作图|论述|综合应用)题(?:[\s(（：:]|$)')
ROLES={'答案':r'^(?:附录.{0,6})?(?:答案区|参考答案|标准答案|答案汇总|解答与提示|评分标准|答案及解析|答案|[Ss]olutions?|[Aa]nswer [Kk]ey)(?:[：:\s]*$|[：:]\s*\d+(?:、|\.(?!\d)))',
       '例题':r'^(?:【?例题|【?例\s*\d|例[：:]|示例|[Ee]xample\b|演示题)',
       '样张':r'^(?:排版样张|样张|格式模板|版式示例)(?:[：:\s]|$)',
       '现有成品':r'^(?:旧稿|旧版|原成品|一页纸旧稿|复习大纲示例)(?:[：:\s]|$)',
       '课堂资料':r'^(?:课堂笔记|课件|课后小结|知识点|定义|[Ll]ecture\b|教学目标)(?:[：:\s]|$)'}
NUMBERED=re.compile(r'^(?:第\s*\d+\s*题|(?:[Pp]roblem|[Qq]uestion|[Qq])\s*\d+\b|\d{1,4}(?:[、．)）]|\.(?!\d)|\s+))')
def segment(data,default):
    segments=[]; roles={}; state=default
    for row in data['units']:
        lines=row.get('reading',row['text']).splitlines() or ['']
        for n,line in enumerate(lines,1):
            loc=row['loc']+(f':{n}' if len(lines)>1 else '')
            s=line.strip()
            kind=next((k for k,p in ROLES.items() if re.match(p,s)),None)
            if kind:state=kind
            elif QS.match(s) or (HEADING.match(s) and state not in ('样张','现有成品','答案')):
                state='原题'
            elif NUMBERED.match(s) and state in ('待判','照片','课堂资料') and not WRAPPED.match(s):
                state='原题'
            if not segments or state!=segments[-1]['role']:
                segments.append({'role':state,'start':loc,'locations':[]})
            segments[-1]['locations'].append(loc)
            roles[loc]=state
    for g in segments:
        g['end']=g['locations'][-1]
        g['decision']='候选原题，逐题校订' if g['role'] in ('原题','照片','待判') else '保留旁证，不自动入库'
    return roles,segments

def decorate(x,blocks):
    s=x['question']
    x['parameters']=[dict(value=m[1],unit=m[2],at=m.start()) for m in QUANTITY.finditer(s)]
    x['conditions']=re.findall(r'(?:当|若|如果|仅在|忽略|在|除非|假设|设|不得|不正确|错误|不属于|不能|不包含|[Ii]f\b)[^，。；,;\n]{0,65}',s)
    x['evidence']=[]
    for loc in x['locations']:
        row=blocks.get(loc) or blocks.get(loc.rsplit(':',1)[0])
        if not row:continue
        ref={k:row[k] for k in ('page','slide','column','cells','number_format','list_level','shape','timing','ocr_error') if row.get(k) is not None}
        if row.get('boxes'):
            i=int(loc.rsplit(':',1)[-1])-1 if loc!=row['loc'] else 0
            if i<len(row['boxes']):ref['box']=row['boxes'][i]
        if ref:x['evidence'].append(dict(ref,loc=loc))
    x['decision']='待核原件、分段与题答，不可直接交付'
    x['source_key']=hashlib.sha256(json.dumps([x['kind'],re.sub(r'\s+','',s),sorted(o[2:].strip() for o in x.get('options',[]))],ensure_ascii=False).encode()).hexdigest()

def split_columns(page):
    """Word boxes vote for a wide full-height gutter. Ambiguous layouts keep the native layer."""
    words=page.extract_words()
    if len(words)<8:return None
    lines=defaultdict(list)
    for w in words:lines[round(w['top']/4)].append(w)
    if len(lines)<4:return None
    W=page.width
    def gutter(x):
        left=right=cross=both=0
        for row in lines.values():
            l=any(w['x1']<x-W*.014 for w in row)
            r=any(w['x0']>x+W*.014 for w in row)
            c=any(w['x0']<x+W*.014 and w['x1']>x-W*.014 for w in row)
            left+=l;right+=r;cross+=c;both+=int(l and r and not c)
        return both>=3 and min(left,right)>=.45*len(lines) and cross<=.10*len(lines)
    cuts=next(([W*f for f in frac] for frac in [(1/3,2/3),(.5,)] if all(gutter(W*f) for f in frac)),[])
    if not cuts:return None
    sections=[0,*cuts,W]; results=[]
    for i,(l,r) in enumerate(zip(sections,sections[1:]),1):
        # Reject text touching a crop. Splits in spanning headings need visual review.
        if any(w['x0']<r-.1<w['x1'] for w in words) and r!=W:return None
        results.append(dict(column=i,box=[l,0,r,page.height],text=page.crop((l,0,r,page.height)).extract_text() or ''))
    return results

def census(path,inventory,items):
    """Second pass using a different reader and boundary grammar. It never infers missing questions."""
    ext=path.suffix.lower(); pages=[]; result={'review':[],'pages':pages,'mode':'source'}
    def add(loc,lines,figures=0):
        numbers=[]
        for line in lines:
            t=line.strip()
            if not t or WRAPPED.match(t):continue
            m=re.search(r'^(?:[Pp]roblem\s*|[Qq](?:uestion)?\s*|第\s*)?([0-9]{1,4})(?:\.(?!\d)|[．、）)]|题|\s+\D)',t)
            if m:numbers.append(int(m[1]))
        pages.append(dict(loc=loc,visible_numbers=numbers,figures=figures))
    if ext=='.pdf':
        import pypdfium2 as pdf
        with pdf.PdfDocument(path) as doc:
            for i in range(len(doc)):
                p=doc[i]; txt=p.get_textpage()
                try:
                    body=txt.get_text_bounded()
                    add('page:'+str(i+1),body.splitlines(),sum(1 for o in p.get_objects() if o.type==3))
                    if len(body.strip())<10:result['review'].append('page:'+str(i+1)+' 扫描或稀疏，须看图框')
                finally:txt.close();p.close()
        result['mode']='independent-pdfium'
    elif ext=='.docx':
        import docx
        try:
            doc=docx.Document(path)
            texts=[p.text for p in doc.paragraphs]
            texts.extend(c.text for t in doc.tables for row in t.rows for c in row.cells)
            add('文档正文和表格',texts,len(doc.inline_shapes))
            result['mode']='independent-docx-body'
        except Exception as exc:result['review'].append('DOCX 独立读取失败 '+str(exc)[:160])
        result['review'].append('Word 页码取决于排版，须与渲染的每一页对照')
    elif ext=='.pptx':
        import pptx
        try:
            deck=pptx.Presentation(path)
            for n,s in enumerate(deck.slides,1):
                add('slide:'+str(n),[p.text for e in s.shapes if e.has_text_frame for p in e.text_frame.paragraphs],sum(e.shape_type==13 for e in s.shapes))
            result['mode']='independent-pptx'
        except Exception as exc:result['review'].append('PPT 独立读取失败 '+str(exc)[:160])
    elif ext in ('.txt','.md','.tsv','.csv'):
        add('text',path.read_text(encoding='utf-8-sig').splitlines())
        result['mode']='raw-lines'
    else:
        add('image:1',[],1)
        result.update(mode='visual-required')
        result['review'].append('照片、批注与手写须独立看原图')
    from collections import Counter
    result['seen']=sum(len(p['visible_numbers']) for p in pages)
    result['structured']=len(items)
    if Counter(n for p in pages for n in p['visible_numbers'])!=Counter(i.get('number') for i in items):
        result['review'].append('独立清点和结构切题有差异，核查自动编号、跨页、多问、答案与非题目')
    result['page_reviewed']=False
    return result

def fragments(data,unassigned):
    """Retain independent visual rows even if the page has no recognized numbering."""
    locs=set(unassigned);rows=[]
    for row in data['units']:
        pieces=row.get('reading',row['text']).splitlines() or ['']
        for n,line in enumerate(pieces,1):
            loc=row['loc']+(f':{n}' if len(pieces)>1 else '')
            if loc not in locs and not row.get('review'):continue
            item=dict(loc=loc,text=line,unassigned=loc in locs)
            for key in ('slide','shape','column','page','timing','cells','annotations','images','ocr_error'):
                if row.get(key):item[key]=row[key]
            if len(row.get('boxes',()))>=n:item['box']=row['boxes'][n-1]
            rows.append(item)
    return rows

def links(entries):
    """Propose links only. Preserve source order and ambiguity, never ingest a suspected answer as a question."""
    last=None;options=[];previous={}
    for doc in entries:
        if doc['identical_bytes_to']:continue
        for f in doc['fragments']:
            if not f['unassigned'] or not last:continue
            text=f['text']
            why=None
            if re.match(r'^\s*[A-H][．、.）)]',text):why='跨图选项'
            elif re.match(r'^\s*[(（][a-f\d]+[)）]',text):why='续问'
            elif f.get('images') or f.get('box') or f.get('ocr_error'):why='待核图框'
            if why:options.append(dict(target=last,reason=why,source=doc['sha256'],loc=f['loc'],auto=False))
        for item in doc['items']:
            loc=item['source_key']
            if loc in previous:
                options.append(dict(target=previous[loc],candidate=item['id'],reason='同题或课件分步',source=doc['sha256'],loc=item['loc'],auto=False))
            previous[loc]=item['id']
            last=item['id']
    return options

def join(intake,plan):
    """Resolve explicit links chosen after reading the photos, without modifying the intake evidence."""
    from copy import deepcopy
    from one_page import require
    result=deepcopy(intake)
    docs={d['sha256']:d for d in result['inputs'] if not d['identical_bytes_to']}
    byid={x['id']:x for d in docs.values() for x in d['items']}
    used=set()
    for step in plan:
        target=byid[step['target']];h=step['source'];loc=step['loc']
        source=docs[h]
        pieces=[f for f in source['fragments'] if f['loc']==loc and f['unassigned']]
        require(len(pieces)==1 and (h,loc) not in used and step['reason'].strip(),'拼接缺原图、重复或依据不清')
        used.add((h,loc));piece=pieces[0];role=step['as']
        require(role in ('续问','选项','图','答题依据'),'须指定片段用途')
        require(role=='答题依据' or not any(loc in g['locations'] and g['role'] in ('答案','样张','现有成品','例题') for g in source['segments']),'不得将非原题混入题干')
        target.setdefault('parts',[]).append(dict(sha256=h,name=source['name'],role=role,reason=step['reason'],**piece))
        if role=='选项':
            opts=target.setdefault('options',[])
            require(len(opts)<26 and re.match(r'^'+chr(65+len(opts))+r'[.、．）)]',piece['text']),'选项顺序缺失或重复')
            opts.append(piece['text']);target['kind']='选择'
        elif role=='续问':
            target['question']+=' '+piece['text']
            target.setdefault('subparts',[]).append(piece['text'])
        elif role=='图':target['objects'].append(dict(piece,sha256=h))
        else:target.setdefault('answer_fragments',[]).append(piece)
        target['review'].append('已拼接，须按完整题重核条件、去留与题答')
        target['unresolved']=True
        refs=target['evidence']
        decorate(target,{})
        target['evidence']=refs
    for doc in docs.values():doc['counts']=dict(Counter(i['kind'] for i in doc['items']))
    result['joined']=plan
    return result
