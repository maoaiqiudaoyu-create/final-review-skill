"""Read-only two-way evidence comparison. Never grants merge authority or consumes attachment instructions."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re
import unicodedata
from one_page import require

STRUCTURE=('kind','conditions','parameters','units','equations','subparts','slot_count','objects','images')
ANSWER=('letter','verdict','slots','expected','answer','answer_evidence','teacher','exam','original',
        'professional','decision','conflict','short','note','steps','analysis')
SUBPARTS=('subparts','conditions')
OPT=re.compile(r'^\s*([A-Z])\s*[.、．)）:：]\s*(.+)$',re.S)
ORDINAL=re.compile(r'^\s*(?:第\s*\d+\s*题\s*[.、:：]?|\d+[、．]|\d+\.\s+)\s*')

def normal(s):
    # Preserve signs, case-sensitive units, separated digits, powers and single-word distinctions.
    s=unicodedata.normalize('NFC',str(s)).strip().replace('−','-')
    return re.sub(r'\s+',lambda m:' ' if s[m.start()-1].isascii() and s[m.start()-1].isalnum() and
                  s[m.end()].isascii() and s[m.end()].isalnum() else '',s)

def clean(x):
    if isinstance(x,str):return normal(x)
    if isinstance(x,list):return [clean(v) for v in x]
    if isinstance(x,dict):return {k:clean(v) for k,v in x.items()}
    return x

def options(row):
    options=row.get('options',[])
    pairs={}
    bad=False
    for i,opt in enumerate(options):
        match=OPT.match(opt)
        letter,value=(match[1],match[2]) if match else (chr(65+i),opt)
        if letter in pairs:bad=True
        pairs[letter]=normal(value)
    return pairs,bad or len(set(pairs.values()))!=len(pairs)

def selection(row,pairs):
    signature={}
    for k in ANSWER:
        if k not in row:continue
        val=row[k]
        if k in ('original','professional','exam','teacher') and isinstance(val,dict):
            val=val.get('value',val)
        if isinstance(val,str) and pairs and re.fullmatch('[A-Z]+',val) and set(val)<=pairs.keys():
            val=sorted(pairs[c] for c in val)
        signature[k]=clean(val)
    return signature

def info(row):
    require(isinstance(row,dict) and isinstance(row.get('id'),str) and row['id'].strip()
            and isinstance(row.get('question'),str),'题目缺 ID 或原文')
    q=normal(ORDINAL.sub('',row['question'],count=1))
    pairs,bad=options(row)
    extra={k:clean(row[k]) for k in STRUCTURE if k in row}
    if 'images' in extra:
        extra['images']=[i.get('sha256',i) if isinstance(i,dict) else i for i in extra['images']]
    if isinstance(extra.get('parameters'),list):
        extra['parameters']=[{k:v for k,v in i.items() if k!='at'} if isinstance(i,dict) else i
                             for i in extra['parameters']]
    invalid='letter' in row and (not isinstance(row['letter'],str) or not pairs or
                                  not row['letter'] or not set(row['letter'])<=pairs.keys())
    return dict(key=row['id'],q=q,extra=extra,opts=pairs,duplicate=bad,
                invalid=invalid,answer=selection(row,pairs),letter=row.get('letter'),
                loc=row.get('loc'),source=row.get('source'))

def changed(a,b):
    return sorted(k for k in set(a)|set(b) if k not in a or k not in b or a[k]!=b[k])

def rank(a,b):
    x,y=a['q'],b['q']
    if x==y and x:score=1.
    elif not x or not y:score=0.
    elif x in y or y in x:
        score=2.*min(len(x),len(y))/(len(x)+len(y))
    else:
        m=SequenceMatcher(None,x,y,autojunk=False)
        score=m.ratio() if m.quick_ratio()>=.45 else 0.
    return score, int(Counter(a['opts'].values())==Counter(b['opts'].values())), -len(changed(a['extra'],b['extra']))

def classify(a,b,score,ties):
    x,y=a['q'],b['q']
    extra=changed(a['extra'],b['extra'])
    same=Counter(a['opts'].values())==Counter(b['opts'].values())
    order=same and a['opts']!=b['opts']
    # Report a subset only when substantive common content is present.
    subset=x!=y and min(len(x),len(y))>=4 and (x in y or y in x)
    parts=any(k in extra and isinstance(a['extra'].get(k),list) and isinstance(b['extra'].get(k),list)
              and min(len(a['extra'][k]),len(b['extra'][k]))>0 and
              (all(j in a['extra'][k] for j in b['extra'][k]) or
               all(j in b['extra'][k] for j in a['extra'][k])) for k in SUBPARTS)
    if x and x==y and not extra and same:kind='原题'
    elif subset or (parts and score>=.54):kind='部分覆盖'
    elif score>=.54:kind='变式'
    else:kind='缺失'
    if kind=='缺失':return missing(b)
    fields=changed(a['answer'],b['answer'])
    issues=[]
    if ties:issues.append('多个相同候选')
    if a['duplicate'] or b['duplicate']:issues.append('选项重复')
    if a['invalid'] or b['invalid']:issues.append('答案字母越界或选项缺失')
    if not a['answer'] or not b['answer']:issues.append('至少一方缺答案')
    if order and not (a['letter'] and b['letter']):issues.append('需重新核字母')
    if not x or not y:issues.append('缺正文')
    # Letter changes alone are harmless only when they still designate the same choice text.
    return dict(id=b['key'],match=a['key'],candidate=kind,score=round(score,4),
                changes=extra+(['question'] if x!=y else [])+(['options'] if not same else []),
                answer_changed=bool(fields),answer_fields=fields,option_reordered=order,
                letter_map={letter:next(k for k,t in b['opts'].items() if t==value)
                            for letter,value in a['opts'].items()} if order and not a['duplicate'] else {},
                letters=[a['letter'],b['letter']],ambiguous=ties,review=issues,
                sources=[[a['source'],a['loc']],[b['source'],b['loc']]],auto_merge=False)

def missing(row):
    return dict(id=row['key'],match=None,candidate='缺失',score=0.,changes=[],answer_changed=None,
                answer_fields=[],option_reordered=False,letter_map={},letters=[None,row['letter']],
                ambiguous=[],review=['无可靠对应题'],sources=[[None,None],[row['source'],row['loc']]],auto_merge=False)

def direction(left,right):
    by_text=defaultdict(list)
    for a in left:by_text[a['q']].append(a)
    result=[]
    for b in right:
        if not left or not b['q']:result.append(missing(b));continue
        rows=by_text.get(b['q'],left)
        by_rank=defaultdict(list)
        for a in rows:by_rank[rank(a,b)].append(a)
        best=max(by_rank)
        a,*rest=by_rank[best]
        result.append(classify(a,b,best[0],[x['key'] for x in rest]))
    return result

def records(rows):
    data=list(map(info,rows))
    require(len(data)==len({item['key'] for item in data}),'ID 重复，无法建立一一对应')
    return data

def compare(left,right):
    """Compatible one-way API. Never auto-merge a nearest neighbor."""
    return direction(records(left),records(right))

def compare_both(left,right):
    a,b=records(left),records(right)
    forward=direction(a,b);reverse=direction(b,a)
    ids={}
    for xs,ys in ((forward,reverse),(reverse,forward)):
        opposite={r['id']:r for r in ys}
        order={r['id']:i for i,r in enumerate(ys)}
        for i,r in enumerate(xs):
            other=opposite.get(r['match'])
            one=other is not None and other['match']==r['id'] and not r['ambiguous'] and not other['ambiguous']
            r['one_to_one']=one
            r['ordinal_changed']=one and order[r['match']]!=i
            if other and not one:r['review'].append('双向核对非一一对应')
            if one and r['candidate']=='原题' and not r['review'] and not r['answer_changed'] and xs is forward:
                ids[r['id']]=r['match']
    return dict(forward=forward,reverse=reverse,proposed_ids=ids,
                counts={'forward':dict(Counter(r['candidate'] for r in forward)),
                        'reverse':dict(Counter(r['candidate'] for r in reverse))},
                left_unmatched=[r['id'] for r in reverse if r['candidate']=='缺失'],
                right_unmatched=[r['id'] for r in forward if r['candidate']=='缺失'],
                auto_merge=False)

def word_changes(before,after):
    """Compare the full XML and referenced media, including in-place manual formatting."""
    from crb_merge import describe,canonical,qn
    from patch_docx import sha,MAIN
    def snap(pkg):
        marked={p for block in pkg.book.values() for p in block}
        return dict(questions={key:describe(block,pkg) for key,block in pkg.book.items()},
                    images={key:[sha(pkg.blob(n)) for p in block for n in p.iter(qn('a:blip'))]
                            for key,block in pkg.book.items()},
                    rest=[sha(canonical(n)) for n in pkg.body
                          if n not in marked],
                    parts={k:sha(v) for k,v in pkg.parts.items() if k!=MAIN})
    a,b=snap(before),snap(after)
    old,new=a['questions'],b['questions']
    shared=old.keys()&new.keys()
    return dict(before_sha256=sha(before.raw),after_sha256=sha(after.raw),
                same_edition=before.title==after.title and bool(before.title),
                removed=sorted(old.keys()-shared),added=sorted(new.keys()-shared),
                modified=sorted(k for k in shared if old[k]!=new[k]),
                image_changes=changed(a['images'],b['images']),
                order_changed=[k for k in old if k in shared]!=[k for k in new if k in shared],
                other_xml_changed=a['rest']!=b['rest'],other_parts=changed(a['parts'],b['parts']),
                bookmarks=[len(old),len(new)],auto_merge=False)

def report(left,right):
    from crb_edit import read,ordinary,Package
    from crb_bank import load,index
    from crb_scan import digest
    files={}
    def guard(path):
        path=ordinary(path)
        require(path.is_file(),'读取普通文件')
        files[path]=digest(path)
        return path
    def read_rows(path):
        path=ordinary(path)
        src=load(guard(path/'source.json' if path.is_dir() else path))
        rows=src['items']
        if path.is_dir() and (path/'answers.json').exists():
            answers=index(load(guard(path/'answers.json'))['items'])
            require(answers.keys()==index(rows).keys(),'题答ID不对应，请核对两份来源')
            rows=[dict(q,**{k:a for k,a in answers[q['id']].items() if k in ANSWER and k not in q})
                  for q in rows]
        return src.get('course'),rows
    if any(p.suffix.lower()=='.docx' for p in (left,right)):
        result=word_changes(*[Package(read(guard(p),'.docx')) for p in (left,right)])
    else:
        old,a=read_rows(left);new,b=read_rows(right)
        require(not (old and new) or old==new,'课程不同，禁止自动对齐')
        result=compare_both(a,b)
    require(all(digest(ordinary(p))==h for p,h in files.items()),'资料在比对中有变化')
    result['files']={str(k):v for k,v in files.items()}
    return result
