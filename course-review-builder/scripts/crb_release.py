"""Bind the review to immutable inputs, actual WPS pages and the precise selected DOCX."""
from pathlib import Path
import json, re
from check_content import course_path
from crb_scan import digest
from crb_bank import load, Bank
from crb_edit import ordinary, unlocked
from crb_wps import capture
from one_page import require

REVIEW=('originals','derivations','conditions','figures_and_formulas','scope_and_versions')
VISUAL=('page_edges','type_and_symbols','questions_and_figures','last_line','preview_scale')
SHEET=('three_columns','cues','gray_and_color')

def bound(directory,rel,expected):
    path=course_path(directory.resolve(strict=True),rel)
    require(path.is_file() and digest(path)==expected,'证据已改变 '+rel)
    return path

def wps_check(path,expected,sheet):
    import pypdfium2 as pdfium
    from PIL import Image, ImageChops
    ordinary(path)
    d=load(path)
    base=path.parent
    require(d['engine']=='WPS Office' and d['version'] and d['physical_print']=='not_run','WPS 实证类型不符')
    require(d['copy_sha256']==d['source_sha256']==expected,'WPS 实显已过期')
    bound(base,base.name+'.docx',expected)
    pdf=bound(base,base.name+'.pdf',d['pdf_sha256'])
    require(set(d['screenshots'])=={'screen.png','preview-screen.png'},'缺 WPS 视图或预览')
    for k,h in d['screenshots'].items():
        with Image.open(bound(base,k,h)) as im:im.verify()
    pages=d['pages']
    require(len(pages)==d['panel_pages'] and len(pages)>0 and
            d['preview_pages'] in (None,len(pages)),'预览与系统 PDF 页数不一致')
    if sheet:require(len(pages)==1,'WPS 一页纸超页')
    with pdfium.PdfDocument(pdf) as document:
        require(len(document)==len(pages),'非完整页面')
        for n,m in enumerate(pages,1):
            require(m['page']==n,'页序错误')
            page=document[n-1]
            width,height=page.get_size()
            require(abs(width-595.3)<1.1 and abs(height-841.9)<1.1,'WPS 纸型非竖向 A4')
            bitmap=page.render(scale=3 if len(pages)==1 else 1.75)
            with Image.open(bound(base,m['image'],m['sha256'])) as im:
                require(not ImageChops.difference(bitmap.to_pil().convert('RGB'),im.convert('RGB')).getbbox(),'页图不是本次输出')
                gray=im.convert('L')
                extent=gray.point(lambda v:255 if v<205 else 0).getbbox()
                require(extent and min(extent[0],extent[1],im.width-extent[2],im.height-extent[3])>1,'空白或触及纸边')
                if sheet:
                    with Image.open(bound(base,m['gray'],m['gray_sha256'])) as proof:
                        require(not ImageChops.difference(gray,proof).getbbox(),'灰度证据不符')
            bitmap.close();page.close()
    return dict(wps_sha256=digest(path),docx=expected,numbered_pages=list(range(1,len(pages)+1)),
                observed_preview=d['display'],physical_print=False)

def template(root,dest,proofs,work=None):
    from crb import verify
    verify(root,dest)
    r=load(dest/'receipt.json')
    require(r['sources_verified'],'须带原件试排')
    specs=r['selected']
    require(set(proofs)<=set(specs),'实证对应错误版本')
    plan=dict(revision=r['revision'],receipt=digest(dest/'receipt.json'),mode=r['mode'],review={k:'' for k in REVIEW},files={})
    for kind,s in specs.items():
        require(s['proxy_ok'],'先修复兼容预览中的错误 '+kind)
        doc=dest/'candidates'/s['name']
        require(unlocked(doc),'文件已被打开 '+s['name'])
        if kind not in proofs:
            require(work,'缺少 WPS 证据 '+kind)
            proofs[kind]=Path(capture(doc,work)['report'])
        proof=proofs[kind].absolute()
        info=wps_check(proof,s['sha256'],kind=='sheet')
        if r.get('version') in ('3.0.0','3.1.0'):
            observed=load(proof)
            require(observed.get('preview_pages')==observed['panel_pages'],'没有完整 WPS 预览页数')
            require(observed['version']==r['environment']['tools'].get('wps_version'),'WPS 版本变化，需重验')
        checks=VISUAL+(SHEET if kind=='sheet' else ())
        plan['files'][kind]=dict(info,proof=str(proof),review={k:'' for k in checks},pages_seen=[])
    return plan

def validate_notes(notes,expected):
    require(set(notes)==set(expected),'缺验收栏目')
    for key,n in notes.items():
        require(isinstance(n,str) and len(n.strip())>=4 and not re.search('未验|待验|待查|未通过|待复核|TODO|未处理',n,re.I),'需真实复核 '+key)

def deliver(root,dest,review,output,origins,mode,tag='',resume=False):
    from crb_transaction import publish
    ordinary(root);ordinary(dest);ordinary(output);ordinary(review)
    require(output.name=='output' and output.is_dir(),'只可选择已确认的课程 output 目录')
    require(not output.resolve().is_relative_to(dest.resolve()),'成品与试排须分开')
    require(re.fullmatch(r'[A-Za-z0-9一-龥._（）-]{0,35}',tag),'版本标记含路径或非法字符')
    files={review:digest(review)}
    plan=load(review)
    require(plan['mode']==mode,'交付范围与本次授权不符')
    spec=template(root,dest,{k:Path(f['proof']) for k,f in plan['files'].items()})
    for field in ('revision','receipt','mode'):require(plan[field]==spec[field],'过期验收 '+field)
    require(spec['files'].keys()==plan['files'].keys(),'验收与交付项不一致')
    validate_notes(plan['review'],spec['review'])
    receipt=dest/'receipt.json'
    files[receipt]=spec['receipt']
    r=load(receipt)
    override=r['layout_layers']['current']
    b=Bank(root,override)
    origins=list(origins)
    require(b.rev==plan['revision'] and origins and not b.verify_sources(origins),'题库或来源已变化')
    todo=[]
    for kind,s in r['selected'].items():
        f=plan['files'][kind];expected=spec['files'][kind]
        require(f['pages_seen']==expected['numbered_pages'],'未逐页实看 '+kind)
        for key in expected:
            if key not in ('review','pages_seen'):require(expected[key]==f[key],'页面已过期 '+key)
        validate_notes(f['review'],expected['review'])
        p=bound(dest/'candidates',s['name'],f['docx'])
        target=output/(p.stem+tag+'.docx')
        require(unlocked(p) and unlocked(target) and (resume or not target.exists()) and not target.is_symlink(),'目标已存在或文档占用 '+target.name)
        todo.append((p,target,f['docx']))
        proof=Path(expected['proof'])
        files[proof]=expected['wps_sha256']
        proof_dir=proof.parent
        wps=load(proof)
        for suffix,k in (('.docx','copy_sha256'),('.pdf','pdf_sha256')):
            files[proof_dir/(proof_dir.name+suffix)]=wps[k]
        for name,h in wps['screenshots'].items():files[course_path(proof_dir,name)]=h
        for page in wps['pages']:
            files[course_path(proof_dir,page['image'])]=page['sha256']
            if 'gray' in page:files[course_path(proof_dir,page['gray'])]=page['gray_sha256']
        trial=s['trial']
        sub='retry' if trial=='sheet_fit' else 'preview'
        files[dest/'work'/sub/(trial+'.pdf')]=r['attempts'][trial]['visual']['pdf_sha256']

    def guard():
        require(all(ordinary(p).is_file() and digest(p)==h for p,h in files.items()),'验收凭据过期，请从当前实际文件复核')
        require(Bank(root,override).rev==spec['revision'] and not b.verify_sources(origins),'题库、校订或来源已变化')

    binding=dict(receipt=spec['receipt'],review=files[review],revision=spec['revision'],mode=mode)
    return publish(todo,dest,binding,guard,resume)
