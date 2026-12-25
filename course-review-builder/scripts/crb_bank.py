"""Join the independent, approved source list and answer cards by ID."""
import re, json, io
from pathlib import Path
from hashlib import sha256
from collections import Counter
from PIL import Image
from check_content import course_path, path_parts
from one_page import unique_fields, require
from crb_scan import norm, digest
from crb_text import canonical_math
from crb_science import check_bindings,check_proofs

KINDS='填空 选择 名词解释 简答 计算 作图 程序设计 综合应用 判断'.split()
ROOT=Path(__file__).resolve().parents[1]

def load(path):
    return json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique_fields)

def fingerprint(v):
    return sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def config(*layers):
    c=load(ROOT/'references/defaults.json')['layout']
    for layer in layers:
        if layer is None:continue
        require(isinstance(layer,dict) and not set(layer)-c.keys(),'布局字段不支持')
        c.update(layer)
    for key,(lo,hi) in dict(body=(5,10),heading=(7,15),line=(180,340),after=(0,60),
        gap=(80,450),margin=(160,1300),top=(100,1200),bottom=(130,1200),outline_body=(10,14)).items():
        require(type(c[key]) in (int,float) and lo<=c[key]<=hi,key+' 超出紧凑规格')
    for k,v in c.items():
        if k.endswith('_color') or k=='choice_cue':
            require(re.fullmatch('[A-Fa-f0-9]{6}',v),k)
            c[k]=v.upper()
            rgb=[int(v[j:j+2],16)/255 for j in (0,2,4)]
            luma=sum(w*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for x,w in zip(rgb,(.2126,.7152,.0722)))
            require(1.05/(.05+luma)>=3,k+' 与纸面反差太小')
    for key in ('body','heading','outline_body'):
        require((c[key]*2).is_integer() if isinstance(c[key],float) else True,'字号须为半磅倍数')
    for key in ('gap','margin','line','after','top','bottom'):require(type(c[key])==int,'间距须为整数')
    require(c['choice_cue']!=c['choice_color'] and all(c['cue_color']!=c[k+'_color'] for k in ['fill','judge','essay','steps']),'题答撞色')
    require(isinstance(c['font'],str) and c['font'].strip(),'中文字体')
    return c

def profile(root,course,override=None):
    pref=load(ROOT/'references/preferences.json')
    layers={'personal':pref['personal']['layout'],'course':pref['courses'].get(course,{}).get('layout',{})}
    log=course_path(root,'preference-events.json')
    if log.exists():
        from crb_preference import layers as history
        records=history(log,course)
        combined={}
        for level in ('personal','course'):
            combined[level]=layers[level]
            for group in [level,*(level+'/'+k for k in KINDS)]:
                if group in records:combined['feedback/'+group]=records[group]
        layers=combined
    for name,f in [('local','course-config.json'),('sample','sample-config.json')]:
        path=course_path(root,f)
        if path.exists():
            item=load(path)
            require(item.get('course',course)==course and 'layout' in item,'配置课程或字段不符')
            layers[name]=item['layout']
    layers['current']=override or {}
    return config(*layers.values()),set().union(*(set(d) for d in layers.values())),layers

def check_slots(question,slots,answer,brief,count=None):
    blanks=len(re.findall(r'[_＿]{2,}',question))
    require(isinstance(slots,list) and slots and len(slots)==(blanks or count),'空位数量不一致')
    if count is not None:require(count==len(slots),'独立空位数不一致')
    for text in [answer,brief]:
        tail=norm(text)
        for s in slots:
            word=norm(s)
            require(word,'空答案')
            # Consume repeated answers separately and reject e.g. 2 instead of −2.
            pat=re.escape(word)
            if re.match(r'\d',word):pat=r'(?<![\d.+-])'+pat
            if re.search(r'\d$',word):pat+=r'(?![\d.])'
            hit=re.search(pat,tail)
            require(hit,'空位未作答或顺序错误 '+s)
            tail=tail[hit.end():]

def index(rows):
    require(isinstance(rows,list) and rows,'缺少题目')
    m={r['id']:r for r in rows}
    require(len(m)==len(rows) and all(isinstance(k,str) and k.strip() for k in m),'重复或空 ID')
    return m

def anchor(course,uid):
    if re.fullmatch('q_[a-f0-9]{32}',uid):return uid
    return 'q_'+fingerprint([course,uid])[:32]

def material(q,a,sheet):
    if sheet:
        return [a['cue'],a['short'],a.get('note',''),*a.get('steps',[])]
    return [q['question'],*q.get('options',[]),a['answer'],*a['analysis']]

def contains(lines,word):
    """A protected value must occur in one field and must not be part of a larger number."""
    key=norm(word)
    if not key:return False
    pattern=re.escape(key)
    if key[0].isdigit():pattern=r'(?<![\d.-])'+pattern
    if key[-1].isdigit():pattern+=r'(?!\d|\.\d)'
    return any(re.search(pattern,norm(text)) for text in lines)

def check_pair(q,a):
    k=q['kind']
    for field in ('cue','short','answer','basis'):
        require(isinstance(a[field],str) and a[field].strip(),'缺字段 '+field)
    require(k in KINDS and q['loc'].strip() and q['question'].strip(),'题型、来源或题干缺失')
    require(not q.get('unresolved') and not a.get('unresolved'),'存在未决冲突')
    require(isinstance(a['analysis'],list) and a['analysis'] and all(s.strip() for s in a['analysis']),'缺解析')
    require(isinstance(a.get('steps',[]),list) and all(s.strip() for s in a.get('steps',[])),'步骤须分段')
    require(not re.fullmatch(r'[第题\s\d.、]+',a['cue']) and not re.match(r'^(?:第\d+题|选\d+|填\d+|简答\d+)[、.：\s]*$',a['cue']),'题眼不可辨')
    for t in material(q,a,True)+material(q,a,False):
        require(isinstance(t,str) and not re.search(r'[\x00-\x1f]|�|待补|待确认|嵌入对象待核|此处插入|答案省略|TODO',t),'有换行、损坏字符或占位文字')
    for eq in q.get('equations',[]):canonical_math(eq)
    require(isinstance(q.get('must'),list) and q['must'],'无独立保护点')
    short=norm(''.join(material(q,a,True)))
    full=norm(''.join(material(q,a,False)))
    for word in q['must']:
        require(all(contains(material(q,a,mode),word) for mode in (True,False)),'遗漏保护点 '+word)
    for word in q.get('answer_must',[]):
        require(contains([a['answer'],*a['analysis']],word) and
                contains([a['short'],a.get('note',''),*a.get('steps',[])],word),'答案或步骤缺少 '+word)
    for word in q.get('forbid',[]):
        require(norm(word) not in short,'错误压缩 '+word)
    for word in q.get('cue_must',[]):
        require(norm(word) in norm(a['cue']),'题眼缺少区分条件 '+word)
    if k=='选择':
        opts=q['options']
        require(len({norm(opt[2:]) for opt in opts})==len(opts) or q.get('duplicate_option_evidence'),'重复选项未核')
        require(2<=len(opts)<=26 and re.fullmatch('[A-Z]+',q['letter']),'缺选项或答案字母')
        letters='ABCDEFGHIJKLMNOPQRSTUVWXYZ'[:len(opts)]
        selected=q['letter']
        require(len(set(selected))==len(selected) and set(selected)<=set(letters),'选项字母越界')
        for letter,opt in zip(letters,opts):
            require(re.match(re.escape(letter)+r'[.、．)）]\s*\S',opt),letter+' 选项缺损')
            if letter in selected:
                value=norm(opt[2:]).rstrip('。；')
                require(value and value in norm(a['answer']) and value in norm(a['short']),'选项文字与字母不一致 '+letter)
        if len(selected)==1:
            expected=norm(opts[ord(selected)-65][2:]).rstrip('。；')
            require(all(norm(a[field]).rstrip('。；')==expected for field in ('answer','short')),'选择答案应只写对应文字，解释放解析或 note')
    if k=='判断':
        require(a['short'][0] in '√×' and a['short'][0]==a['answer'][0],'判断标志冲突')
        if 'verdict' in q:require(q['verdict']==a['answer'][0],'判断与独立核定标志冲突')
    if k in ('计算','程序设计','作图'):
        require(a.get('steps') and len(short)>17,'缺解题过程')
    if k=='简答':require(len(norm(a['short']+''.join(a.get('steps',[]))))>=10,'简答缺得分点')
    if k=='填空' or 'slots' in q:
        check_slots(q['question'],q.get('slots'),a['answer'],a['short'],q.get('slot_count'))
    if 'expected' in q:
        require(norm(q['expected'])==norm(a['answer']),'与独立答案不一致')
    check_bindings(q,a)
    for step in q.get('require_steps',[]):
        require(any(norm(step) in norm(s) for s in a.get('steps',[])),'遗漏步骤 '+step)
    if k=='程序设计':
        addresses=set(re.findall(r'(?<![A-Z])%?([IQ]\d+\.\d+)',q['question']))
        require(all(x in short for x in addresses),'程序遗漏 I/O')
        require(not addresses or re.search('AND|OR|SET|TON|CTU|SFC|复位|指令|自锁',short),'程序缺少实际指令')
    for field in ('original','exam','professional'):
        if field in a:require(a[field]['value'] and a[field]['basis'],'口径缺来源')
    if a.get('conflict'):
        require(a.get('decision') and a.get('professional') and (a.get('original') or a.get('exam')),'分歧缺独立校订或裁决')
        require(q.get('dual_terms') and all(norm(t) in short and norm(t) in full for t in q['dual_terms']),'争议条件未同时保留')

class Bank:
    def __init__(self,root,override=None,cache=None):
        self.root=root.resolve(strict=True)
        self.source=load(course_path(self.root,'source.json'))
        self.answers=load(course_path(self.root,'answers.json'))
        self.course=self.source['course']
        require(path_parts(self.course) and '/' not in self.course and len(self.course)<90,'课程名称不合法')
        self.q=index(self.source['items'])
        self.a=index(self.answers['items'])
        require(self.a.keys()==self.q.keys(),'题集差异 '+str(self.a.keys()^self.q.keys()))
        self.counts=dict(Counter(q['kind'] for q in self.q.values()))
        require(self.counts==self.source.get('counts'),'须独立提供各题型的实际预期题数')
        require(not self.source.get('unresolved'),'原题范围未决')
        self.fig={}
        self.ids={uid:anchor(self.course,uid) for uid in self.q}
        require(len(set(self.ids.values()))==len(self.q),'书签冲突')
        self.cues=set()
        seen=set()
        for uid,q in self.q.items():
            a=self.a[uid]
            try:
                require(re.fullmatch('[0-9a-f]{64}',self.source['sources'][q['source']]),'来源未登记')
                check_pair(q,a)
                source_key=self.source['sources'][q['source']],norm(q['loc']),norm(q['question'])
                require(source_key not in seen,'同一来源位置重复收录原题')
                seen.add(source_key)
                key=q['kind'],norm(a['cue'])
                require(key not in self.cues,'题眼重复，补回区分条件')
                self.cues.add(key)
                for f in q.get('images',[]):
                    p=course_path(self.root,f['path'])
                    require(p.suffix.lower()=='.png' and 20<=f['width']<=177 and type(f['compact'])==bool,'图件规格')
                    raw=p.read_bytes()
                    require(sha256(raw).hexdigest()==f['sha256'],'图片错配')
                    im=Image.open(io.BytesIO(raw))
                    require(im.format=='PNG','只收已审 PNG')
                    im.verify()
                    self.fig[f['path']]=raw
            except (ValueError,KeyError,TypeError) as e:raise ValueError(f'{uid} {e}') from e
        self.cfg,self.locked,self.layers=profile(self.root,self.course,override)
        self.rev=fingerprint([self.source,self.answers,self.cfg,self.layers])
        proof_path=course_path(self.root,'proofs.json')
        self.proofs={}
        if proof_path.exists():
            evidence=load(proof_path)
            self.proofs=check_proofs(self,evidence,cache)
            self.rev=fingerprint([self.rev,evidence])
        elif self.source.get('require_proofs'):
            raise ValueError('声明了独立核验但缺 proofs.json')
        self.breaks=self.answers.get('break_before',[])
        custom=self.answers.get('sheet_order')
        if custom is not None:
            require(isinstance(custom,list) and len(custom)==len(self.q) and set(custom)==set(self.q),'单页顺序必须恰好包含所有题目一次')
            seq=[KINDS.index(self.q[k]['kind']) for k in custom]
            require(seq==sorted(seq),'单页顺序打散了题型')
        order=self.order(True)
        policy=load(ROOT/'references/preferences.json')['courses'].get(self.course,{}).get('fixed_sheet')
        if policy and self.counts==policy['counts'] and fingerprint(self.source['sources'])==policy['source_set'] and 'sample' not in self.layers:
            cuts=[[u for u in order if self.q[u]['kind']==kind][n-1] for kind,n in policy['start_columns']]
            require(not self.breaks or self.breaks==cuts,'核定原题组的分栏发生变化')
            self.breaks=cuts
        require(len(set(self.breaks))==len(self.breaks)<=2 and all(u in order[1:] for u in self.breaks)
                and sorted(self.breaks,key=order.index)==self.breaks,'分栏点不合法')

    def order(self,sheet):
        if sheet and 'sheet_order' in self.answers:return self.answers['sheet_order'].copy()
        keys=KINDS if sheet else list(self.counts)
        return [i for k in keys for i,q in self.q.items() if q['kind']==k]

    def trace(self):
        return {u:dict(bookmark=self.ids[u],source=q['source'],loc=q['loc'],kind=q['kind'],
                       answer_basis=self.a[u]['basis'],layers={f:self.a[u].get(f) for f in ('original','exam','professional')},
                       content=fingerprint([q,self.a[u]])) for u,q in self.q.items()}

    def verify_sources(self,paths):
        found={digest(p) for p in paths if p.is_file() and not p.is_symlink()}
        return [k for k,v in self.source['sources'].items() if v not in found]
