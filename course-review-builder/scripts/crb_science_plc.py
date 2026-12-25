"""Finite PLC scan model for instructional logic. Explicit symbolic I/O, ideal timers, no device access."""
import ast, re, itertools
from crb_science import need

ADDR=r'(?:[IQMS]\d+\.\d+|[TC]\d+\.(?:Q|CV))'
WRITE=re.compile(r'^([QMS]\d+\.\d+)\s*=\s*(.+)$')
TIMER=re.compile(r'^TON\s+(T\d+)\s+IN\s*=\s*(.+?)[，,]\s*PT\s*=\s*T#(\d+)(ms|s)$')
COUNT=re.compile(r'^CTU\s+(C\d+)\s+CU\s*=\s*(.+?)[，,]\s*PV\s*=\s*(\d+)[，,]\s*R\s*=\s*(.+)$')

def expression(text,env):
    """Boolean AND/OR/NOT and integer comparisons. Reject unbound tags."""
    def address(m):
        k=m[0]
        need(k in env,'未声明的点位 '+k)
        return str(int(env[k]))
    need(0<len(text)<=300,'布尔式长度无效')
    t=re.sub(ADDR,address,text)
    t=re.sub(r'\b(AND|OR|NOT)\b',lambda m:m[0].lower(),t)
    def test(x):
        if isinstance(x,ast.Constant) and type(x.value)==int:return x.value
        if isinstance(x,ast.BoolOp):
            vals=[test(a) for a in x.values]
            need(all(v in (0,1) for v in vals),'非位输入须先比较')
            return (all if isinstance(x.op,ast.And) else any)(vals)
        if isinstance(x,ast.UnaryOp) and isinstance(x.op,ast.Not):return not test(x.operand)
        if isinstance(x,ast.Compare) and len(x.ops)==1:
            a=test(x.left);b=test(x.comparators[0])
            return {ast.Gt:a>b,ast.GtE:a>=b,ast.Lt:a<b,ast.LtE:a<=b,ast.Eq:a==b,ast.NotEq:a!=b}[type(x.ops[0])]
        raise ValueError('无法解释的布尔表达式')
    try:
        result=test(ast.parse(t.strip(),mode='eval').body)
        need(result in (0,1),'输出不是位值')
        return int(result)
    except (SyntaxError,RecursionError,KeyError) as exc:raise ValueError('无效指令 '+text) from exc

def compile_rows(lines):
    program=[]; targets=set()
    for line in lines:
        t=line.strip()
        m=TIMER.fullmatch(t)
        if m:
            block=('TON',m[1],m[2],int(m[3])*(1000 if m[4]=='s' else 1))
            need(block[-1]>0,'定时器预置不合法')
        elif (m:=COUNT.fullmatch(t)):block=('CTU',m[1],m[2],int(m[3]),m[4])
        elif (m:=WRITE.fullmatch(t)):block=('OUT',m[1],m[2])
        elif re.match(r'^(?:TON\s+T\d+\s+IN|CTU\s+C\d+\s+CU|[QM]\d+\.\d+\s*=)',t):
            raise ValueError('未识别指令 '+line)
        else:continue
        need(block[1] not in targets,'多重赋值未覆盖')
        targets.add(block[1]);program.append(block)
    need(program,'无指令')
    return program

def simulate(program,inputs,outputs,scenario,steps=None):
    state={k:0 for k in outputs}
    counters={}; active_since={}; previous={}; history=[]
    for op,k,*args in program:
        if op=='OUT':state[k]=0
        else:state[k+'.Q']=0
        if op=='CTU':state[k+'.CV']=0
    if steps:
        need(all(s['ms']>0 for s in steps['active'][:-1]),'步定时须为正')
        current=0; since=0
    last=-1
    for ms,mask in scenario:
        need(type(ms)==int and ms>=last and ms>=0 and len(mask)==len(inputs) and set(mask)<={'1','0'},'扫描时间或输入错误')
        last=ms
        state.update({k:int(v) for k,v in zip(inputs,mask)})
        if steps:
            if not state[steps['permit']]:current=0;since=ms
            elif not current and state[steps['start']]:current=1;since=ms
            elif 0<current<len(steps['active']) and ms-since>=steps['active'][current-1]['ms']:
                current+=1;since=ms
            for i,k in enumerate([steps['initial'],*[s['step'] for s in steps['active']]]):state[k]=int(i==current)
        for op,k,expr,*params in program:
            yes=expression(expr,state)
            if op=='OUT':state[k]=yes
            elif op=='TON':
                if not yes:active_since.pop(k,None)
                state[k+'.Q']=int(yes and ms-active_since.setdefault(k,ms)>=params[0])
            elif op=='CTU':
                if expression(params[1],state):counters[k]=0
                elif yes and not previous.get(k,0):counters[k]=counters.get(k,0)+1
                previous[k]=yes
                state[k+'.CV']=counters.get(k,0)
                state[k+'.Q']=int(state[k+'.CV']>=params[0])
            else:raise ValueError('未支持的 PLC 指令')
        history.append({'outputs':''.join(str(state[k]) for k in outputs),'state':dict(state)})
    return history

def truth(inputs,text):
    need(len(inputs)<=10 and len(set(inputs))==len(inputs),'真值表点位过多或重复')
    return {''.join(map(str,x)):expression(text,dict(zip(inputs,x))) for x in itertools.product([0,1],repeat=len(inputs))}

def verify(spec,q,a,fig,calc):
    ins,outs=spec['inputs'],spec['outputs']
    need(ins and outs and len(set(ins+outs))==len(ins+outs),'I/O 分配冲突')
    need(set(re.findall(r'[IQ]\d+\.\d+',q['question']))==set(ins+outs),'I/O 与题面不符')
    programs=[compile_rows(source) for source in (a['analysis'],a['steps'])]
    need(programs[0]==programs[1],'大纲与单页指令、地址或顺序不同')
    program=programs[0]
    need({x[1] for x in program if x[1].startswith('Q')}==set(outs),'输出点位不全')
    need(set(re.findall(r'I\d+\.\d+',str(program)))<=set(ins),'输入点位未授权')
    sfc=spec.get('steps')
    if sfc:
        for src in (a['analysis'],a['steps']):
            s=''.join(''.join(src).split())
            for x in sfc['active'][:-1]:
                need('T#'+str(x['ms']//1000)+'s' in s,x['step']+' 定时不符')
            for x in ('首次扫描',sfc['initial'],sfc['permit']+'=1','RESET','SET',sfc['start']):
                need(x in s,'SFC 缺少转换、互锁或初始化 '+x)
    # Compare the exact interlock truth table, even for states outside normal traces.
    bools={p[1]:p[2] for p in program if p[0]=='OUT'}
    for row in spec.get('truth',[]):
        table=calc(truth,row['vars'],bools[row['output']])
        need(''.join(str(table[x]) for x in sorted(table))==row['bits'],'互锁真值表错误 '+row['output'])
    checks=[]
    for case in spec['cases']:
        scenario=[x[:2] for x in case]
        actual=calc(simulate,program,ins,outs,scenario,sfc)
        for i,(audit,target) in enumerate(zip(actual,case)):
            need(audit['outputs']==target[2],f'扫描 {i} 时刻 {target[0]}ms，应为 {target[2]} 实为 '+audit['outputs'])
            for k,want in (target[3] if len(target)>3 else {}).items():
                need(audit['state'][k]==want,f'{k} 状态、复位或边沿错，扫描 {i}')
            for left,right in spec.get('exclusive',[]):
                need(not (audit['state'][left] and audit['state'][right]),'互锁同时吸合')
        checks.append(len(actual))
    need(checks and all(checks),'无有效扫描')
    return dict(scans=sum(checks),sequences=len(checks),truth_tables=len(spec.get('truth',[])),
                instructions=[x[0] for x in program],io=ins+outs,hardware=False)
