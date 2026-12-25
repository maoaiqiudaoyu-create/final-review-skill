"""Test findability with shuffled anonymous cues, independent lookup keys, no answer text."""
import re, random, math
from collections import Counter
from crb_scan import norm
from crb_bank import fingerprint,load
from check_content import course_path
from one_page import require

def grams(s):
    s=norm(s).casefold()
    pieces=re.findall(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.]\d+)?|[±ζωπδ%<>≤≥√∑∫]',s)
    return {chunk[i:i+2] for chunk in pieces if len(chunk)>1 for i in range(len(chunk)-1)} | set(pieces)

def blind(b):
    keys=course_path(b.root,'cue-keys.json')
    mapping=load(keys) if keys.exists() else {}
    if keys.exists():require(set(mapping)==set(b.q),'独立检索词与原题集不一致')
    cards=[(i,q['kind'],re.sub(r'^\s*(?:第\s*\d+\s*题|\d{1,4}\s*[、.．](?!\d))\s*','',b.a[i]['cue'])) for i,q in b.q.items()]
    random.Random(fingerprint([b.source,'anonymous'])).shuffle(cards)
    deck=[(k,s,grams(s)) for _,k,s in cards]
    freq=Counter(t for _,_,ts in deck for t in ts)
    weight={t:math.log((len(deck)+1)/n)+1 for t,n in freq.items()}
    pending=[]; tests={}
    for i,q in b.q.items():
        terms=mapping.get(i,q.get('lookup',[]))
        query=grams(q['question'])
        candidates=[j for j,(kind,_,_) in enumerate(deck) if kind==q['kind']]
        if terms:
            require(isinstance(terms,list) and all(isinstance(t,str) and all(t.split('|')) for t in terms),'检索条件须逐项给出')
            ids=[j for j in candidates if all(any(norm(t) in norm(deck[j][1]) for t in term.split('|')) for term in terms)]
            require(len(ids)==1 and cards[ids[0]][0]==i,'题眼反查失败，须补充关键条件 '+i)
            tests[i]={'by':'independent-key','matched':True}
        else:
            scores=sorted([(sum(weight[t] for t in deck[j][2]&query)/max(1,len(deck[j][2]))**.55,j) for j in candidates],reverse=True)
            best=scores[0][0]
            ok=(best>0 and cards[scores[0][1]][0]==i and (len(scores)==1 or scores[1][0]<best*.92))
            tests[i]={'by':'similarity-only','matched':ok,'top':[cards[j][0] for _,j in scores[:3]]}
            if not ok:pending.append(i)
    return dict(test=tests,unresolved=pending,keys=fingerprint(mapping),authoritative=bool(mapping))

def quality(b,config,breaks,retrieval):
    from crb_layout import estimate,weight
    order=b.order(True)
    heights=[];column=0;split=0
    width=(11906-2*config['margin']-2*config['gap'])/60
    long=[];similar=[];figures=0;equations=0
    for n,i in enumerate(order):
        q,a=b.q[i],b.a[i]
        if i in breaks:
            heights.append(round(column,2));column=0
            if n and b.q[order[n-1]]['kind']==q['kind']:
                split+=1
                if grams(a['cue'])&grams(b.a[order[n-1]]['cue']):similar.append(i)
        column+=estimate(b,i,config)
        figures+=sum(f['compact'] for f in q.get('images',[]))
        equations+=len(q.get('equations',[]))
        if q['kind'] in ('选择','填空') and weight(a['cue']+a['short']+a.get('note','')+'→')*config['body']>width:long.append(i)
    heights.append(round(column,2))
    return dict(estimated_height=heights,estimated_wrapped=long,split_groups=split,similar_at_cut=similar,
                pictures=figures,formulas=equations,findability_review=retrieval['unresolved'],
                risk=round(split+.25*len(similar)+.05*len(long),2))
