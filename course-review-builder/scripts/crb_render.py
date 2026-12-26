"""Independent package and print-proxy inspection. No printer interaction."""
import io, os, subprocess, tempfile, shutil, json, sys, re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from xml.sax.saxutils import escape
from docx import Document
from docx.oxml.ns import qn
from one_page import require, signature
from crb_scan import norm, digest
from crb_bank import material
from crb_text import logical, math_tree, canonical_math, SUB, SUP

def blocks(doc):
    active=None
    for p in doc.paragraphs:
        marks=[e.get(qn('w:name')) for e in p._p.findall(qn('w:bookmarkStart')) if e.get(qn('w:name'),'').startswith('q_')]
        if marks:
            require(len(marks)==1,'多个题目标记')
            active=marks[0]
        elif p._p.xpath('./w:pPr/w:outlineLvl') or p._p.xpath('.//w:br[@w:type="column"]'):
            active=None
        yield active,p

def expected_lines(q,a,sheet,num,c):
    """Build the independent textual and color expectations without the generator."""
    kind=q['kind']
    idx=str(num).zfill(2)+'  '
    if sheet:
        prefix=idx if kind=='判断' else (str(num)+'. ' if kind in ['计算','程序设计','作图','综合应用'] else '')
        split='→' if kind in ['填空','选择','判断'] else '：'
        tail='（'+q['letter']+'）' if kind=='选择' else ''
        color=c[{'填空':'fill','选择':'choice','判断':'judge','名词解释':'essay','简答':'essay'}.get(kind,'steps')+'_color']
        note='　'+a['note'] if a.get('note') else ''
        return [(prefix+a['cue']+split,c['choice_cue'] if kind=='选择' else c['cue_color']),
                (a['short']+tail+note,color),*((step,color) for step in a.get('steps',[]))]
    return [(idx,c['title_color']),(q['question'],'152F46'),
            *((opt,'31485D') for opt in q.get('options',[])),('参考答案','12675E'),
            ((q['letter']+'　' if kind=='选择' else '')+a['answer'],'11635B'),
            ('解析','0F4C81' if 'title_color' not in c else c['title_color']),
            *((t,'203447') for t in a['analysis']),
            *((f['caption'],'445F72') for f in q.get('images',[]) if f.get('caption'))]

def colors(lines):
    return [(ch,col.upper()) for line,col in lines for ch in line if not ch.isspace()]

def audit(b,path,sheet,c,breaks):
    raw=path.read_bytes()
    parts=signature(raw)
    doc=Document(io.BytesIO(raw))
    require(len(doc.sections)==1 and not doc.tables,'分节或正文表格异常')
    sec=doc.sections[0]
    require(abs(sec.page_width.pt-595.3)<1 and abs(sec.page_height.pt-841.9)<1,'非 A4 竖版')
    cols=sec._sectPr.find(qn('w:cols'))
    require(cols.get(qn('w:num'))==('3' if sheet else '1') and cols.get(qn('w:equalWidth'))=='1'
            and not len(cols) and int(cols.get(qn('w:space')))==c['gap'],'栏数、等宽或栏距异常')
    if sheet:
        require([m.twips for m in (sec.top_margin,sec.bottom_margin,sec.left_margin,sec.right_margin)]==
                [c['top'],c['bottom'],c['margin'],c['margin']],'边距异常')
    order=b.order(sheet)
    texts={};figs={};formulas={};cuts=[];cut=False;heads=[];free=[];nums=Counter()
    scripts=0
    for key,p in blocks(doc):
        isbreak=bool(p._p.xpath('.//w:br[@w:type="column"]'))
        head=bool(p._p.xpath('./w:pPr/w:outlineLvl'))
        grid=p._p.xpath('./w:pPr/w:snapToGrid/@w:val')
        require(grid==['0'],'文档网格漂移')
        if isbreak:
            require(not cut and not p.text.strip(),'连续空栏或内嵌换栏')
            cut=True
            continue
        spacing=p._p.xpath('./w:pPr/w:spacing')
        require(spacing and spacing[0].get(qn('w:lineRule'))=='auto','固定行高影响公式或正文')
        if head:heads.append(p.text)
        if not key:
            if not head:free.append(p.text)
            require(not p._p.xpath('.//a:blip|.//m:oMath'),'游离图片或公式')
        elif p._p.findall(qn('w:bookmarkStart')):
            if cut:cuts.append(key);cut=False
            require(key not in texts,'书签重复')
            texts[key]=[];figs[key]=[];formulas[key]=[]
        if key:
            if sheet and p.text.strip():
                require(int(spacing[0].get(qn('w:line')))==c['line'] and
                        int(spacing[0].get(qn('w:after')))==c['after'],'行距或段距漂移 '+key)
            for el in p._p.xpath('.//a:blip'):
                figs[key].append(sha256(p.part.related_parts[el.get(qn('r:embed'))].blob).hexdigest())
            formulas[key].extend(math_tree(e) for e in p._p.xpath('.//m:oMath'))
            for r in p._p.xpath('.//m:oMath//m:r'):
                require(r.xpath('./w:rPr/w:rFonts/@w:ascii',namespaces={'w':qn('w:r')[1:].split('}')[0]})==['Cambria Math'],'公式缺少显式字形')
                sz=r.find(qn('w:rPr')+'/'+qn('w:sz'))
                require(sz is not None and int(sz.get(qn('w:val')))==2*max(8,c['body'] if sheet else c['outline_body']),'公式字号异常')
            require(not p._p.xpath('.//m:m[not(parent::m:e/parent::m:d)]'),'矩阵缺少定界符')
        for r in p.runs:
            if not r.text.strip():continue
            size=c['body'] if sheet else 9 if p.alignment==1 else c['outline_body']
            if head:size=c['heading'] if sheet else (21 if len(heads)==1 else 15)
            elif not key:size=10
            require(r.font.size and r.font.size.pt==size,'字号漂移 '+str(key))
            require(r.font.color.rgb and not r.font.hidden,'颜色丢失或隐藏')
            require(r._r.rPr.rFonts.get(qn('w:eastAsia'))==c['font'],'中文字体漂移')
            require(not any(x in SUB or x in SUP for x in r.text),'易丢字形，须用 Word 原生上下标')
            if r.font.subscript or r.font.superscript:scripts+=1
            if head:require(str(r.font.color.rgb)==c['title_color'].upper(),'标题变色')
            if key:texts[key].append((logical(r),str(r.font.color.rgb)))
    require(not cut and list(texts)==[b.ids[i] for i in order],'题号或顺序不一致')
    require(cuts==[b.ids[i] for i in breaks],'分栏错误')
    require(free==([] if sheet else ['　'.join([f'共 {len(b.q)} 题']+[f'{k} {n}' for k,n in b.counts.items()])]),'额外正文、空段或总数不符')
    if not sheet:require(heads.pop(0)==b.course+'复习大纲','大纲标题')
    groups=dict.fromkeys(b.q[i]['kind'] for i in order)
    require(heads==[i+'、'+k+('' if k in ('名词解释','综合应用') else '题')+f'（{b.counts[k]} 题）'
                     for i,k in zip('一二三四五六七八九',groups)],'题型标题、数量或排序错误')
    for u in order:
        k=b.ids[u];q,a=b.q[u],b.a[u]
        nums[q['kind']]+=1
        require(colors(texts[k])==colors(expected_lines(q,a,sheet,nums[q['kind']],c)),
                '正文、答案、符号或题答颜色变化 '+u)
        require(formulas[k]==[canonical_math(e) for e in q.get('equations',[])],'公式结构或参数漂移 '+u)
        expected=[f['sha256'] for f in q.get('images',[]) if not sheet or f['compact']]
        require(expected==figs[k],'图件缺失或错配 '+u)
    return dict(count=len(texts),items=list(texts),images=sum(map(len,figs.values())),headings=heads,
                scripts=scripts,math=sum(map(len,formulas.values())),breaks=cuts,sha256=digest(path),
                parts=parts,size=c['body'] if sheet else c['outline_body'])

def render(paths,dest,*,legacy_heiti=False):
    dest.mkdir(exist_ok=False)
    env=os.environ.copy()
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        tmp=Path(temp).resolve()
        if sys.platform=='darwin':
            cfg=tmp/'font.conf'
            aliases = ''
            if legacy_heiti:
                # Process-local preview only. Leave the original font runs intact.
                aliases = ''.join('<match target="pattern"><test name="family" compare="contains">'
                                  f'<string>{name}</string></test><edit name="family" mode="prepend">'
                                  '<string>Heiti SC</string></edit></match>'
                                  for name in ('黑体','SimHei','Microsoft YaHei','微软雅黑'))
            cfg.write_text('<fontconfig><dir>/System/Library/Fonts</dir><dir>/System/Library/Fonts/Supplemental</dir><cachedir>'+escape(str(tmp))+'</cachedir>'+aliases+'</fontconfig>')
            env['FONTCONFIG_FILE']=str(cfg)
        exe=shutil.which('soffice')
        if not exe:raise FileNotFoundError('缺少兼容渲染器 soffice')
        p=subprocess.run([exe,'-env:UserInstallation='+(tmp/'profile').as_uri(),'--headless','--convert-to','pdf','--outdir',str(dest.resolve()),*[str(f.resolve()) for f in paths]],capture_output=True,timeout=120,env=env,text=True)
        if p.returncode:raise RuntimeError(p.stderr[-500:])
    return {f:dest/(f.stem+'.pdf') for f in paths}

def rendered_text(p):
    # LibreOffice emits numerator then denominator. A fraction bar is vector ink,
    # while a radical or an integral has a separately encoded leading glyph.
    def leaves(node):
        if node.tag==qn('m:t'):return node.text or ''
        prefix={qn('m:rad'):'√',qn('m:nary'):'∫'}.get(node.tag,'')
        result=prefix+''.join(leaves(n) for n in node)
        return '['+result+']' if node.tag==qn('m:d') else result
    math=''.join(leaves(n) for n in p._p.xpath('./m:oMath'))
    return ''.join((p.text+math).split())

def visual(docx,pdf,sheet,preview=True):
    import pdfplumber
    doc=Document(docx)
    errors=[];warnings=[];extent=[];chars=[];pics=[];fonts=set()
    sec=doc.sections[0]
    gap=float(sec._sectPr.find(qn('w:cols')).get(qn('w:space'),0))/20
    with pdfplumber.open(pdf) as d:
        pages=len(d.pages)
        if sheet and pages!=1:errors.append(f'超页 {pages}')
        for i,p in enumerate(d.pages,1):
            if abs(p.width-595.3)>1 or abs(p.height-841.9)>1:errors.append('纸型')
            cols=3 if sheet else 1
            heights=[0]*cols
            def geometry(x):
                pitch=(p.width-sec.left_margin.pt-sec.right_margin.pt+gap)/cols
                col=min(cols-1,max(0,int(((x['x0']+x['x1'])/2-sec.left_margin.pt+gap/2)/pitch)))
                if min(x['x0'],x['top'],p.width-x['x1'],p.height-x['bottom'])<3:errors.append('触边 '+str(i))
                heights[col]=max(heights[col],round(x['bottom'],1))
                return i,col
            for x in p.chars:
                if not x['text'].strip():continue
                fonts.add(x['fontname'].split('+')[-1])
                coord=geometry(x)
                chars.extend((ch,coord) for ch in x['text'] if not ch.isspace())
            for x in p.images:
                coord=geometry(x)
                pics.append((coord,x['top'],x['bottom']))
                if any(ch['top']>x['top']+1 and ch['bottom']<x['bottom']-1 and x['x0']+1<ch['x0']<x['x1']-1 and ch['text'].strip() for ch in p.chars):
                    errors.append('图文重叠 '+str(i))
            extent.append(heights)
            if preview:
                im=p.to_image(resolution=190 if sheet else 110).original
                im.save(pdf.with_suffix(f'.p{i}.png'))
                if sheet:im.convert('L').save(pdf.with_suffix(f'.gray{i}.png'))
            p.close()
    expected=''.join(rendered_text(p) for p in doc.paragraphs)
    actual=''.join(t for t,_ in chars)
    missing=Counter(expected)-Counter(actual)
    extra=Counter(actual)-Counter(expected)
    if missing or extra:errors.append('字形差异 '+str((dict(missing),dict(extra)))[:180])
    if len(pics)!=len(doc.inline_shapes):errors.append('图数差异')
    # Each question owns its whole run of text and every associated drawing.
    cursor=0;idx=0;pos={};pending=None;cross=[]
    for key,p in blocks(doc):
        text=rendered_text(p)
        length=len(text)
        if p._p.xpath('./m:oMath') and actual[cursor:cursor+length]!=text:
            errors.append('公式字形或次序差异 '+str(key))
        locations={xy for ch,xy in chars[cursor:cursor+length]}
        cursor+=length
        if p._p.xpath('./w:pPr/w:outlineLvl'):pending=locations
        if not key:continue
        if pending and not locations.intersection(pending):errors.append('孤立标题 '+key)
        pending=None
        pos.setdefault(key,set()).update(locations)
        for image in p._p.xpath('.//a:blip'):
            if idx<len(pics):pos[key].add(pics[idx][0])
            idx+=1
    cross=[k for k,v in pos.items() if len(v)!=1]
    if cross:errors.append('跨栏或跨页 '+str(cross[:4]))
    if sheet and len(pos)>=3 and len({xy[1] for v in pos.values() for xy in v})!=3:errors.append('未使用三栏')
    if actual!=expected and not missing and not extra:warnings.append('PDF 字形顺序需对照实页，含上下标或字体切换')
    return dict(engine='LibreOffice 兼容渲染',pages=pages,fonts=sorted(fonts),pdf_sha256=digest(pdf),source_sha256=digest(docx),
                errors=sorted(set(errors)),warnings=warnings,content_bottom_pt=extent,
                glyphs=len(chars),pictures=len(pics),split_ids=cross,locations={k:sorted(v) for k,v in pos.items()})
