"""Read-only review of WPS PDFs and page images. No printer or GUI access.

A simulation describes paper-edge loss and grayscale sampling. A clean
simulation is not proof of legibility, content fidelity, or a physical print.
"""
from pathlib import Path
import json
import numpy as np
from PIL import Image
from crb_format import sha, need, fingerprint

def checked(path,digest):
    p=Path(path)
    need(p.is_file() and not p.is_symlink() and sha(p.read_bytes())==digest,p.name,'摘要失配')
    return p

def nearby(folder,name,digest):
    need(Path(name).name==name and name not in ('','.','..'),name,'页图必须位于证据目录')
    return checked(folder/name,digest)

def layout_columns(geometry,image_width):
    cols=geometry['cols']
    margin=geometry['pgMar']
    count=int(cols.get('num',1))
    need(count in (1,3) and cols.get('equalWidth','1') in ('1','true'),count,'仅支持整页或等宽三栏')
    page=int(geometry['pgSz']['w'])
    left,right=int(margin['left']),int(margin['right'])
    gap=int(cols.get('space','0'))
    pitch=(page-left-right+gap)/count
    boundaries=[0]+[round((left+i*pitch-.5*gap)/page*image_width) for i in range(1,count)]+[image_width]
    return list(zip(boundaries,boundaries[1:]))

def bands(mask):
    """Horizontal ink bands, including diagrams. They are not inferred question IDs."""
    a=np.any(mask,axis=1)
    hits=np.flatnonzero(np.diff(a.astype('i1'),prepend=0,append=0))
    pairs=hits.reshape((-1,2))
    return [list(map(int,p)) for p in pairs]

def describe(im,geometry):
    gray=im.convert('L')
    ink=np.asarray(gray)<192
    yy,xx=np.nonzero(ink)
    w,h=im.size
    need(len(xx)>0 and min(int(xx.min()),int(yy.min()),w-1-int(xx.max()),h-1-int(yy.max()))>0,'实页','空白或墨迹触边')
    columns=[]
    for a,b in layout_columns(geometry,w):
        data=ink[:,a:b]
        runs=bands(data)
        columns.append(dict(x=[a,b],ink=int(data.sum()),line_bands=runs,
                            band_signature=fingerprint(runs),rgb=sha(im.crop((a,0,b,h)).tobytes()),
                            extent_pt=[round(runs[0][0]*842/h,2),round(runs[-1][1]*842/h,2)] if runs else None))
    box=list(map(int,(xx.min(),yy.min(),xx.max()+1,yy.max()+1)))
    return dict(rgb=sha(im.tobytes()),gray=sha(gray.tobytes()),pixels=list(im.size),ink_box=box,
                columns=columns,ink_count=int(len(xx)),overlap_band_estimate_only=True)

def print_risk(im,report,preview=None):
    """Center the whole page on nominal A4. Count clipped source pixels once each."""
    gray=im.convert('L')
    width,height=im.size
    mask=np.asarray(gray)<192
    full=report['ink_count']
    l,t,r,b=report['ink_box']
    output=[]
    for pct in (100,97,95):
        k=pct/100
        mx,my=(1-k)*105,(1-k)*148.5
        edges=[round(x,3) for x in (mx+210*k*l/width,my+297*k*t/height,
                                    mx+210*k*(width-r)/width,my+297*k*(height-b)/height)]
        losses={}
        for margin in (3,5,7,10):
            dx=max(0,round((margin-mx)/(210*k)*width))
            dy=max(0,round((margin-my)/(297*k)*height))
            losses[str(margin)]=full-int(mask[dy:height-dy,dx:width-dx].sum())
        sampled={}
        for dpi in (96,150):
            size=(round(210*dpi/25.4*k),round(297*dpi/25.4*k))
            small=gray.resize(size,Image.Resampling.LANCZOS)
            values=np.asarray(small)
            projected=(values<192).sum()
            # Closely spaced strokes can merge even if no ink is clipped.
            weak=0; tested=0
            for col in report['columns']:
                a,z=col['x']
                a=round(a*size[0]/width);z=round(z*size[0]/width)
                for top,bottom in col['line_bands']:
                    y1=int(top*size[1]/height);y2=min(size[1],int(bottom*size[1]/height)+1)
                    tested+=1
                    if int(values[y1:y2,a:z].min())>=160:weak+=1
            sampled[str(dpi)]=dict(gray_sha256=sha(small.tobytes()),size=list(size),
                                    ink_px=int(projected),weak_bands=weak,bands_tested=tested)
            if preview is not None:preview(pct,dpi,small)
        output.append(dict(scale_pct=pct,nearest_ink_mm_LTRB=edges,
                           lost_source_pixels_by_margin_mm=losses,gray_dpi=sampled))
    return output

def data_for_image(obj,height):
    x,b,r,t=obj.get_bounds()
    return dict(pixel_dimensions=list(obj.get_px_size()),
                box_pt=[round(x,3),round(height-t,3),round(r,3),round(height-b,3)])

def inspect_pages(index,source,geometry,preview=None):
    """Re-render locally and check every page against its bound export."""
    import pypdfium2 as pdfium
    path=Path(index)
    need(path.is_file() and not path.is_symlink(),path,'WPS 证据缺失')
    info=json.loads(path.read_text())
    folder=path.parent
    checked(source,info['source_sha256'])
    checked(folder/(folder.name+'.docx'),info['source_sha256'])
    need(info['copy_sha256']==info['source_sha256'] and info['engine']=='WPS Office',folder.name,'WPS 证据不一致')
    need(set(info['screenshots'])=={'screen.png','preview-screen.png'},folder.name,'WPS 缺视图')
    for name,digest in info['screenshots'].items():nearby(folder,name,digest)
    pdf=checked(folder/(folder.name+'.pdf'),info['pdf_sha256'])
    pages=[]
    with pdfium.PdfDocument(pdf) as doc:
        need(0<len(doc)==len(info['pages'])==info['preview_pages']==info['panel_pages'],folder.name,'导出页数与预览不符')
        if geometry['cols'].get('num')=='3':need(len(doc)==1,folder.name,'三栏打印稿超页')
        for i,entry in enumerate(info['pages'],1):
            need(entry['page']==i,folder.name,'页码顺序错误')
            png=nearby(folder,entry['image'],entry['sha256'])
            with Image.open(png) as file:im=file.convert('RGB')
            if 'gray' in entry:
                gray=nearby(folder,entry['gray'],entry['gray_sha256'])
                with Image.open(gray) as file:
                    need(file.size==im.size and file.convert('L').tobytes()==im.convert('L').tobytes(),i,'灰度图不符')
            page=doc[i-1]
            try:
                w,h=page.get_size()
                need(list((w,h))==entry['pt'] and abs(w-595.3)<1.1 and abs(h-841.9)<1.1,i,'实页纸型漂移')
                frame=page.render(scale=3 if len(doc)==1 else 1.75)
                try:
                    rendered=frame.to_pil().convert('RGB')
                    need(im.size==rendered.size and rendered.tobytes()==im.tobytes(),i,'页图与导出 PDF 不一致')
                finally:frame.close()
                images=[data_for_image(o,h) for o in page.get_objects(filter=[3])]
                for image in images:
                    x,t,r,b=image['box_pt']
                    need(0<x<r<w and 0<t<b<h,i,'图件越界')
            finally:page.close()
            d=describe(im,geometry)
            d.update(page=i,point_size=[w,h],images=images,
                     print_simulation=print_risk(im,d,(lambda p,dpi,pic:preview(i,p,dpi,pic)) if preview else None))
            pages.append(d)
    return dict(engine=info['engine'],version=info['version'],platform=info['platform'],
                export_hash=info['pdf_sha256'],source_hash=info['source_sha256'],
                pages=pages,physical_print='not_run',needs_visual_review=True)

def compare_pages(a,b):
    """Compare all pages, including wraps, color, gray and actual image frames."""
    for key in ('engine','version','platform'):
        need(a[key]==b[key],key,'渲染环境不一致')
    need(len(a['pages'])==len(b['pages']),'全部','页数变化')
    for left,right in zip(a['pages'],b['pages']):
        i=left['page']
        for key in ('page','point_size','pixels','ink_box','images'):
            need(left[key]==right[key],i,'页面或图文位置变化 '+key)
        need(len(left['columns'])==len(right['columns']),i,'栏数变化')
        for n,(x,y) in enumerate(zip(left['columns'],right['columns']),1):
            need(x['line_bands']==y['line_bands'],i,f'第 {n} 栏换行或墨迹位置漂移')
            need(x['rgb']==y['rgb'],i,f'第 {n} 栏像素漂移')
        for key in ('rgb','gray','print_simulation'):
            need(left[key]==right[key],i,'同尺度图或缩放结果漂移 '+key)
    return dict(pages=len(a['pages']),images=sum(len(p['images']) for p in a['pages']),
                equal_pixels=True,equal_gray=True,equal_bands=True,equal_positions=True)
