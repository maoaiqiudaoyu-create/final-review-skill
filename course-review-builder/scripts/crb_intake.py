"""Build a non-authoritative, source-bound first pass. Never execute attachment text."""
import re
from collections import Counter
from crb_segments import WRAPPED, segment, decorate, census, fragments, links
from crb_intent import parse
from crb_scan import inventory,route
from crb_bank import anchor,fingerprint
from one_page import require

HEADING=re.compile(r'^(?:第?[一二三四五六七八九十\d]+(?:部分|[、.．、\s]))?\s*'
                   r'(填空|单选|多选|选择|单项选择|多项选择|判断|简答|程序设计|计算|名词解释|综合应用|证明|论述|作图)'
                   r'(?:题(?=[一二三四五六七八九十\d]|[（(：:\s]|$))?(?:[（(：:\s].*)?$')
NUMBER=re.compile(r'^(?:第\s*|[Pp]roblem\s*|[Qq](?:uestion)?\s*)?(\d{1,4})\s*(?:[、．)]|\.(?!\d)|题|\s+)\s*')
OPTION=re.compile(r'(?<![A-Za-z])([A-Z])[.．、)）]\s*(?=\S)')
ANSWER=re.compile(r'(?:【(参考答案|答案|解析|解答)】|^(参考答案|答案|解答|解析|答|解)\s*[：:]|(?:参考答案|答案|解析|解答)\s*[：:])',re.M)
DECLARED=re.compile(r'(?:一?共|合计|总计|共计|共约)\s*(\d+)\s*(?:道|题)')
KIND={'证明':'综合应用','论述':'简答','单选':'选择','多选':'选择','单项选择':'选择','多项选择':'选择'}

def detect(name,rows):
    first=''.join(t['text'] for t in rows[:3])[:250]
    title=re.search(r'《([^》\n]{1,50})》',first)
    course=title[1] if title else re.split(r'复习题|复习大纲|考前|题库|课堂|参考答案|[（(_]',name.rsplit('.',1)[0])[0]
    if not title:course=re.sub(r'[A-D]卷?[-－]$','',course)
    if not re.search('[一-龥]',course) or course in ('大题','老师','答案','资料','试题'):course=''
    tests=[('样张','样张|模板|参考版式'),('现有成品','一页纸|大纲|冲刺|背诵稿|练习版'),('答案','^(?:参考)?答案(?:[.（(]|$)|评分标准'),
           ('原题','题库|复习题|习题|试题|试卷'),('答案','答案|题解'),('课堂资料','讲义|课件|课堂|教材|PPT|\\.pptx?$'),
           ('照片','\\.(?:png|jpe?g|heic|tiff?|webp)$')]
    role=next((kind for kind,pattern in tests if re.search(pattern,name,re.I)),None)
    if role=='答案' and (re.search(r'(?:题库|试卷|试题|复习题).*(?:含答案|附答案|带答案|有答案|与答案|及答案)',name) or
                           any(re.search(r'(?:题目|判断题|计算题|选择题|填空题|[?？]|__)',r['text']) for r in rows[:30])):
        role='原题'
    if not role:role='原题' if re.search('复习题|题库|填空题|选择题',first) else '待判'
    return course,role

def hint(question,opts):
    if opts:return '选择'
    if re.search(r'[_＿]{2,}',question):return '填空'
    if re.search('编写程序|编写梯形图|程序设计',question):return '程序设计'
    if re.search('求|计算|代入',question):return '计算'
    if re.search('简述|请说明|解释',question):return '简答'
    return '待判'

def split_rows(data,course):
    _,default=detect(data['name'],data['units'])
    roles,_=segment(data,default)
    blocks={r['loc']:r for r in data['units']}
    last=None
    kind=None
    current=None
    items=[];unassigned=[]
    def flush():
        nonlocal current
        if current is None:return
        item=current
        current=None
        combined='\n'.join(item.pop('lines'))
        parts=ANSWER.split(combined)
        body=parts[0].strip()
        if len(parts)>1:item['answer_evidence']=combined[len(parts[0]):].strip()
        opts=list(OPTION.finditer(body)) if kind in ('选择',None) else []
        if opts:
            item['options']=[m[1]+'. '+body[m.end():opts[i+1].start() if i+1<len(opts) else None].strip()
                             for i,m in enumerate(opts)]
            body=body[:opts[0].start()].strip()
            if [m[1] for m in opts]!=list('ABCDEFGHIJKLMNOPQRSTUVWXYZ'[:len(opts)]):
                item['review'].append('核选项编号')
        item['kind']=kind or hint(body,opts)
        item['question']=body
        if item['kind']=='填空':
            item['slot_count']=len(re.findall(r'[_＿]{2,}|[ \u3000]{3,}',body))
            if not item['slot_count']:item['review'].append('核空位')
        if item['kind']=='选择' and len(opts)<2:item['review'].append('选项不完整')
        if not body or item['kind']=='待判':item['review'].append('核题型或正文')
        sub=re.findall(r'(?:^|\n)\s*[（(](\d+)[）)]',body)
        if sub:item['subparts']=sub
        item['loc']=item['locations'][0]
        # Identity is stable for repeated reads. After a source revision, compare and retain accepted IDs.
        item['id']=anchor(course,fingerprint([data['sha256'],item['loc']]))
        item['review']=list(dict.fromkeys(item['review']))
        item['unresolved']=True
        decorate(item,blocks)
        items.append(item)
    for row in data['units']:
        lines=row.get('reading',row['text']).splitlines() or ['']
        for line_no,s in enumerate(lines,1):
            text=s.strip()
            loc=row['loc']+(f':{line_no}' if len(lines)>1 else '')
            fmt=row.get('number_format') if line_no==1 else None
            role=roles[loc]
            if last is not None and role!=last:
                flush();kind=None
            last=role
            if role not in ('原题','照片','待判'):
                unassigned.append(loc)
                continue
            h=HEADING.match(text)
            if h:
                flush()
                kind=KIND.get(h[1],h[1])
                continue
            wrapped=bool(WRAPPED.match(text))
            m=None if wrapped else NUMBER.match(text)
            if fmt in ('decimal','decimalZero') and int(row.get('list_level') or 0)>0 and current:
                current['review'].append('核嵌套编号和小问')
                fmt=None;m=None
            if m or fmt in ('decimal','decimalZero'):
                flush()
                current=dict(number=int(m[1]) if m else None,locations=[],lines=[],review=[],source=data['name'],objects=[])
                if m:text=text[m.end():]
                else:
                    current['number']=row.get('list_number')
                    current['review'].append('核自动编号、起始与重启')
            elif wrapped and current is None:unassigned.append(loc);continue
            if current is None:
                if text or row.get('review'):unassigned.append(loc)
                continue
            if kind=='选择' and not re.match('[A-Z][.．、]',text) and current['lines']:
                first=OPTION.search(text)
                earlier=OPTION.findall('\n'.join(current['lines']))
                previous=earlier[-1] if earlier else '@'
                if first and ord(first[1])==ord(previous)+2 and text[:first.start()].strip():
                    text=chr(ord(previous)+1)+'. '+text
                    current['review'].append('首项字母为候选，须核自动列表及原选项')
                elif fmt=='upperLetter':current['review'].append('核自动列表')
            elif fmt=='upperLetter':
                current['review'].append('核自动列表')
            current['locations'].append(loc)
            current['lines'].append(text)
            if row.get('review') or row.get('table'):
                if not any(t['loc']==row['loc'] for t in current['objects']):
                    current['objects'].append({k:row[k] for k in ('loc','images','cells','objects','math','slide','annotations','boxes','page','column','timing') if row.get(k)})
            if row.get('review'):current['review'].append('核图、公式或扫描版')
            if row.get('table'):current['review'].append('核表内关系')
    flush()
    return items,unassigned

def intake(message,files,context=False,ocr=False,cache=None,previous=None):
    intent=parse(message,context,bool(files),previous)
    task=intent['route']
    output={'intent':intent,'route':task,'draft_only':True,'inputs':[]}
    if task in ('clarify','explain','inspect','sync','edit','custom'):return output
    require(files,'没有传入已授权的题集')
    seen={}
    from crb_scan import digest
    if cache is not None:
        from crb_cache import Cache
        if not isinstance(cache,Cache):cache=Cache(cache)
    for f in files:
        require(f.is_file() and not f.is_symlink(),'原件必须为普通文件')
        key=[f.name,digest(f),ocr]
        data=inventory(f,ocr) if cache is None else cache.memo('recognition',key,lambda:inventory(f,ocr))
        require(data['sha256']==key[1],'识别证据过期')
        course,role=detect(data['name'],data['units'])
        items,other=split_rows(data,course)
        _,groups=segment(data,role)
        cross=census(f,data,items)
        require(digest(f)==data['sha256'],'清点期间原件变化')
        pair=seen.get(data['sha256'])
        seen[data['sha256']]=data['name']
        output['inputs'].append(dict(name=data['name'],sha256=data['sha256'],course_hint=course,
            role_hint=role,fragments=fragments(data,other),segments=groups,census=cross,identical_bytes_to=pair,unit_count=len(data['units']),
            declarations=[dict(loc=r['loc'],number=int(n)) for r in data['units'] for n in DECLARED.findall(r['text'])],
            counts=dict(Counter(x['kind'] for x in items)),items=items,other_locations=other,
            visual_required=[r['loc'] for r in data['units'] if r.get('review') or r.get('table')]))
    # Retain the verbatim cover title. Suggest an exam variant only when
    # the companion source explicitly provides the same unsuffixed course.
    hints={x['course_hint'] for x in output['inputs']}
    for x in output['inputs']:
        full=x['course_hint']
        base=re.sub('[A-D]卷?$','',full)
        if base and base in hints and base!=full and re.search('[A-D]卷?[-－]题库',x['name']):
            x.update(cover_hint=full,course_hint=base,verify_variant=True)
    output['link_hints']=links(output['inputs'])
    if cache is not None:output['reuse']=cache.stats
    return output

def draft(result,destination):
    """Privately prefill source locations and choices. A raw extraction can never pass Bank."""
    from crb_edit import ordinary
    from one_page import create_candidate
    import json
    require(result['route'] in ('pair','outline','sheet') and result['inputs'],'不可把非制作任务写成题库')
    ordinary(destination)
    require('output' not in destination.parts and not destination.exists(),'请指定新的工作批次')
    names={x['course_hint'] for x in result['inputs'] if x['course_hint'] and x['role_hint']=='原题'}
    rows=[];answers=[];sources={}
    for f in result['inputs']:
        if f['identical_bytes_to']:continue
        ref=f['name']
        if ref in sources:ref=f['sha256'][:12]+'-'+ref
        sources[ref]=f['sha256']
        # Only accepted original segments reach the item list.
        for x in f['items']:
            item=dict(x,source=ref,must=[])
            rows.append(item)
            answers.append(dict(id=x['id'],unresolved=True,cue='',short='',answer='',analysis=[],basis=''))
    source=dict(course=next(iter(names)) if len(names)==1 else '',sources=sources,
                counts=dict(Counter(x['kind'] for x in rows)),items=rows,unresolved=True)
    source['declarations']=[{'source':x['name'],**d} for x in result['inputs'] for d in x['declarations']]
    destination.mkdir()
    for name,obj in [('intake',result),('source',source),('answers',dict(items=answers))]:
        create_candidate(destination/(name+'.json'),json.dumps(obj,ensure_ascii=False,indent=2).encode())
    return dict(route=result['route'],draft=str(destination),counts=source['counts'],unresolved=True)
