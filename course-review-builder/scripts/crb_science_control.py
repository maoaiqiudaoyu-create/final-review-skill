"""Control-engineering checks on explicit models. No inference of missing signs or feedback taps."""
import math, re, io, ast
import numpy as np
from crb_science import bindings, need, scalar, equivalent, UNITS, plain, formula

def response(percent,tp):
    """Unit negative feedback K/[s(Ts+1)]. Times are SI seconds, tr is first crossing."""
    need(0<percent<100 and tp>0,'只适用于欠阻尼且峰值时间为正')
    decay=-math.log(percent/100)/tp
    wd=math.pi/tp
    w=math.hypot(decay,wd)
    z=decay/w
    return dict(T=1/(2*decay),K=w*w/(2*decay),tr=(math.pi-math.acos(z))/wd,
                ζ=z,ts3=3/decay,ts35=3.5/decay,ts4=4/decay,**{"ωₙ":w})

def bode(gain,zero,pole):
    """K(1+z*s)/(s*(1+p*s)), z,p time constants."""
    need(min(gain,zero,pole)>0 and zero!=pole,'需正增益及两个不同的左半平面折点')
    b=1-(gain*zero)**2
    wc=math.sqrt((math.hypot(b,2*pole*gain)-b)/(2*pole*pole))
    gjw=gain*(1+1j*zero*wc)/(1j*wc*(1+1j*pole*wc))
    need(abs(abs(gjw)-1)<1e-8,'未能稳定求得幅值交越')
    return {'ωc':wc,'γ':180+math.degrees(math.atan2(gjw.imag,gjw.real)),
            'zero':1/zero,'pole':1/pole,'slope':[-20,-40 if pole>zero else 0,-20]}

def routh(coeff):
    """Finite real polynomials with no singular row. Refuse to infer a sign at singularities."""
    need(1<len(coeff)<=32 and all(math.isfinite(x) for x in coeff) and coeff[0]!=0,'多项式系数不合法')
    p=np.zeros((len(coeff),(len(coeff)+1)//2+1),dtype=float)
    p[0,:len(coeff[::2])]=coeff[::2]
    p[1,:len(coeff[1::2])]=coeff[1::2]
    eps=max(map(abs,coeff))*1e-12
    for i in range(2,len(coeff)):
        need(abs(p[i-1,0])>eps,'劳斯首项接近零，检查虚轴根或用辅助多项式')
        p[i,:-1]=p[i-2,1:]-(p[i-2,0]/p[i-1,0])*p[i-1,1:]
    first=p[:,0].tolist()
    need(min(map(abs,first))>eps,'劳斯特殊行须另核')
    roots=np.roots(coeff)
    changes=sum(a*b<0 for a,b in zip(first,first[1:]))
    need(not any(abs(r.real)<1e-9 for r in roots) and changes==sum(r.real>0 for r in roots),
         '劳斯与直接求根不一致或有近虚轴根')
    return dict(first=first,rhp=changes,stable=not changes)

def locus(a,b):
    """K/[s(s+a)(s+b)], K positive."""
    need(0<a<b,'需相异负实极点及一个原点极点')
    den=[1,a+b,a*b,0]
    points=[x.real for x in np.roots(np.polyder(den)) if -a<x.real<0 and abs(x.imag)<1e-10]
    need(len(points)==1,'分离点无唯一解')
    x=float(points[0]);kg=(a+b)*a*b
    need(routh([*den[:-1],kg*.99])['stable'] and routh([*den[:-1],kg*1.01])['rhp']==2,'交点边界不符')
    return {'break':x,'break_gain':float(-np.polyval(den,x)),'cross_gain':kg,'imag':math.sqrt(a*b),
            'centroid':-(a+b)/3,'angles':[60,180,300]}

def closed_type2(gain,t1,t2,forcing):
    """G=K/[s²(1+t1*s)(1+t2*s)], r(t)=a+b*t+c*t²/2."""
    need(min(gain,t1,t2)>0 and len(forcing)==3 and forcing[-1]!=0,'模型或抛物项无效')
    den=[t1*t2,t1+t2,1,0,gain]
    status=routh(den)
    need(all(abs(np.polyval(forcing,r))>1e-8 for r in np.roots(den) if r.real>=0),'需另核极零消去')
    return dict(status,formal=forcing[-1]/gain,converges=status['stable'])

def nodal(edges,source,target,known):
    """Linear equations y=sum(k*x). Keep disconnected or singular systems unresolved."""
    nodes=sorted({y for x,y,k,sign in edges})
    need(source not in nodes and target in nodes and 1<=len(nodes)<=128,'输入输出节点不合法')
    A=np.eye(len(nodes));v=np.zeros(len(nodes))
    for x,y,k,sign in edges:
        need(sign in (-1,1),'反馈符号无效')
        mult=sign*(1. if k=='1' else known[k]);i=nodes.index(y)
        if x==source:v[i]+=mult
        else:A[i,nodes.index(x)]-=mult
    need(np.linalg.cond(A)<1e10,'奇异回路')
    return float(np.linalg.solve(A,v)[nodes.index(target)])

def proof_feedback(spec,pages):
    # Compare a visible expression against a node model with distinct, nonconstant samples.
    symbols=spec['symbols']; envs=[]
    need(1<=len(symbols)<=40 and len(set(symbols))==len(symbols),'增益符号不合法')
    for view in pages:
        for eq in spec['equations']:
            need(eq['display'] in view,'图文式不符 '+eq['display'])
    for i in range(1,13):
        known={k:.11+((i*i*13+31*n+7*i*n)%83)/107 for n,k in enumerate(symbols)}
        ref=nodal(spec['edges'],spec['input'],spec['output'],known)
        values={k:str(v) for k,v in known.items()}
        for eq in spec['equations']:
            expression=eq['display']
            # Explicit dot-free subscripts and single-letter factors. Preserve the symbol map.
            parts=re.findall(r'[A-ZΦ][₀-₉]*|[0-9]+|[()+*/-]',expression)
            need(''.join(parts)==expression,'闭环式需要显式因子')
            tokens=[]
            for j,s in enumerate(parts):
                if j and parts[j-1] not in '+-*/(' and s not in '+-*/)':tokens.append('*')
                tokens.append(s.translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉','0123456789')))
            val,_=formula(''.join(tokens),values)
            need(eq['name'] not in values,'重定义节点')
            values[eq['name']]=str(val)
        need(math.isclose(ref,val,abs_tol=1e-10,rel_tol=1e-10),'结构图取样点、符号或化简结果不符')
        envs.append(ref)
    return {'independent_node_tests':len(envs),'range':[min(envs),max(envs)]}

def check_plot(raw,model,result,params,cal):
    """Verify source pixels against independent samples. Calibration is in source pixel units."""
    from PIL import Image
    im=np.asarray(Image.open(io.BytesIO(raw)).convert('RGB'),dtype=np.int16)
    height,width=im.shape[:2]
    need([width,height]==cal['size'],'图幅或比例变化')
    total=0
    def hit(x,y,color=(19,90,151),radius=4):
        nonlocal total
        x=int(round(x));y=int(round(y))
        need(0<=x<width and 0<=y<height,'图坐标越界')
        area=im[max(0,y-radius):y+radius+1,max(0,x-radius):x+radius+1]
        need(np.any(np.max(abs(area-color),axis=-1)<=12),f'曲线或方向不符 ({x},{y})')
        total+=1
    origin_x,origin_y=cal['origin'];sx,sy=cal['scale']
    if model=='bode':
        gain,z,p=params
        for w in [*np.geomspace(*cal['limits'],31),result['ωc'],1/z,1/p]:
            mag=20*math.log10(abs(gain*(1+1j*z*w)/(1j*w*(1+1j*p*w))))
            hit(origin_x+sx*math.log10(w),origin_y-sy*mag)
    elif model=='locus':
        a,b=params
        for real in (0,-a,-b): hit(origin_x+sx*real,origin_y,(156,66,29),5)
        for gain in [result['break_gain']*x for x in (.1,.85,1.,1.3,1.7,3.,5.,9.,14.)]+[result['cross_gain']]:
            for root in np.roots([1,a+b,a*b,gain]):
                if root.real< -b and origin_x+sx*root.real<cal.get('minX',0):continue
                if any(abs(root.real-x)*sx<13 and abs(root.imag)*sy<13 for x in (0,-a,-b)):continue
                hit(origin_x+sx*root.real,origin_y-sy*root.imag,radius=5)
    for x,y,c,r in cal.get('points',[]):hit(x,y,c,r)
    return total

def bound(result,names,lines):
    v=bindings(lines)
    for key,(unit,places) in names.items():
        need(key in v,'未找到变量 '+key)
        scale,dim=UNITS[unit]
        want=(result[key]*scale,dim,0.,str(result[key])+' '+unit)
        for val,_ in v[key]:equivalent(want,val,key,True,scale*10**(-places))

def verify(spec,q,a,fig,calc):
    name=spec['module'];p=spec.get('parameters',[])
    views=[[a['answer'],*a['analysis']],[a['short'],*a.get('steps',[]),a.get('note','')]]
    pages=[''.join('。'.join(v).split()).replace('−','-') for v in views]
    original=''.join(q['question'].split()).replace('−','-')
    if name=='feedback':
        result=proof_feedback(spec,pages)
    elif name=='response':
        percent,tp=p
        need(f'{percent:g}%' in original and f'tp={tp:g}s' in original,'超调量或峰值时间不符')
        result=calc(response,*p)
        for v in views:bound(result,{'T':('s',3),'K':('',2),'tr':('s',3),'ωₙ':('rad/s',2),'ζ':('',1)},v)
        for page in pages:
            need('5%' in page and '3/(ζωₙ)' in page and '3.5/(ζωₙ)' in page,'误差带或调节时间系数不符')
        classroom=f"{result['ts35']:.2f}s"; common=f"{result['ts3']:.2f}s"
        need(re.search('课堂[^、。，；]*'+re.escape(classroom),pages[0]) and
             re.search('常见[^、。，；]*'+re.escape(common),pages[0]),'课堂和常见近似对应错误')
        need('3/(ζωₙ)='+common in pages[1] and '3.5/(ζωₙ)≈'+classroom in pages[1],'单页近似对应错误')
    elif name=='bode':
        gain,z,t=p
        need(f'{gain:g}({z:g}s+1)/[s({t:g}s+1)]' in original,'转折频率与原式不符')
        result=calc(bode,*p)
        for v,page in zip(views,pages):
            bound(result,{'ωc':('rad/s',2),'γ':('°',2)},v)
            need(f"1/{t:g}={result['pole']:g}" in page and f"1/{z:g}={result['zero']:g}" in page,'折点标注错误')
        need('、'.join(str(x) for x in result['slope'])+'dB/dec' in pages[1],'渐近线方向或斜率错误')
    elif name=='locus':
        left,right=p
        need(f's(s+{left:g})(s+{right:g})' in original,'根轨迹原式不符')
        result=calc(locus,*p)
        for page in pages:
            need(f"0<K<{result['cross_gain']:g}" in page and f"±j√{left*right:g}" in page and
                 f"{result['break']:.4f}" in page and f"={result['centroid']:g}" in page and
                 '、'.join(str(i)+'°' for i in result['angles']) in page,'根轨迹实轴点、渐近线或稳定域不符')
    elif name=='stability':
        gain,t1,t2,inp=p
        need(f'{gain:g}/[s²({t1:g}s+1)({t2:g}s+1)]' in original,'稳定性模型与原式不符')
        result=calc(closed_type2,*p)
        from fractions import Fraction
        for page in pages:
            need('、'.join(f'{x:g}' for x in result['first']) in page,'劳斯首列错误')
            need(str(Fraction(result['formal']).limit_denominator()) in page,'系数形式值错误')
            need(('误差不收敛' in page)==(not result['converges']),'终值条件或收敛性错误')
    elif name=='slope':
        nz,npoles,deg_z,deg_p=p
        lo,hi=20*(nz-npoles),20*(deg_z-deg_p)
        keys={plain(''.join(o[2:].split())):o[0] for o in q['options']}
        l,h=[keys[f'{x}dB/dec'] for x in (lo,hi)]
        need(q['letter']==l and '低频' in a['cue'],'阶次与低频选项不符')
        need(f'高频{hi}dB/dec（{h}）' in pages[1] and f'{hi}dB/dec（{h}）' in pages[0] and
             f'{lo}dB/dec（{l}）' in pages[0],'高低频口径未区分')
        result={'low':lo,'high':hi,'letters':[l,h]}
    else:
        result=calc(routh,p)
        need(result['rhp']==spec['rhp'],'右半平面极点计数不符')
    if 'plot' in spec:
        result['pixel_tests']=check_plot(fig[q['images'][0]['path']],name,result,p,spec['plot'])
    return result
