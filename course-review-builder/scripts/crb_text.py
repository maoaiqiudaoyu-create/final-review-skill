"""Portable Word scripts and lossless readback of the supported math subset."""
import re
from docx.oxml.ns import qn
from one_page import require

# WPS on this Mac displays U+2099 as a box and drops it in the print stream.
# Use native Word positioning. Do not normalize ordinary minus signs or parameters.
SUB = dict(zip('₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ', '0123456789+−=()aehijklmnoprstuvx', strict=True))
SUP = dict(zip('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ', '0123456789+−=()ni', strict=True))
SCRIPT = {'subscript':SUB,'superscript':SUP}
RESTORE = {k:{b:a for a,b in t.items()} for k,t in SCRIPT.items()}
SPLIT = re.compile('(['+re.escape(''.join(SUB))+']+|['+re.escape(''.join(SUP))+']+)')

def spans(value):
    for chunk in SPLIT.split(value):
        if not chunk:continue
        for role,table in SCRIPT.items():
            if chunk[0] in table:
                yield ''.join(table[x] for x in chunk),role
                break
        else:yield chunk,None

def logical(run):
    role='subscript' if run.font.subscript else 'superscript' if run.font.superscript else None
    if not role:return run.text
    return ''.join(RESTORE[role].get(t,t) for t in run.text)

def math_tree(node):
    """Inverse of the public OMML schema, independent of the writer."""
    def name(element):return element.tag.rsplit('}',1)[-1]
    def value(container):
        out=[read(x) for x in container]
        require(out,'公式有空的分子、分母或操作数')
        return out[0] if len(out)==1 else out
    def read(el):
        t=name(el)
        if t=='r':
            s=el.findtext(qn('m:t'))
            require(s and s.strip(),'公式文字缺失')
            return s
        if t=='d':
            require([x.tag for x in el]==[qn('m:dPr'),qn('m:e')] and
                    [(name(n),n.get(qn('m:val'))) for n in el[0]]==[('begChr','['),('endChr',']')],
                    '矩阵括号缺失')
            return value(el[1])
        if t=='m':
            rows=[[value(cell) for cell in row] for row in el]
            require(rows and rows[0] and len({len(r) for r in rows})==1,'矩阵行列缺损')
            return {'matrix':rows}
        spec={'f':('frac',['num','den']),'rad':('sqrt',['e']),'sSup':('sup',['e','sup']),
              'sSub':('sub',['e','sub']),'nary':('integral',['sub','sup','e'])}
        require(t in spec,'未知公式部件 '+t)
        if t=='nary':
            ch=el.find(qn('m:naryPr')+'/'+qn('m:chr'))
            require(ch is not None and ch.get(qn('m:val'))=='∫','积分符号不符')
        if t=='rad':
            hide=el.find(qn('m:radPr')+'/'+qn('m:degHide'))
            require(hide is not None and hide.get(qn('m:val'))=='1','根指数异常')
        op,fields=spec[t]
        terms=[x for x in el if name(x) not in ('radPr','deg','naryPr')]
        require([name(x) for x in terms]==fields,'公式缺项 '+op)
        return {op:[value(x) for x in terms]}
    return value(node)

def canonical_math(expr,depth=0):
    require(depth<25,'公式嵌套过深')
    if isinstance(expr,str):
        require(expr.strip() and not re.search(r'[\x00-\x1f]',expr),'空公式字串')
        return expr
    if isinstance(expr,list):
        require(expr,'空表达式')
        seq=[canonical_math(x,depth+1) for x in expr]
        return seq[0] if len(seq)==1 else seq
    require(isinstance(expr,dict) and len(expr)==1,'公式必须是单项对象')
    op,values=next(iter(expr.items()))
    require(isinstance(values,list) and values,'公式缺少输入')
    if op=='matrix':
        require(all(isinstance(r,list) and r for r in values) and len({len(r) for r in values})==1,'矩阵行列不一致')
        return {op:[[canonical_math(v,depth+1) for v in row] for row in values]}
    require(len(values)=={'frac':2,'sqrt':1,'integral':3,'sub':2,'sup':2}.get(op),'公式操作或参数不符')
    return {op:[canonical_math(x,depth+1) for x in values]}
