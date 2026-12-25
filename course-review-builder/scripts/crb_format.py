"""Independent OOXML checks for newly generated review pairs.

The checker reads the effective style chain and geometry directly. No imports
from the writer, layout estimates, content reader or editable preference file.
Historical files are inspected and compared, never normalized to new defaults.
"""
from __future__ import annotations
from collections import Counter
import hashlib
import io
import json
import posixpath
import re
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from lxml import etree as ET
from PIL import Image

DEFAULTS = dict(font='Heiti SC', body=5.5, heading=9, line=200, after=8, margin=450,
                top=170, bottom=330, gap=170, outline_body=11, title_color='0F4C81',
                cue_color='C62418', choice_cue='0F4C81', fill_color='134EB7',
                choice_color='A23D34', essay_color='70428A', steps_color='386422',
                judge_color='134EB7')
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
WP='{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
TRUE=('1','on','true')
FALSE=('0','off','false')
TOGGLE={'b','i','bCs','iCs','vanish','caps','smallCaps','strike','outline','shadow','emboss','imprint'}

def need(ok, where, why):
    if not ok:
        raise ValueError(f'格式检查 {where} {why}')

def require_defaults(cfg, sheet, small=False, allowed=None):
    """Check final selection only, independent of the candidate's expected config."""
    expected=dict(DEFAULTS)
    if sheet and small and cfg.get('body') in (6.5,7):
        expected.update(body=cfg['body'],heading=10)
    need(set(allowed or {})<=set(expected),'配置','未知授权项')
    expected.update(allowed or {})
    keys=set(expected)-{'outline_body'} if sheet else {'font','title_color','outline_body','gap'}
    for key in sorted(keys):
        need(cfg.get(key)==expected[key],key,f'未经授权的默认值变化 {expected[key]!r} → {cfg.get(key)!r}')
    return True

def sha(data):return hashlib.sha256(data).hexdigest()
def fingerprint(obj):
    return sha(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
def local(name):return name.rsplit('}',1)[-1]
def attrs(x):
    return {} if x is None else {local(k):v for k,v in x.attrib.items()}
def child(x,name):
    return x.find(W+name) if x is not None else None
def val(x,default=None):
    return x.get(W+'val',default) if x is not None else default
def value(p,k,default=None):
    return p.get(k,{}).get('val',default) if k in p else default
def active(props,key,default=False):
    if key not in props:return default
    return value(props,key,'1') not in FALSE

def properties(layers,strict=False):
    # Merge subattributes for spacing, indentation and script-specific fonts.
    # A direct ascii name cancels the inherited asciiTheme, but a theme set
    # at the same level takes precedence over its fallback text.
    props={}
    for source,style in layers:
        if source is None:continue
        seen=set()
        for e in source:
            if not isinstance(e.tag,str):continue
            key=local(e.tag)
            if strict:
                need(key not in seen,key,'属性重复')
            seen.add(key)
            a=attrs(e)
            if key in ('spacing','ind','rFonts'):
                old=props.get(key,{}).copy()
                if key=='rFonts':
                    for k in ('ascii','hAnsi','eastAsia','cs'):
                        theme='cstheme' if k=='cs' else k+'Theme'
                        if k in a:old.pop(theme,None)
                        if theme in a:old.pop(k,None)
                props[key]={**old,**a}
            elif key in TOGGLE and style:
                if a.get('val','1') in TRUE:
                    props[key]={'val':'0' if active(props,key) else '1'}
            else:props[key]=a
    return props

def parse(data):
    need(not re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I),'XML','非法声明')
    parser=ET.XMLParser(resolve_entities=False,load_dtd=False,no_network=True)
    tree=ET.fromstring(data,parser)
    need(not tree.getroottree().docinfo.doctype,'XML','不接受文档类型')
    return tree

class Reader:
    def __init__(self,path,strict):
        self.strict=strict
        path=Path(path)
        need(path.is_file() and not path.is_symlink() and path.stat().st_size<256*2**20,'DOCX','须为普通文件')
        with ZipFile(path) as z:
            need(len(set(z.namelist()))==len(z.namelist()) and
                 sum(i.file_size for i in z.infolist())<256*2**20,'DOCX','重复或过大')
            self.parts={i.filename:z.read(i) for i in z.infolist() if not i.is_dir()}
        self.doc=parse(self.parts['word/document.xml'])
        self.styles=parse(self.parts['word/styles.xml'])
        self.by_id={}
        self.defaults={}
        for style in self.styles.findall(W+'style'):
            attr=attrs(style)
            sid=attr['styleId']
            need(sid not in self.by_id,sid,'样式 ID 重复')
            self.by_id[sid]=style
            if attr.get('default') in TRUE:self.defaults[attr['type']]=sid
        self.theme={}
        if 'word/theme/theme1.xml' in self.parts:
            scheme=parse(self.parts['word/theme/theme1.xml']).find('.//'+A+'clrScheme')
            if scheme is not None:
                for color in scheme:
                    if len(color):
                        self.theme[local(color.tag)]=color[0].get('lastClr',color[0].get('val'))
        self.title=''
        if 'docProps/core.xml' in self.parts:
            self.title=parse(self.parts['docProps/core.xml']).findtext('{*}title') or ''
        self.rels={}
        for e in parse(self.parts['word/_rels/document.xml.rels']):
            if e.get('TargetMode')=='External':
                need(not strict,'关系','外部引用')
                continue
            target=posixpath.normpath(posixpath.join('word',e.get('Target'))).lstrip('/')
            need(e.get('Id') not in self.rels,'关系','重复 ID')
            self.rels[e.get('Id')]=target

    def chain(self,sid,kind):
        out=[];seen=set()
        sid=sid or self.defaults.get(kind)
        while sid:
            need(sid not in seen and sid in self.by_id,sid,'样式缺失或循环')
            style=self.by_id[sid]
            need(style.get(W+'type')==kind,sid,'样式类别错误')
            out.append(style);seen.add(sid)
            sid=val(child(style,'basedOn'))
        return out[::-1]

    def color(self,props):
        c=props.get('color',{})
        theme=c.get('themeColor','')
        key={'background1':'lt1','background2':'lt2','text1':'dk1','text2':'dk2',
             'dark1':'dk1','dark2':'dk2','light1':'lt1','light2':'lt2'}.get(theme,theme)
        if theme and not ({'themeTint','themeShade'} & set(c)):
            return self.theme.get(key,c.get('val','auto'))
        return c.get('val','auto')

    def picture(self,dr,i):
        inline=dr.find(WP+'inline')
        frame=dr.find('.//'+WP+'extent')
        blob=dr.find('.//'+A+'blip')
        transform=dr.find('.//'+A+'xfrm')
        ext=transform.find(A+'ext') if transform is not None else None
        off=transform.find(A+'off') if transform is not None else None
        target=self.rels.get(blob.get(R+'embed')) if blob is not None else None
        data=self.parts.get(target)
        if self.strict:
            need(inline is not None and len(dr)==1 and not inline.attrib,i,'题图需内嵌且无偏移')
            need(frame is not None and ext is not None and attrs(frame)==attrs(ext),i,'题图显示框不一致')
            need(attrs(off)=={'x':'0','y':'0'} and not attrs(transform),i,'图片位置、旋转或镜像变化')
            need(not dr.findall('.//'+A+'srcRect') and not dr.findall('.//'+WP+'effectExtent') and
                 not attrs(dr.find('.//'+A+'fillRect')) and blob is not None and not len(blob),i,'图片裁剪或特效')
            need(data and target.startswith('word/media/'),i,'图片关系异常')
            with Image.open(io.BytesIO(data)) as im:
                x,y=int(frame.get('cx')),int(frame.get('cy'))
                need(im.format=='PNG' and min(x,y)>0,i,'图片格式或大小')
                need(abs(y-x*im.height/im.width)<=max(2,y*.0001),i,'图片比例漂移')
        return dict(embedded=inline is not None,frame=attrs(frame),offset=attrs(off),
                    extent=attrs(ext),transform=attrs(transform),sha256=sha(data) if data else None)

    def inspect(self):
        sections=[]
        for el in self.doc.iter(W+'sectPr'):
            sections.append({local(x.tag):attrs(x) for x in el if isinstance(x.tag,str)})
        if self.strict:
            body=child(self.doc,'body')
            need(len(sections)==1 and body is not None and body[-1].tag==W+'sectPr'
                 and all(e.tag==W+'p' for e in list(body)[:-1]),'文档','分节、表格或非白名单正文')
            need(len(body[-1])==len(sections[0]) and set(sections[0])=={'pgSz','pgMar','cols','docGrid'}
                 and not len(child(body[-1],'cols')),'文档','页眉页脚、分栏或分节属性变化')
            need(not any(re.search(r'^word/(?:footer|header)\d*\.xml$',k) for k in self.parts),'文档','多余页眉页脚')
            need(all(e.tag==W+'body' for e in self.doc),'文档','背景或附加项')
            settings=parse(self.parts['word/settings.xml'])
            need(not any(child(settings,k) is not None for k in
                         ['mirrorMargins','gutterAtTop','bookFoldPrinting','printTwoOnOne','printFormsData']),
                 '打印','额外排版设置')
        dd=child(self.styles,'docDefaults')
        default_p=child(child(dd,'pPrDefault'),'pPr')
        default_r=child(child(dd,'rPrDefault'),'rPr')
        paras=[]
        for i,p in enumerate(self.doc.iter(W+'p'),1):
            pp=child(p,'pPr')
            chain=self.chain(val(child(pp,'pStyle')),'paragraph')
            props=properties([(default_p,False),*((child(s,'pPr'),True) for s in chain),(pp,False)],self.strict)
            rbase=[(default_r,False),*((child(s,'rPr'),True) for s in chain)]
            if self.strict:
                need(all(e.tag in (W+'pPr',W+'bookmarkStart',W+'bookmarkEnd',W+'r',M+'oMath') for e in p)
                     and len(p.findall(W+'pPr'))==1,i,'多余段落对象')
            row=dict(p=props,marks=[x.get(W+'name','') for x in p.findall(W+'bookmarkStart')],
                     breaks=[x.get(W+'type','textWrapping') for x in p.iter(W+'br')],
                     images=[self.picture(e,i) for e in p.iter(W+'drawing')],runs=[],math=[])
            for r in p.iter(W+'r',M+'r'):
                rp=child(r,'rPr')
                char=self.chain(val(child(rp,'rStyle')),'character')
                fmt=properties([*rbase,*((child(s,'rPr'),True) for s in char),(rp,False)],self.strict)
                if self.strict and r.tag==W+'r':
                    need(len(r.findall(W+'rPr'))<=1 and all(e.tag in (W+'rPr',W+'t',W+'drawing',W+'br') for e in r),
                         i,'额外字符对象')
                text=''.join(e.text or '' for e in r if e.tag in (W+'t',M+'t'))
                if text:
                    row['math' if r.tag==M+'r' else 'runs'].append(dict(
                        text=text,fmt=fmt,color=self.color(fmt),size=value(fmt,'sz'),
                        bold=active(fmt,'b'),vertical=value(fmt,'vertAlign','baseline')))
                elif self.strict:need(not rp or not len(rp),i,'空白字符属性异常')
            paras.append(row)
        return dict(sections=sections,paragraphs=paras,
                    word_parts={n:sha(raw) for n,raw in self.parts.items() if n.startswith('word/')})

def inspect(path,strict=False):
    try:return Reader(path,strict).inspect()
    except (BadZipFile,KeyError,TypeError,ET.XMLSyntaxError,IndexError,OSError) as e:
        raise ValueError('格式读取失败 '+str(e)) from e

def anchor(course,uid):
    if re.fullmatch('q_[a-f0-9]{32}',uid):return uid
    return 'q_'+sha(json.dumps([course,uid],ensure_ascii=False).encode())[:32]

def _typography(row,size,bold,cfg,i):
    for run in row['runs']+row['math']:
        props=run['fmt']
        is_math=run in row['math']
        need(not set(props)-{'rStyle','rFonts','b','sz','color','szCs','lang','vertAlign'},i,
             '未授权字符属性 '+str(sorted(set(props)-{'rStyle','rFonts','b','sz','color','szCs','lang','vertAlign'})))
        need(run['size']==str(int(2*(max(8,size) if is_math else size))),i,'字号异常')
        need(run['bold']==bold,i,'粗细异常')
        need(run['vertical'] in ('subscript','superscript','baseline'),i,'上下标异常')
        fonts=props.get('rFonts',{})
        for key in ('eastAsia','ascii','hAnsi'):
            expected='Cambria Math' if is_math else cfg['font'] if key=='eastAsia' else 'Arial'
            need(fonts.get(key)==expected and key+'Theme' not in fonts,i,key+' 字体漂移或主题覆盖')
        if not is_math:
            need(set(props.get('color',{}))=={'val'},i,'主题色覆盖或颜色缺失')

def _colors(row,roles,i):
    # Collapse adjacent runs because Word may split native superscripts.
    sequence=[]
    for r in row['runs']:
        if not sequence or r['color']!=sequence[-1]:sequence.append(r['color'])
    need(sequence==roles,i,f'题答配色异常 {sequence}，应为 {roles}')

def _validate(reader,sheet,cfg,cuts):
    obj=reader.inspect()
    sec=obj['sections'][0]
    page=sec['pgSz']
    need(page.pop('orient','portrait')=='portrait','纸型','须为纵向')
    need(page=={'w':'11906','h':'16838'},'纸型','须为 A4')
    margins=dict(top=cfg['top'],bottom=cfg['bottom'],left=cfg['margin'],right=cfg['margin']) if sheet else dict(top=990,bottom=1020,left=1190,right=1190)
    expected={k:str(v) for k,v in dict(margins,header=720,footer=720,gutter=0).items()}
    need(sec['pgMar']==expected,'页面','边距变化')
    need(sec['cols']==dict(num='3' if sheet else '1',equalWidth='1',space=str(cfg['gap'])),'页面','栏数、等宽或栏距变化')
    need(sec['docGrid']=={'linePitch':'360'},'页面','网格变化')
    course=reader.title.rsplit(' · ',1)[0]
    rows=obj['paragraphs']
    group='';kind='';current=None;picture=False
    seen=[];actual=[];groups=Counter();expected_counts={};pending=False
    total_images=total_math=0
    for i,row in enumerate(rows,1):
        pp=row['p']
        need(not set(pp)-{'pStyle','keepNext','keepLines','widowControl','snapToGrid','spacing','outlineLvl','jc'},
             i,'附加段落属性，如缩进或分页')
        need(not active(pp,'snapToGrid',True) and active(pp,'keepLines') and not active(pp,'widowControl',True),
             i,'网格、段中分页或孤行设置改变')
        runs=row['runs']
        text=''.join(r['text'] for r in runs)
        mark=row['marks']
        head='outlineLvl' in pp
        br=bool(row['breaks'])
        image=bool(row['images'])
        math=bool(row['math'])
        need(sum((br,image,math,bool(text)))==1,i,'空白或混合对象段')
        need(not head or (text and not mark and value(pp,'outlineLvl')=='0'),i,'标题层级或位置错误')
        need(not mark or (len(mark)==1 and text and re.fullmatch(r'q_[a-f0-9]{32}',mark[0])),i,'题目书签错误')
        caption=not sheet and picture and text and not mark and not head
        centered=bool(image or caption)
        need(value(pp,'jc','left')==('center' if centered else 'left'),i,'图文对齐改变')
        before=(36 if head else 0) if sheet else (200 if head else 100 if mark else 0)
        after=(0 if br else 18 if head else cfg['after']) if sheet else 60
        line=(20 if br else 300 if math else 240 if image or head else cfg['line']) if sheet else (300 if math else 298)
        gap=dict(before=str(before),after=str(after),line=str(line),lineRule='exact' if br else 'auto')
        need(pp.get('spacing')==gap,i,'段前后或行距异常 '+str(pp.get('spacing')))
        nxt=rows[i] if i<len(rows) else None
        keep=bool(nxt and not (nxt['breaks'] or nxt['marks'] or 'outlineLvl' in nxt['p']))
        if head or (not sheet and i==2):keep=True
        if br:keep=False
        need(active(pp,'keepNext')==keep,i,'题块或标题与下段关系变化')
        if br:
            need(sheet and current and not pending and row['breaks']==['column'],i,'栏目切分异常')
            pending=True;current=None;picture=False
            continue
        size=cfg['body'] if sheet else cfg['outline_body']
        bold=False
        if head:
            bold=True
            current=None
            if not sheet and i==1:
                size=21
                need(text==course+'复习大纲',i,'大纲题名异常')
            else:
                size=cfg['heading'] if sheet else 15
                m=re.fullmatch('([一二三四五六七八九十]+)、(.+?)（([1-9][0-9]*) 题）',text)
                need(m and m[1]=='一二三四五六七八九十'[len(expected_counts)],i,'题型标题或编号变化')
                group=m[2].removesuffix('题')
                need(group and group not in expected_counts and nxt and nxt['marks'],i,'孤立标题、缺首题或重复标题')
                expected_counts[group]=int(m[3])
            _colors(row,[cfg['title_color']],i)
        elif not sheet and i==2:
            size=10;bold=True
            need(text.startswith('共 ') and not mark,i,'大纲题量说明')
            _colors(row,['476275'],i)
        else:
            if mark:
                current=mark[0]
                need(group and current not in seen,i,'题目重复或脱离题型')
                seen.append(current)
                groups[group]+=1
                if pending:
                    actual.append(current)
                    pending=False
            need(current,i,'出现题外栏目或图件')
            if image:
                need(len(row['images'])==1,i,'图件并置')
                frame=row['images'][0]['frame']
                width=(11906-2*cfg['margin']-2*cfg['gap'])/60 if sheet else (11906-2380)/20
                need(int(frame['cx'])/12700<=width and int(frame['cy'])/12700<(16838-margins['top']-margins['bottom'])/20,i,'图片超栏或超页')
                total_images+=1
            elif math:
                need(not picture,i,'公式与图片位置颠倒')
                total_math+=1
            elif caption:
                size=9
                _colors(row,['445F72'],i)
            elif sheet:
                need(not picture or mark,i,'图片应紧邻题目步骤后')
                result=cfg[dict(填空='fill',判断='judge',简答='essay',名词解释='essay',选择='choice').get(group,'steps')+'_color']
                cue=cfg['choice_cue' if group=='选择' else 'cue_color']
                _colors(row,[cue,result] if mark else [result],i)
                if mark and group in ('计算','程序设计','作图','综合应用'):
                    need(text.startswith(str(groups[group])+'. '),i,'定位编号变化')
            elif mark:
                bold=True
                _colors(row,[cfg['title_color'],'152F46'],i)
            elif text.startswith('参考答案　'):
                bold=True
                _colors(row,['12675E','11635B'],i)
            elif text.startswith('解析　'):
                first=runs[0]
                need(first['bold'] and first['text']=='解析　',i,'解析标签变化')
                _colors(row,[cfg['title_color'],'203447'],i)
                _typography(dict(row,runs=[first]),size,True,cfg,i)
                row=dict(row,runs=runs[1:])
            elif runs and runs[0]['color']=='31485D':
                _colors(row,['31485D'],i)
            else:
                _colors(row,['203447'],i)
        _typography(row,size,bold,cfg,i)
        picture=image
    need(seen and dict(groups)==expected_counts,'题型','题量不符')
    need(not pending and actual==[anchor(course,k) for k in cuts],'栏位','分栏起始题错误')
    return dict(paragraphs=len(rows),questions=len(seen),images=total_images,math=total_math,
                columns=1+len(actual),effective=fingerprint(obj['paragraphs']),word_parts=fingerprint(obj['word_parts']))

def validate(path,sheet,cfg,cuts):
    """Validate a new candidate. Keep crb_render.audit for independent source binding."""
    try:return _validate(Reader(path,True),sheet,cfg,cuts)
    except (BadZipFile,KeyError,TypeError,ET.XMLSyntaxError,IndexError,OSError) as e:
        raise ValueError('格式读取失败 '+str(e)) from e

def compare(before,after):
    """Strict same-content comparison. Ignore ZIP encoding, timestamps and core metadata."""
    a,b=inspect(before),inspect(after)
    need(a['sections']==b['sections'],'分节','版心或栏位变化')
    left,right=a['paragraphs'],b['paragraphs']
    need(len(left)==len(right),'段落','数量发生变化')
    for i,(x,y) in enumerate(zip(left,right),1):
        for k in x:
            need(x[k]==y[k],i,'实际属性或内容变化 '+k)
    for name in set(a['word_parts'])|set(b['word_parts']):
        need(a['word_parts'].get(name)==b['word_parts'].get(name),name,'部件变化，须解释后再投用')
    return {'paragraphs':len(left),'effective':fingerprint(left),'word_parts':fingerprint(a['word_parts'])}
