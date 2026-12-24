"""Reflow whole questions. Neither a column estimate nor a valid DOCX proves fit."""
import io, math, re, unicodedata
from collections import Counter
from PIL import Image
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips, RGBColor
from docx.enum.text import WD_BREAK
from one_page import bookmark, require
from crb_bank import material
from crb_text import spans, canonical_math

def weight(s):
    return sum(1 if unicodedata.east_asian_width(x) in ('W','F') else .55 for x in s)

def estimate(b,uid,c):
    q,a=b.q[uid],b.a[uid]
    width=(11906-2*c['margin']-2*c['gap'])/60
    lines=[''.join(material(q,a,True)[:3]),*a.get('steps',[])]
    h=sum(max(1,math.ceil(weight(s)*c['body']/width))*c['body']*c['line']/200+c['after']/20 for s in lines)
    for f in q.get('images',[]):
        if f['compact']:
            im=Image.open(io.BytesIO(b.fig[f['path']]))
            h+=min(width,f['width'])*im.height/im.width+4
    for expr in q.get('equations',[]):
        h+=c['body']*(3.8 if any(k in str(expr) for k in ('frac','matrix','integral')) else 1.8)
    return h

def partition(b,c,penalty=1):
    order=b.order(True)
    if b.breaks or len(order)<3:return list(b.breaks)
    n=len(order)
    kinds=[b.q[u]['kind'] for u in order]
    costs=[0]
    for i,u in enumerate(order):
        costs.append(costs[-1]+estimate(b,u,c)+(12 if not i or kinds[i]!=kinds[i-1] else 0))
    capacity=(16838-c['top']-c['bottom'])/20
    # Keep small groups intact when there is room, especially near-identical variants.
    starts=[i for i in range(1,n) if kinds[i]!=kinds[i-1]]
    small=len(starts)>=2 and costs[-1]<capacity*.84
    def score(i,j):
        a=costs[i];v=costs[j]-a;z=costs[-1]-costs[j]
        cut=sum(kinds[x]==kinds[x-1] for x in (i,j))
        overflow=max(0,max(a,v,z)-capacity)
        return max(a,v,z)+.14*(max(a,v,z)-min(a,v,z))+penalty*cut*costs[-1]*.06+overflow*10
    options=starts if small else range(1,n)
    i,j=min(((i,j) for j in options for i in options if i<j),key=lambda ij:score(*ij))
    return [order[i],order[j]]

def equation(parent,expr,size=11):
    """Create native OMML from a bounded expression tree, never accept raw XML."""
    def el(p,k):
        x=OxmlElement('m:'+k);p.append(x);return x
    def add(p,x):
        if isinstance(x,str):
            # With inherited font WPS may silently drop digits in OMML on PDF export.
            run=el(p,'r')
            el(el(run,'rPr'),'sty').set(qn('m:val'),'p')
            fmt=OxmlElement('w:rPr');run.append(fmt)
            fonts=OxmlElement('w:rFonts');fmt.append(fonts)
            for key in ('ascii','hAnsi','eastAsia','cs'):fonts.set(qn('w:'+key),'Cambria Math')
            sz=OxmlElement('w:sz');sz.set(qn('w:val'),str(int(size*2)));fmt.append(sz)
            el(run,'t').text=x
            return
        if isinstance(x,list):
            for item in x:add(p,item)
            return
        op,values=next(iter(x.items()))
        require(len(x)==1 and isinstance(values,list),'公式结构')
        if op=='matrix':
            bracket=el(p,'d')
            prop=el(bracket,'dPr')
            for key,sym in [('begChr','['),('endChr',']')]:el(prop,key).set(qn('m:val'),sym)
            m=el(el(bracket,'e'),'m')
            require(values and len({len(row) for row in values})==1,'矩阵列数')
            for row in values:
                r=el(m,'mr')
                for v in row:add(el(r,'e'),v)
            return
        kind,names={'frac':('f',['num','den']),'sqrt':('rad',['e']),
                    'sup':('sSup',['e','sup']),'sub':('sSub',['e','sub']),
                    'integral':('nary',['sub','sup','e'])}[op]
        require(len(names)==len(values),'公式参数')
        node=el(p,kind)
        if op=='sqrt':
            el(el(node,'radPr'),'degHide').set(qn('m:val'),'1')
            el(node,'deg')
        if op=='integral':el(el(node,'naryPr'),'chr').set(qn('m:val'),'∫')
        for key,val in zip(names,values):add(el(node,key),val)
    add(el(parent,'oMath'),expr)

def make(b,sheet,c,breaks):
    doc=Document()
    doc.core_properties.author=''
    doc.core_properties.comments=''
    doc.core_properties.title=b.course+(' · 考前速查' if sheet else ' · 复习大纲')
    sec=doc.sections[0]
    sec.page_width,sec.page_height=Twips(11906),Twips(16838)
    sec.left_margin=sec.right_margin=Twips(c['margin'] if sheet else 1190)
    sec.top_margin=Twips(c['top'] if sheet else 990)
    sec.bottom_margin=Twips(c['bottom'] if sheet else 1020)
    cols=sec._sectPr.find(qn('w:cols'))
    cols.set(qn('w:num'),'3' if sheet else '1')
    cols.set(qn('w:equalWidth'),'1')
    cols.set(qn('w:space'),str(int(c['gap'])))
    size=c['body'] if sheet else c['outline_body']
    doc.styles['Normal'].font.size=Pt(size)
    def para(role='text'):
        p=doc.add_paragraph()
        fmt=p.paragraph_format
        fmt.keep_together=True
        fmt.keep_with_next=True
        fmt.widow_control=False
        head=role=='head'
        fmt.space_before=Pt((1.8 if head else 0) if sheet else (10 if head else 5 if role=='q' else 0))
        fmt.space_after=Pt((.9 if head else c['after']/20) if sheet else 3)
        fmt.line_spacing=(1.0 if head or role=='image' else c['line']/240) if sheet else 1.24
        grid=OxmlElement('w:snapToGrid');grid.set(qn('w:val'),'0')
        p._p.pPr.find(qn('w:spacing')).addprevious(grid)
        if head:
            lvl=OxmlElement('w:outlineLvl');lvl.set(qn('w:val'),'0');p._p.pPr.append(lvl)
        return p
    def run(p,s,color='203447',bold=False,pt=None):
        for chunk,role in spans(s):
            r=p.add_run(chunk)
            r.font.name='Arial'
            r._r.rPr.rFonts.set(qn('w:eastAsia'),c['font'])
            r.font.size=Pt(pt or size)
            r.font.color.rgb=RGBColor.from_string(color)
            r.bold=bold
            if role:setattr(r.font,role,True)
    if not sheet:
        run(para('head'),b.course+'复习大纲',c['title_color'],True,21)
        run(para(),'　'.join([f'共 {len(b.q)} 题']+[f'{k} {n}' for k,n in b.counts.items()]),'476275',True,10)
    count=Counter();groups=0
    for number,uid in enumerate(b.order(sheet),1):
        q,a=b.q[uid],b.a[uid]
        k=q['kind']
        count[k]+=1
        if sheet and uid in breaks:
            p=para()
            p.paragraph_format.line_spacing=Pt(1)
            p.paragraph_format.space_after=Pt(0)
            p.paragraph_format.keep_with_next=False
            p.add_run().add_break(WD_BREAK.COLUMN)
        if count[k]==1:
            title='一二三四五六七八九'[groups]+'、'+k+('' if k in ['名词解释','综合应用'] else '题')+f'（{b.counts[k]} 题）'
            run(para('head'),title,c['title_color'],True,c['heading'] if sheet else 15)
            groups+=1
        p=para('q')
        start=p
        idx=f'{count[k]:02}  '
        figures=[f for f in q.get('images',[]) if not sheet or f['compact']]
        if sheet:
            color=c[{'填空':'fill','选择':'choice','判断':'judge','简答':'essay','名词解释':'essay'}.get(k,'steps')+'_color']
            if k=='判断':prefix=idx
            elif k in ('计算','程序设计','作图','综合应用'):prefix=str(count[k])+'. '
            else:prefix=''
            run(p,prefix+a['cue']+('→' if k in ('填空','选择','判断') else '：'),
                c['choice_cue'] if k=='选择' else c['cue_color'],False)
            run(p,a['short']+('（'+q['letter']+'）' if k=='选择' else ''),color)
            if a.get('note'):run(p,'　'+a['note'],color)
            for step in a.get('steps',[]):
                p=para();run(p,step,color)
        else:
            run(p,idx,c['title_color'],True)
            run(p,q['question'],'152F46',True)
            opts=q.get('options',[])
            stride=2 if opts and max(map(weight,opts))<17 else 1
            for j in range(0,len(opts),stride):
                p=para();run(p,'　　 '.join(opts[j:j+stride]),'31485D')
            p=para();run(p,'参考答案　','12675E',True)
            run(p,(q['letter']+'　' if k=='选择' else '')+a['answer'],'11635B',True)
            for j,step in enumerate(a['analysis']):
                p=para()
                if j==0:run(p,'解析　',c['title_color'],True)
                run(p,step)
        bookmark(start,number,b.ids[uid])
        for expr in q.get('equations',[]):
            p=para();p.paragraph_format.line_spacing=1.25
            equation(p._p,canonical_math(expr),max(8,size))
        for f in figures:
            p=para('image');p.alignment=1
            width=min((11906-2*c['margin']-2*c['gap'])/60-2,f['width']) if sheet else min(364,f['width']*2.05)
            p.add_run().add_picture(io.BytesIO(b.fig[f['path']]),width=Pt(width))
            if not sheet and f.get('caption'):
                p=para();p.alignment=1;run(p,f['caption'],'445F72',False,9)
        p.paragraph_format.keep_with_next=False
    buf=io.BytesIO();doc.save(buf)
    return buf.getvalue()
