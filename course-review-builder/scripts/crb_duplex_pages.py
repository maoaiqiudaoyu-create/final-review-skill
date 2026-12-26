"""Check the six printed faces in physical front-view coordinates."""
from collections import Counter

import numpy as np
import pypdfium2 as pdfium

from crb_bank import load
from crb_duplex import CUT_TOP
from crb_release import wps_check
from crb_scan import digest
from one_page import require

PT_MM = 25.4/72


def measure(sheet, path, height=None, images=None):
    """No marks in a sizing probe. For both final renders check all 12 front marks."""
    cards = []
    with pdfium.PdfDocument(path) as book:
        require(len(book)==2, f'双面共需两页，实测 {len(book)} 页，重新分配完整题组')
        for side,pg in enumerate(book):
            width,h = pg.get_size()
            require(abs(width-595.3)<1.1 and abs(h-841.9)<1.1, '不是纵向 A4')
            im = pg.render(scale=3).to_pil().convert('RGB')
            gray = im.convert('L')
            if images:
                for data,label in ((im,'color'),(gray,'gray')):
                    with (images/f'{label}-{side+1}.png').open('xb') as out:
                        data.save(out,format='PNG')
            scale = 3/PT_MM
            ink = np.asarray(gray)<235
            if height is not None and side==0:
                for x,y,w,d in sheet.marks(height):
                    # Inspect the entire length, not a single incidental dark pixel.
                    region = ink[round((y-.3)*scale):round((y+d+.3)*scale),
                                 round((x-.3)*scale):round((x+w+.3)*scale)]
                    require(region.any(axis=0 if w>d else 1).sum()>=max(w,d)*scale*.8,
                            '正面缺少裁切标记或位置不对')
                    region[:,:] = False
            rows,cols = np.nonzero(ink)
            require(len(rows), '存在空白面')
            yy = (rows+.5)/scale
            xx = (cols+.5)/scale
            if side:
                xx = width*PT_MM-xx
            require(xx.min()>=sheet.x[0] and xx.max()<=sheet.x[3], '裁切区外有内容')
            for i,(l,r) in enumerate(zip(sheet.x,sheet.x[1:])):
                chosen = (xx>=l)&(xx<r)
                require(chosen.any(),f'第 {side+1} 页存在空栏')
                x,y = xx[chosen],yy[chosen]
                pad = [x.min()-l,r-x.max(),y.min()-CUT_TOP]
                if height is not None:
                    pad.append(CUT_TOP+height-y.max())
                    require(min(pad)>0, '内容触及裁切线，须扩大裁切高度或移动整题')
                cards.append(dict(page=side+1,card=i+1,bottom_mm=round(float(y.max()),3),
                                  clearance_mm=[round(float(n),3) for n in pad]))
    return cards


def paths(path, sheet, height=None):
    """Collect actual WPS ink objects after separating marks by their geometry."""
    marks = [] if height is None else [
        (x,y,x+w,y+h) for x,y,w,h in sheet.marks(height)]
    items = []
    with pdfium.PdfDocument(path) as book:
        for side,pg in enumerate(book):
            _,h = pg.get_size()
            for obj in pg.get_objects():
                x,b,r,t = obj.get_bounds()
                rect = (x,h-t,r,h-b)
                if not side and marks:
                    match = next((m for m in marks if all(abs(a*PT_MM-z)<.12 for a,z in zip(rect,m))),None)
                    if match:
                        marks.remove(match)
                        continue
                col = min(range(3),key=lambda i: abs((x+r)*PT_MM/2-sheet.x[i]-sheet.pitch/2))
                local = x-sheet.x[col]/PT_MM
                items.append((obj.type,r-x,t-b,local))
    require(not marks, 'WPS 裁切标记坐标异常')
    return items


def compare_paths(base,derived):
    """Be conservative if the renderer regrouped text, pictures or formula fragments."""
    require(len(base)==len(derived) and base, 'WPS 原稿和双面稿图文对象数不一致')
    # Order differs after imposition. Match by type, size and in-column position.
    from collections import defaultdict
    by_width = defaultdict(list)
    for item in base:
        by_width[(item[0],int(item[1]*10))].append(item)
    for kind,w,h,x in derived:
        bucket = int(w*10)
        candidates = [(abs(ww-w)+abs(hh-h)+abs(xx-x),key,j)
                      for key in ((kind,bucket+n) for n in (-1,0,1))
                      for j,(_,ww,hh,xx) in enumerate(by_width[key])
                      if abs(ww-w)<.06 and abs(hh-h)<.06 and abs(xx-x)<.4]
        require(candidates,'WPS 出现未解释的图文尺寸或栏内位置差异')
        _,key,j = min(candidates)
        by_width[key].pop(j)
    return {str(k):v for k,v in Counter(a[0] for a in base).items()}


def evidence(sheet, height, candidate, reference, proof, version, images=None):
    records = []
    for path,expected,n in [(reference,sheet.sha,1),(proof,digest(candidate),2)]:
        info = wps_check(path,expected,n==1)
        report = load(path)
        require(report['panel_pages']==report['preview_pages']==n, '原稿须为一页，裁切稿须为两页')
        require(report['version']==version, 'WPS 版本不一致，须用同环境重新取证')
        records.append(dict(path=str(path),sha256=info['wps_sha256'],pdf=report['pdf_sha256']))
    def pdf(p):
        return p.parent/(p.parent.name+'.pdf')
    compared = compare_paths(paths(pdf(reference),sheet),paths(pdf(proof),sheet,height))
    if images:
        images.mkdir(mode=0o700)
    faces = measure(sheet,pdf(proof),height,images)
    return dict(wps=records,faces=faces,matched_objects=compared,
                min_clearance_mm=min(min(f['clearance_mm']) for f in faces))
