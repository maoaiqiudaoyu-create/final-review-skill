"""Derive three double-sided cards from a reviewed, editable three-column sheet.

A plan always names BOTH sides as seen from the front. Only the writer reverses
the back. All indices refer to the source, never to a generated page.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from itertools import chain
import math
import re
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree as ET

from crb_wps import precheck
from one_page import require

MM = 25.4 / 1440
CUT_TOP = 11.5
CONTENT_TOP = 16.2
MAIN = 'word/document.xml'


def canonical(node):
    return ET.tostring(node, method='c14n', exclusive=True)


def topic(title):
    for name in ('名词解释', '简答', '选择', '判断', '填空', '公式', '计算', '设计', '作图'):
        if name in title:
            return name
    return title or '导入'


@dataclass
class Unit:
    ids: list
    kind: str
    heading: bool
    column: bool
    weight: int = 0
    label: str = ''


def _enabled(p, path):
    return any(e.get(qn('w:val'), '1') not in ('0', 'false', 'off') for e in p.xpath(path))


class Sheet:
    def __init__(self, raw):
        precheck(raw)
        self.raw = raw
        self.sha = sha256(raw).hexdigest()
        self.doc = Document(BytesIO(raw))
        body = self.doc._element.body
        require(len(self.doc.sections) == 1 and all(n.tag in (qn('w:p'), qn('w:sectPr')) for n in body),
                '需要单节段落式 Word，表格、分节或内容控件须独立核版')
        sec = body.sectPr
        require(sec is not None and not sec.xpath('./w:headerReference|./w:footerReference'),
                '页眉页脚可能重复，须独立核版')
        size, mar, cols = (sec.find(qn('w:'+k)) for k in ('pgSz', 'pgMar', 'cols'))
        require(all(n is not None for n in (size, mar, cols)), '缺纸型、边距或分栏')
        width, height = (int(size.get(qn('w:'+k))) for k in ('w', 'h'))
        left, right = (int(mar.get(qn('w:'+k))) for k in ('left', 'right'))
        gap = int(cols.get(qn('w:space'), '0'))
        require(abs(width*MM-210) < .6 and abs(height*MM-297) < .6 and
                size.get(qn('w:orient'), 'portrait') == 'portrait', '仅支持 A4 纵向')
        require(cols.get(qn('w:num')) == '3' and cols.get(qn('w:equalWidth'), '1') in ('1','true','on')
                and not len(cols) and cols.get(qn('w:sep'),'0') in ('0','false','off')
                and left == right and int(mar.get(qn('w:gutter'),'0')) == 0 and gap > 0,
                '须为原生等宽三栏、对称边距，无装订线和分栏线')
        edge = (left-gap/2)*MM
        self.pitch = (width*MM-2*edge)/3
        require(edge >= 5 and self.pitch > 40, '页边不足以放置裁切线')
        self.x = [edge+i*self.pitch for i in range(4)]
        require(not body.xpath('.//wp:anchor|.//w:pict|.//w:object|.//w:fldSimple|.//w:fldChar|'
                               './/w:ins|.//w:del|.//w:moveFrom|.//w:moveTo|.//w:footnoteReference|'
                               './/w:endnoteReference|.//w:commentRangeStart|.//w:numPr|.//w:framePr'),
                '已裁切、浮图、动态编号、域或修订须先另行核版')
        self.paras = {}
        self.units = []
        self._read()
        self.by_id = {u.ids[0]: u for u in self.units}

    def _read(self):
        units = self.units
        keep = column = pending_head = False
        kind = '导入'
        names = set()
        for i,p in enumerate(self.doc.paragraphs, 1):
            e = p._p
            require(not _enabled(e,'./w:pPr/w:pageBreakBefore'), f'原件含分页 {i}')
            breaks = e.xpath('.//w:br[@w:type="column" or @w:type="page"]')
            text = ''.join(t.text or '' for t in e.xpath('.//w:t|.//m:t')).strip()
            special = e.xpath('.//w:drawing|.//m:oMath|.//w:sym|.//w:bookmarkStart|.//w:bookmarkEnd')
            if breaks:
                require(not text and not special and len(breaks)==1 and
                        breaks[0].get(qn('w:type'))=='column', f'不能无损抽取分页或段内分栏 {i}')
                column = True
                continue
            if not text and not special:
                require(not e.xpath('./*[not(self::w:pPr or self::w:r)]|./w:r/*[not(self::w:rPr or self::w:t or self::w:tab)]'),
                        f'空段含未识别对象 {i}')
                continue
            starts = e.xpath('.//w:bookmarkStart')
            require(Counter(x.get(qn('w:id')) for x in starts) ==
                    Counter(e.xpath('.//w:bookmarkEnd/@w:id')), f'跨段书签 {i} 需核版')
            tags = [x.get(qn('w:name')) for x in starts]
            require(len(set(tags)-names)==len(tags), f'书签重复 {i}')
            names.update(tags)
            self.paras[i] = e
            head = bool(e.xpath('./w:pPr/w:outlineLvl[@w:val!="9"]|./w:pPr/w:pBdr/w:bottom'))
            if head:
                require(not pending_head and not keep, f'连续标题或跨题粘连 {i}')
                kind = topic(text)
            # A heading, its first question, continuation steps, image-only and
            # formula-only paragraphs must travel together, even without text.
            adjunct = not e.xpath('.//w:t[normalize-space()]') and not starts
            join = pending_head or keep or adjunct
            if join:
                require(units and not column, f'分栏跨越题图、标题或步骤 {i}')
            else:
                units.append(Unit([], kind, head, column))
            unit = units[-1]
            unit.ids.append(i)
            if not unit.label:
                unit.label = text[:28]
            unit.weight += max(1, math.ceil(len(text)/30)) + (1 if head else 0)
            unit.weight += sum(math.ceil(int(a)/108000) for a in e.xpath('.//wp:inline/wp:extent/@cy'))
            pending_head, keep, column = head, bool(p.paragraph_format.keep_with_next), False
        require(units and not pending_head and not keep, '空文档、孤标题或末题不完整')
        require(len(units) >= 6, '不足六个可独立放置的题组，不拆题凑六面')

    def propose(self):
        """Lock complementary groups when present. Split others only between units."""
        groups = []
        for u in self.units:
            if not groups or u.heading or u.column:
                groups.append([])
            groups[-1].append(u.ids[0])
        # Match complementary topics independently of their source positions.
        # Use these pairs only when they account for every source group.
        pools = {}
        for g in groups:
            pools.setdefault(self.by_id[g[0]].kind, []).append(g)
        pairs = []
        def pair(first, second):
            if all(len(pools.get(k, [])) == 1 for k in first+second):
                pairs.append([sorted(i for k in side for i in pools.pop(k)[0])
                              for side in (first, second)])
        pair(['选择'], ['判断'])
        pair(['导入'], ['选择'])
        pair(['名词解释'], ['简答'])
        pair(['公式','设计'], ['计算'])
        pair(['公式'], ['计算'])
        for kind in ('计算','作图','设计'):
            if len(pools.get(kind, [])) == 2:
                front, back = pools.pop(kind)
                if kind == '计算' and len(pools.get('简答', [])) == 1:
                    front = sorted(front + pools.pop('简答')[0])
                pairs.append([front, back])
        faces = None
        if not pools and len(pairs) == 3:
            faces = list(chain.from_iterable(sorted(pairs, key=lambda pair: pair[0][0])))
        if faces is None:
            # Prefer a natural section or prior column boundary near a balanced cut.
            weights = [0]
            for u in self.units:
                weights.append(weights[-1]+u.weight)
            faces = []
            lo = 0
            for remaining in range(6, 1, -1):
                target = (weights[-1]-weights[lo])/remaining
                def score(i):
                    u = self.units[i]
                    penalty = 0 if u.heading or u.column else .34
                    return abs(weights[i]-weights[lo]-target)/target+penalty
                hi = min(range(lo+1, len(self.units)-remaining+2), key=score)
                faces.append([u.ids[0] for u in self.units[lo:hi]])
                lo = hi
            faces.append([u.ids[0] for u in self.units[lo:]])
        return dict(source_sha256=self.sha, cards=[dict(front=a,back=b) for a,b in zip(faces[::2],faces[1::2])],
                    back_gaps_mm={})

    def inspect(self):
        return dict(plan=self.propose(), units=[vars(u) for u in self.units],
                    pitch_mm=round(self.pitch,3), cuts_x_mm=self.x)

    def order(self, plan):
        require(set(plan)=={'source_sha256','cards','back_gaps_mm'} and plan['source_sha256']==self.sha,
                '分组计划不属于本次原稿')
        cards = plan['cards']
        require(isinstance(cards,list) and len(cards)==3 and all(set(c)=={'front','back'} for c in cards),
                '需要三对正反面')
        faces = [c['front'] for c in cards]+[c['back'] for c in reversed(cards)]
        require(all(isinstance(f,list) and f and all(type(n)==int for n in f) and f==sorted(f)
                    for f in faces), '每面须依原序列出完整题组')
        require(sorted(chain.from_iterable(faces))==sorted(self.by_id), '题组缺失、重复或拆题')
        # Preserve the order of questions within a topic as read card by card.
        logical = [i for c in cards for side in ('front','back') for i in c[side]]
        for kind in {u.kind for u in self.units}:
            ids = [i for i in logical if self.by_id[i].kind==kind]
            require(ids==sorted(ids), '同一题型的标题或题序发生颠倒 '+kind)
        gaps = plan['back_gaps_mm']
        can_gap = {str(i) for f in faces[3:] for i in f[1:] if self.by_id[i].heading}
        require(isinstance(gaps,dict) and set(gaps)<=can_gap and
                all(type(v) in (int,float) and .5<=v<=30 for v in gaps.values()),
                '仅能在背面不同题型之间加留白')
        return [[n for i in f for n in self.by_id[i].ids] for f in faces]

    def build(self, plan, height):
        faces = self.order(plan)
        if height is not None:
            require(type(height) in (float,int) and 20<=height<=275, '卡片高度超出可裁切范围')
        doc = Document(BytesIO(self.raw))
        body = doc._element.body
        sec = body.sectPr
        for n in list(body):
            body.remove(n)
        sec.find(qn('w:pgMar')).set(qn('w:top'),str(round(CONTENT_TOP/MM)))
        highest = max([99]+[int(v) for v in self.doc._element.xpath('//wp:docPr/@id')])
        require(highest < 4294967283, '对象编号不可用')
        for k, ids in enumerate(faces):
            p = divider(k)
            if not k and height is not None:
                for offset,pos in enumerate(self.marks(height)):
                    guide(p, highest+1+offset, *pos)
            body.append(p)
            for i in ids:
                gap = plan['back_gaps_mm'].get(str(i))
                if gap:
                    body.append(divider(0, round(gap/MM)))
                body.append(deepcopy(self.paras[i]))
        body.append(sec)
        xml = ET.tostring(doc._element,xml_declaration=True,encoding='utf-8',standalone=True)
        buf = BytesIO()
        with ZipFile(BytesIO(self.raw)) as inp, ZipFile(buf,'w') as out:
            for z in inp.infolist():
                out.writestr(z,xml if z.filename==MAIN else inp.read(z))
        return buf.getvalue()

    def marks(self,height):
        bottom = CUT_TOP+height
        for x in self.x:
            yield x-.08,CUT_TOP-4,.16,4
            yield x-.08,bottom,.16,4
        for y in (CUT_TOP,bottom):
            yield self.x[0]-3.1,y-.08,3.1,.16
            yield self.x[3],y-.08,3.1,.16

    def verify(self,raw,plan,height):
        """Read back every package member and original paragraph, not just its text."""
        faces = self.order(plan)
        with ZipFile(BytesIO(raw)) as z, ZipFile(BytesIO(self.raw)) as base:
            require(z.namelist()==base.namelist() and not z.testzip(), 'Word 部件增减或损坏')
            require(all(z.read(n)==base.read(n) for n in z.namelist() if n!=MAIN),
                    '原图、样式、关系或其他部件变化')
            with ZipFile(BytesIO(self.build(plan,height))) as rebuilt:
                require(z.read(MAIN)==rebuilt.read(MAIN), '候选与核定分组、分栏或裁线不符')
        d = Document(BytesIO(raw))
        ids = d._element.xpath('//wp:docPr/@id')
        require(len(ids)==len(set(ids)), '图件或裁切标记编号重复')
        actual = [[]]
        for p in d.paragraphs:
            br = p._p.xpath('.//w:br[@w:type="page" or @w:type="column"]')
            if br:
                want = 'page' if len(actual)==3 else 'column'
                require(len(br)==1 and br[0].get(qn('w:type'))==want, '分页或分栏次序错误')
                actual.append([])
            elif p._p.xpath('.//w:t|.//m:oMath|.//wp:inline|.//w:sym|.//w:bookmarkStart'):
                actual[-1].append(canonical(p._p))
        require(actual==[[canonical(self.paras[n]) for n in f] for f in faces], '正背题图、段落或字符格式不符')
        return dict(paragraphs=len(self.paras),units=len(self.units),bookmarks=len(d._element.xpath('//w:bookmarkStart')),
                    pictures=len(d.inline_shapes),equations=len(d._element.xpath('//m:oMath')),
                    characters=sum(len(p.text) for p in d.paragraphs),page_order=faces)


def child(parent,tag,**attrs):
    node = OxmlElement('w:'+tag)
    for key,val in attrs.items():
        node.set(qn('w:'+key),str(val))
    parent.append(node)
    return node


def divider(k, height=20):
    p = OxmlElement('w:p')
    pp = child(p,'pPr')
    for prop in ('keepNext','widowControl','snapToGrid'):
        child(pp,prop,val=0)
    child(pp,'spacing',before=0,after=0,line=height,lineRule='exact')
    rp = child(pp,'rPr')
    child(rp,'sz',val=2)
    child(rp,'szCs',val=2)
    if k:
        child(child(p,'r'),'br',type='page' if k==3 else 'column')
    return p


def guide(p, number, x, y, w, h):
    x,y,w,h = [round(v*36000) for v in (x,y,w,h)]
    node = child(child(p,'r'),'drawing')
    node.append(ET.fromstring(f'''<wp:anchor xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{3900+number}" behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1">
 <wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>{x}</wp:posOffset></wp:positionH><wp:positionV relativeFrom="page"><wp:posOffset>{y}</wp:posOffset></wp:positionV>
 <wp:extent cx="{w}" cy="{h}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>
 <wp:docPr id="{number}" name="裁切线 {number-99}"/><wp:cNvGraphicFramePr/>
 <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/><wps:spPr>
 <a:xfrm><a:off x="0" y="0"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
 <a:solidFill><a:srgbClr val="858585"/></a:solidFill><a:ln><a:noFill/></a:ln></wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor>'''))
