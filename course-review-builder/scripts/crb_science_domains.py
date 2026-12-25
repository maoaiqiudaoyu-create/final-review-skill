"""Small, explicitly scoped subject models. Pass an independent model before generating either version."""
from itertools import product
from math import pi, sin, cos
import re
from crb_science import need,bindings,equivalent,UNITS,plain,scalar

def bridge(volts,resistors):
    """Unloaded, left midpoint minus right midpoint. Arm order TL, BL, TR, BR."""
    a,b,c,d=resistors
    need(min(a,b,c,d)>0,'桥臂电阻须正')
    return volts*(b/(a+b)-d/(c+d))

def bridge_small_signal(active):
    need(active in [1,2,4],'只支持单臂、邻臂差动或全桥')
    patterns={1:[0,1,0,0],2:[-1,1,0,0],4:[-1,1,1,-1]}
    def f(s):return bridge(1,[1+s*k for k in patterns[active]])
    h=1e-5
    return (f(h)-f(-h))/(2*h)

def convolution(x,h):
    need(x and h and len(x)*len(h)<=1000000,'离散卷积为空或超限')
    return [sum(x[i]*h[n-i] for i in range(max(0,n-len(h)+1),min(n+1,len(x)))) for n in range(len(x)+len(h)-1)]

def digital(variables,tree):
    """Complete truth table over a declarative gate tree. Rows ordered binary 00…0 to 11…1."""
    need(len(set(variables))==len(variables) and 1<=len(variables)<=10,'变量不合法')
    def gate(node,state,depth):
        need(depth<30,'逻辑嵌套过深')
        if isinstance(node,str):return state[node]
        op,*children=node;vs=[gate(c,state,depth+1) for c in children]
        if op=='NOT':
            need(len(vs)==1,'NOT 只可有一个输入')
            return 1-vs[0]
        need(len(vs)==2,'只支持二输入逻辑门')
        a,b=vs
        return {'AND':a&b,'OR':a|b,'XOR':a^b,'NOR':1-(a|b),'NAND':1-(a&b)}[op]
    return ''.join(str(gate(tree,dict(zip(variables,values)),0)) for values in product((0,1),repeat=len(variables)))

def model(name,p):
    """Physical inputs and outputs in the units stated below. Clamp nothing silently."""
    if name=='circuit':
        volts,ohms=p;need(ohms>0,'电阻须正')
        return {'I':volts/ohms,'P':volts**2/ohms}
    if name=='bridge':return {'Uo':bridge(*p)}
    if name=='analog':
        vin,rin,rf,limit=p
        need(min(rin,rf,limit)>0 and abs(vin*rf/rin)<limit,'超出理想反相线性放大区')
        return {'Uo':-vin*rf/rin,'Av':-rf/rin}
    if name=='motor':
        hz,pairs,speed=p
        need(hz>0 and type(pairs)==int and pairs>0,'频率或极对数无效')
        sync=60*hz/pairs
        need(0<=speed<=sync,'限正转异步电动状态')
        return {'ns':sync,'slip':(1-speed/sync)*100}
    if name=='rectifier':
        peak,resistance=p;need(min(p)>0,'峰值和电阻须正')
        return {'Ud':2*peak/pi,'Id':2*peak/(pi*resistance)}
    if name=='mcu':
        clock,divider,t,bits=p
        need(all(x>0 for x in p) and type(bits)==int and bits<=32 and type(divider)==int,'计时器参数无效')
        n=clock*t/divider
        need(abs(n-round(n))<1e-8 and 1<=round(n)<=2**bits,'计数超限或无法整除')
        return {'ticks':round(n),'reload':2**bits-round(n)}
    if name=='thermocouple':
        measured,cold,t1,e1,t2,e2=p
        total=measured+cold
        need(e1<e2 and t1<t2 and e1<=total<=e2,'表格不单调或禁止外推')
        return {'E':total,'t':t1+(t2-t1)*(total-e1)/(e2-e1)}
    if name=='strain':
        L,E,R,K,micro=p
        need(min(L,E,R)>0 and abs(K*micro)*1e-6<.01,'限小应变线弹性近似')
        return {'ΔL':L*micro/1000,'σ':E*micro*1e-12,'ratio':K*micro*1e-6,'ΔR':R*K*micro*1e-6}
    raise ValueError('未注册模型')

def theory(s,q,a):
    """Bind approved facts to their roles. No keyword score, no unsupported semantic verdict."""
    mode=s['type']
    if mode=='choice':
        text=q['options'][ord(s['key'])-65][2:].strip()
        need(q['letter']==s['key'] and all(a[k].strip().rstrip('。')==text.rstrip('。') for k in ('answer','short')),
             '选项和独立答案不一致')
    elif mode=='judge':
        need(all(a[k].startswith(s['key']) for k in ('answer','short')),'判断口径不符')
    elif mode=='fill':
        # check_slots in the bank binds each value in both versions, in original order.
        need(q['slots']==s['key'],'独立逐空答案有差异')
    elif mode=='rubric':
        # Human-reviewed equivalent expressions per point and projection.
        for version,visible in (('outline',[a['answer'],*a['analysis']]),('sheet',[a['short'],*a.get('steps',[])])):
            need(s['points'],'缺独立得分点')
            for point in s['points']:
                need(point['claim'] and point[version] and all(x and x in visible for x in point[version]),
                     version+' 重新核对语义 '+point['claim'])
    else:raise ValueError('未知理论题类型')
    return {'type':mode,'approval':'reference-bound','points':[x['claim'] for x in s.get('points',[])]}

def verify(s,q,a,fig,calc):
    name=s['module'];p=s.get('parameters',[])
    if name=='theory':return theory(s,q,a)
    views=[[a['answer'],*a['analysis']],[a['short'],*a.get('steps',[])]]
    if name=='digital':
        bits=calc(digital,*p)
        need(all(bits in v for v in views),'逻辑真值表不符')
        return {'bits':bits}
    if name=='signals':
        x,h,start=p
        arr=calc(convolution,x,h)
        for lines in views:
            rows=bindings(lines)
            for i,n in enumerate(arr,start):
                key=f'y[{i}]'
                need(key in rows and all(v[0]==n and v[1]==UNITS[''][1] for v,_ in rows[key]),f'{key} 卷积样值不符')
        return {'origin':start,'values':arr}
    if name=='bridge' and s.get('linearized'):
        coeff=[calc(bridge_small_signal,i) for i in (1,2,4)]
        need(q['slots']==[f'U/{round(1/i)}' if i<.75 else 'U' for i in coeff],'电桥接线或系数错误')
        return {'first_order':coeff}
    vals=calc(model,name,p)
    if name=='strain':
        for v in views:
            assignment=re.findall(r'ΔR/R=[^，。]+',plain(''.join(''.join(v).split())))
            need(assignment and all(abs(scalar(t.split('=')[-1])[0]-vals['ratio'])<1e-10 for t in assignment),'应变电阻比错误')
    if name=='thermocouple':
        for lines in views:
            need(any(('='+f"{vals['E']:.3f}mV") in t.replace(' ','') for t in lines),'冷端补偿值或精度错误')
    need(s.get('bind'),'缺模型与题答的映射')
    for lines in views:
        mapping=bindings(lines)
        for key,(unit,precision) in s['bind'].items():
            scale,dim=UNITS[unit]
            target=(vals[key]*scale,dim,0,str(vals[key])+' '+unit)
            need(key in mapping,'缺变量 '+key)
            for val,_ in mapping[key]:
                equivalent(target,val,key,True,scale*10**-precision)
    return vals
