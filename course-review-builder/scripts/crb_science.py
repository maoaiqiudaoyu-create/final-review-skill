"""Source-keyed verification shared by check, build, verify, review and delivery.
No generated Word or extracted Word text is accepted as an independent answer key.
"""
import ast, hashlib, json, math, re
from collections import defaultdict
from decimal import Decimal

def need(test, message):
    if not test: raise ValueError(message)

def fingerprint(item):
    return hashlib.sha256(json.dumps(item,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

# kg, m, s, A, temperature. Angles marked separately to avoid confusing a
# dimensionless number with a result that was explicitly requested in degrees.
D=(0,)*6
BASE={'':D,'1':D,'V':(1,2,-3,-1,0,0),'A':(0,0,0,1,0,0),'Ω':(1,2,-3,-2,0,0),
      's':(0,0,1,0,0,0),'Hz':(0,0,-1,0,0,0),'W':(1,2,-3,0,0,0),'J':(1,2,-2,0,0,0),
      'H':(1,2,-2,-2,0,0),'F':(-1,-2,4,2,0,0),'m':(0,1,0,0,0,0),
      'Pa':(1,-1,-2,0,0,0),'N':(1,1,-2,0,0,0),'kg':(1,0,0,0,0,0),
      '℃':(0,0,0,0,1,0),'rad':(0,0,0,0,0,1),'rad/s':(0,0,-1,0,0,1)}
UNITS={k:(1.,dim) for k,dim in BASE.items()}
for k,d in BASE.items():
    if k in ('','1','kg','℃','rad/s','rad'):continue
    for p,e in {'p':-12,'n':-9,'μ':-6,'µ':-6,'u':-6,'m':-3,'k':3,'M':6,'G':9}.items():
        UNITS[p+k]=(10.**e,d)
UNITS.update({'%':(.01,D),'με':(1e-6,D),'°':(math.pi/180,BASE['rad']),'°C':UNITS['℃'],'ohm':UNITS['Ω'],
              'rpm':(2*math.pi/60,BASE['rad/s']),'r/min':(2*math.pi/60,BASE['rad/s'])})
NUM=r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?'
UNIT='(?:'+'|'.join(map(re.escape,sorted((x for x in UNITS if x and x!='1'),key=len,reverse=True)))+')'
SCALAR=re.compile('('+NUM+r')\s*('+UNIT+r')?')
NAME=r'[a-zA-ZΑ-ωΔ][a-zA-ZΑ-ω_₀-₉ₐ-ₜ0-9]*(?:\[\d+\])?'
ASSIGN=re.compile(r'(?<![A-Za-zΑ-ω_0-9/.])('+NAME+r')\s*([=≈])(.+)')
SUP=str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺','0123456789-+')

def plain(text):
    return re.sub(r'×10([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)',lambda m:'e'+m[1].translate(SUP),
                  text.replace('−','-').replace('＝','=').replace('﹣','-')).strip()

def scalar(text):
    m=SCALAR.fullmatch(plain(text).rstrip('。；;'))
    if m is None:return None
    scale,dim=UNITS[m[2] or '']; number=Decimal(m[1])
    need(-300< number.as_tuple().exponent <300 and math.isfinite(float(number)*scale),'量值溢出')
    return (float(number)*scale,dim,scale*10**number.as_tuple().exponent,m[0])

def equivalent(want,got,label,approx=False,precision=None):
    need(want and got,label+' 缺少数值或单位')
    err=abs(want[0]-got[0])
    tol=max(abs(want[0]),abs(got[0]))*1e-12
    if approx:
        tol+=.5*max(want[2],got[2])
    need(want[1]==got[1],f'{label} 量纲不符，{want[3]} 与 {got[3]}')
    need(err<=tol and (want[0]==got[0] or want[0]*got[0]>0),
         f'{label} 结果不符，{want[3]} 与 {got[3]}')
    if precision is not None:need(got[2]<=precision*(1+1e-12),label+' 精度不足')

# A derivation can contain several independent assignments in one sentence.
# Retain a chain such as I=U/R=0.5 A, but never attach it to a preceding given.
CLAUSE=re.compile(r'[,，。:：;；、\n]|(?:可得|得到|算出|求得|则|且|得|对应|所以|因此|从而|代入后|于是)\s*(?=[0-9a-zA-ZΑ-ω±+(-])')
NEXT_ASSIGN=re.compile(r'\s+(?='+NAME+r'\s*[=≈])')

def bindings(lines):
    """Only final scalar terms of assignments. Never identify symbols by proximity."""
    out=defaultdict(list)
    for line in lines:
        for part in CLAUSE.split(plain(line)):
            # A unit in a formula, as in σ=Eε=... Pa=123.6 MPa, is not
            # a new variable. Split only after a complete scalar assignment.
            start=0
            ends=[(m.start(),m.end()) for m in NEXT_ASSIGN.finditer(part)]
            for end,next_start in ends+[(len(part),len(part))]:
                m=ASSIGN.search(part,start,end)
                if not m:continue
                value=scalar(re.split('[=≈]',m[3])[-1])
                if value:
                    out[m[1]].append((value,'≈' in m[0]))
                    start=next_start
    return out

def check_bindings(q,a):
    for check in q.get('checks',[]):run(check,q,a)
    if q['kind']!='计算':return
    full=bindings([a['answer'],*a['analysis']]); short=bindings([a['short'],*a.get('steps',[])])
    for var in full.keys() & short.keys():
        # A repeated symbol can be deliberately evaluated at several points.
        # Distinct cases require scoped records, not an arbitrary first match.
        if len({v[:2] for v,_ in full[var]})>1:continue
        ref,approx=full[var][0]
        for val,reduced in short[var]:
            equivalent(ref,val,'大纲与单页 '+var,approx or reduced)
    if 'expected' in q:
        expected=scalar(q['expected'])
        if expected:
            candidate=scalar(a['short'])
            if candidate is None:
                # An unlabelled reference cannot safely be matched to an arbitrary
                # number in a paragraph. Allow one explicit result in the summary.
                fields=bindings([a['short']])
                if len(fields)==1 and len(next(iter(fields.values())))==1:
                    candidate=next(iter(fields.values()))[0][0]
            equivalent(expected,candidate,'单页与核定结果')

def formula(expr,given):
    """Arithmetic on SI values and dimensions. Does not evaluate Python or call functions."""
    need(isinstance(expr,str) and len(expr)<=256,'式子超限')
    def visit(x):
        if isinstance(x,ast.Name):
            need(x.id in given,'公式包含未定义变量 '+x.id)
            z=scalar(given[x.id])
            need(z is not None,x.id+' 数值单位未知')
            return z[:2]
        if isinstance(x,ast.Constant) and type(x.value) in (int,float):return float(x.value),D
        if isinstance(x,ast.UnaryOp) and isinstance(x.op,(ast.USub,ast.UAdd)):
            n,dim=visit(x.operand)
            return (-n if isinstance(x.op,ast.USub) else n),dim
        need(isinstance(x,ast.BinOp),'公式含非算术表达式')
        a,A=visit(x.left);b,B=visit(x.right)
        if isinstance(x.op,(ast.Add,ast.Sub)):
            need(A==B,'加减量纲不同')
            return (a+b if isinstance(x.op,ast.Add) else a-b),A
        if isinstance(x.op,ast.Pow):
            need(B==D and b.is_integer() and abs(b)<=8,'只支持小整数次方')
            return a**b,tuple(int(b*i) for i in A)
        need(isinstance(x.op,(ast.Mult,ast.Div)),'公式运算符无效')
        sign=1 if isinstance(x.op,ast.Mult) else -1
        return (a*b if sign==1 else a/b),tuple(i+sign*j for i,j in zip(A,B))
    try:
        z,dim=visit(ast.parse(expr,mode='eval').body)
        need(math.isfinite(z),'结果溢出')
        return z,dim
    except (SyntaxError,ArithmeticError,OverflowError,RecursionError) as e:
        raise ValueError('公式不合法或越界 '+expr) from e

def arithmetic(check,q,a):
    var=check['variable']
    known=bindings([q['question']])
    for name,text in check['given'].items():
        if name in check.get('anchors',{}):
            anchor=check['anchors'][name]
            need(anchor and anchor in q['question'] and text in anchor,'题面已知量未绑定 '+name)
        else:
            need(known.get(name),'题面缺少赋值，需指定原件锚点 '+name)
            for actual,_ in known[name]:equivalent(scalar(text),actual,'原题变量 '+name)
    z,dim=formula(check['expression'],check['given'])
    expected=(z,dim,0.,str(z)+' SI')
    scale,unit_dim=UNITS[check['unit']]
    need(dim==unit_dim,'公式与要求的结果量纲不符')
    need(type(check['decimals'])==int and 0<=check['decimals']<=15,'精度字段无效')
    prec=scale*10.**(-check['decimals'])
    # Explicit substitutions use SI values. An equal final number cannot excuse
    # a wrong formula, swapped knowns, or an omitted scale factor.
    if check.get('substitution'):
        expected_tokens=re.sub(r'\b[a-zA-Z_][a-zA-Z_0-9]*\b',lambda m:repr(scalar(check['given'][m[0]])[0]),
                               check['expression'])
        def syntax(expr):
            try:node=ast.parse(expr,mode='eval')
            except SyntaxError as exc:raise ValueError('代入式无法解析') from exc
            for e in ast.walk(node):
                if isinstance(e,ast.Constant) and type(e.value) in (int,float):e.value=float(e.value)
            return ast.dump(node)
        need(syntax(expected_tokens)==syntax(check['substitution']),'代入与题目已知量不符')
    for label,lines in [('大纲',[a['answer'],*a['analysis']]),('单页',[a['short'],*a.get('steps',[])])]:
        if check.get('substitution'):
            s=''.join('。'.join(lines).split()).replace('×','*').replace('÷','/').replace('−','-')
            expression=var+'='+check['expression']+'='+check['substitution']
            need(''.join(expression.split()) in s,label+' 缺少完整公式或代入不符 '+var)
        values=bindings(lines).get(var,[])
        if not values and scalar(lines[0]):values=[(scalar(lines[0]),True)]
        need(values,'缺结果 '+var+' '+label)
        for val,_ in values:equivalent(expected,val,label+' '+var,True,prec)
    return {'variable':var,'SI':z,'dimension':dim,'tolerance':prec/2}

def run(spec,q,a,fig=None,cache=None):
    name=spec['module']
    try:
        if name=='formula':return arithmetic(spec,q,a)
        if name=='plc':
            from crb_science_plc import verify
        elif name in ('control','bode','locus','response','stability','slope','feedback'):
            from crb_science_control import verify
        elif name in ('theory','circuit','bridge','digital','analog','rectifier','motor','mcu','signals','strain','thermocouple'):
            from crb_science_domains import verify
        else:raise ValueError('未知专业核验模块 '+str(name))
        def calc(fn,*args):
            # Memoize raw arithmetic only. Proof predicates, projection and image checks always run.
            key=[name,q,spec,fn.__name__,args]
            return cache.memo('calculation',key,lambda:fn(*args)) if cache else fn(*args)
        return verify(spec,q,a,fig or {},calc)
    except (KeyError,TypeError,ValueError,ArithmeticError,IndexError,AssertionError) as e:
        raise ValueError(f'{name} 核验失败 {e}') from e

def review_regions(raw,review):
    """Bind observed label/arrow regions to exact decoded pixels, independently of the writer."""
    from io import BytesIO
    from PIL import Image
    im=Image.open(BytesIO(raw)).convert('RGB')
    need(list(im.size)==review['size'] and review['regions'],'图幅或区域记录不符')
    for label,region in review['regions'].items():
        x,y,x2,y2=region['bounds']
        need(0<=x<x2<=im.width and 0<=y<y2<=im.height,'标注框超界')
        actual=hashlib.sha256(im.crop((x,y,x2,y2)).tobytes()).hexdigest()
        need(actual==region['sha256'],'图形参数或方向变化 '+label)

def check_proofs(bank,data,cache=None):
    need(data.get('schema')==1 and data.get('course')==bank.course,'专业证明格式或课程不符')
    rows=data['items']
    need(rows.keys()==bank.q.keys(),'专业证明编号与题库不一致')
    report={}
    for key,q in bank.q.items():
        a=bank.a[key];row=rows[key]
        try:
            need(row['source']==bank.source['sources'][q['source']] and row['location']==q['loc'],'原件摘要或定位变化')
            need(sorted(i['path'] for i in q.get('images',[]))==sorted(r['path'] for r in row.get('figures',[])),
                 '题图与图像证据集合不符')
            for review in row.get('figures',[]):
                need(any(i['path']==review['path'] for i in q.get('images',[])),'图文归属错误')
                review_regions(bank.fig[review['path']],review)
            need(row['basis'] and row['scope'],'缺独立校验依据或边界')
            need(row['question_hash']==fingerprint(q),'原题、图示、选项或条件改变，重新核定')
            modules=[dict(module=s['module'],result=run(s,q,a,bank.fig,cache)) for s in row['checks']]
            need(modules,'缺独立核验记录')
            need(row['approved']==fingerprint(a),'校订后的口径或措辞已变化，须重新审阅')
            report[key]=dict(checks=modules,basis=row['basis'],scope=row['scope'])
        except (TypeError,KeyError,ValueError) as e:raise ValueError(key+' '+str(e)) from e
    return report
