"""Opt-in WPS on macOS. Collect bound previews, never submit to a printer."""
import json, io, stat, re, sys, subprocess, tempfile, time, uuid
from zipfile import ZipFile
from pathlib import Path
from crb_scan import digest
from one_page import create_candidate, require, signature
from check_content import path_parts
from patch_docx import zip_name,MAX_PACKAGE,MAX_MEMBER

def precheck(raw):
    """Permit empty WPS directory records for viewing only. Open byte-exact copies."""
    with ZipFile(io.BytesIO(raw)) as archive:
        entries=archive.infolist()
        require(len({i.filename for i in entries})==len(entries) and sum(i.file_size for i in entries)<=MAX_PACKAGE,
                '文件重复或过大')
        if not any(i.is_dir() for i in entries):return signature(raw)
        view=io.BytesIO()
        with ZipFile(view,'w') as test:
            for i in entries:
                if i.is_dir():
                    require(i.file_size==0 and not stat.S_ISLNK(i.external_attr>>16) and path_parts(i.filename[:-1]),'目录记录非法')
                else:
                    zip_name(i,'preview')
                    require(i.file_size<=MAX_MEMBER,'部件过大')
                    test.writestr(i,archive.read(i))
        return signature(view.getvalue())

def raster(pdf,screen,source,info):
    import pypdfium2 as pdfium
    pages=[]
    with pdfium.PdfDocument(pdf) as doc:
        for i in range(len(doc)):
            page=doc[i]
            w,h=page.get_size()
            require(abs(w-595.3)<1.1 and abs(h-841.9)<1.1,'WPS 实际纸型并非 A4 纵向')
            scale=3 if len(doc)==1 else 1.75
            bitmap=page.render(scale=scale)
            image=bitmap.to_pil()
            out=pdf.with_name(f'page-{i+1}.png')
            image.save(out)
            item=dict(page=i+1,pt=[w,h],image=out.name,sha256=digest(out))
            if len(doc)==1:
                gray=pdf.with_name('gray.png')
                image.convert('L').save(gray)
                item.update(gray=gray.name,gray_sha256=digest(gray))
            pages.append(item)
            bitmap.close();page.close()
    require(pages and len(pages)==info['panel_pages'],'WPS 页数与输出不符')
    if info.get('preview_pages'):require(len(pages)==info['preview_pages'],'预览和导出页数不一致')
    return dict(info,source_sha256=digest(source),pdf_sha256=digest(pdf),pages=pages,
                screenshots={p.name:digest(p) for p in screen},physical_print='not_run',
                visual_review='required')

def capture(source,parent):
    """Caller must have current WPS permission and supply a new review work area."""
    require(sys.platform=='darwin','WPS 实显只适用于已授权 Mac 会话')
    require(parent.is_dir() and not parent.is_symlink() and source.is_file() and not source.is_symlink(),'输入或目录异常')
    require(parent.resolve().is_relative_to(Path.home()/'Desktop') and 'output' not in parent.resolve().parts,
            '仅在桌面课程工作目录中取证')
    require(source.suffix.lower()=='.docx','仅支持受检 Word 副本')
    original=digest(source)
    precheck(source.read_bytes())
    directory=parent.resolve()/('CRB2-'+original[:10]+uuid.uuid4().hex[:10])
    directory.mkdir(mode=0o700)
    copy=directory/(directory.name+'.docx');pdf=copy.with_suffix('.pdf')
    create_candidate(copy,source.read_bytes())
    require(digest(copy)==original,'副本变化')
    app=Path('/Applications/wpsoffice.app')
    def cmd(args,timeout=30):
        proc=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=timeout)
        if proc.returncode:raise RuntimeError((proc.stdout+proc.stderr).strip()[-350:])
        return proc.stdout.strip()
    version=cmd(['plutil','-extract','CFBundleShortVersionString','raw',app/'Contents/Info.plist'])
    info={'engine':'WPS Office','version':version,'platform':'macOS '+cmd(['sw_vers','-productVersion'])}
    log=directory/'actions.log'
    with tempfile.TemporaryDirectory(dir=parent) as td:
        swift=Path(td).resolve()/'evidence'
        cmd(['swiftc',Path(__file__).with_name('wps_preview.swift'),'-o',swift],90)
        def step(action):
            res=cmd([swift,directory,action],55)
            if res=='retry-active':res=cmd([swift,directory,action],55)
            require(res!='retry-active','WPS 窗口不可用')
            with log.open('a',encoding='utf-8') as file:print(action,res,file=file)
            return res
        def state(expected):
            last=''
            for _ in range(24):
                try:last=step('state')
                except RuntimeError as exc:last=str(exc)
                if last.startswith(expected):return last
                time.sleep(.3)
            raise RuntimeError('未能绑定 WPS 当前副本 '+last)
        step('preflight')
        cmd(['open','-g','-a',app,copy])
        state('doc')
        time.sleep(1.8)
        step('screen')
        step('preview')
        state('preview')
        time.sleep(.6)
        preview=step('state')
        m=re.search(r'/共\s*(\d+)\s*页',preview)
        info.update(preview_pages=int(m[1]) if m else None,display=preview)
        step('preview-screen')
        step('exit-preview')
        state('doc')
        step('panel')
        state('modal')
        time.sleep(.55)
        info['panel_pages']=int(step('local-pdf').split()[-1])
        time.sleep(.6)
        step('set-name')
        time.sleep(.35)
        visited=set()
        fallback=0
        for _ in range(len(directory.parts)+2):
            result=step('next-folder')
            if result=='ready':break
            if result in visited:
                fallback+=1
                result=step('ancestor-'+str(fallback))
                if result=='ready':break
            visited.add(result)
            time.sleep(.4)
        else:raise ValueError('没有到达指定临时目录')
        step('save-pdf')
        state('doc')
        for _ in range(50):
            if pdf.exists() and pdf.stat().st_size and b'%%EOF' in pdf.read_bytes()[-2048:]:break
            time.sleep(.3)
        require(pdf.is_file() and not pdf.is_symlink(),'无完整 WPS PDF')
        require(digest(copy)==digest(source)==original,'WPS 会话期间原稿或副本已变化')
        step('close')
    report=raster(pdf,[directory/'screen.png',directory/'preview-screen.png'],source,info)
    report['copy_sha256']=digest(copy)
    path=directory/'wps.json'
    create_candidate(path,json.dumps(report,ensure_ascii=False,indent=2).encode())
    return dict(report=str(path),pages=len(report['pages']),pdf=str(pdf),review_required=True)
