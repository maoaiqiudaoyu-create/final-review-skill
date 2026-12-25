"""Isolated document rendering and a second, physical-page source census for production only."""
import subprocess,shutil,tempfile,json,zipfile,os
from pathlib import Path
from crb_scan import digest,inventory
from crb_edit import ordinary
from crb_segments import census
from crb_intake import detect,split_rows
from one_page import require,create_candidate

def convert(f,target,dest,profile):
    exe=shutil.which('soffice')
    require(exe,'未找到兼容转换器，保留原件和待核记录')
    # Isolated local profile, deny macro execution and automatic updating of document links.
    user=profile/'user';user.mkdir(parents=True)
    cfg='<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>'
    (user/'registrymodifications.xcu').write_text(cfg)
    result=subprocess.run([exe,'-env:UserInstallation='+profile.as_uri(),'--headless','--norestore','--convert-to',target,'--outdir',str(dest),str(f)],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=100)
    path=dest/(f.stem+'.'+target)
    require(result.returncode==0 and path.is_file() and not path.is_symlink(),'转换失败，保留原件另核')
    return path

def pages(file,work,ocr=False):
    """No release permission. No network, GUI or modification of the input."""
    import pypdfium2 as pdf
    p=ordinary(file); work=ordinary(work)
    ext=p.suffix.lower()
    require(ext in ('.doc','.ppt','.pdf','.docx','.pptx'),'仅支持文档、幻灯片或 PDF')
    require('output' not in work.parts and not work.exists() and p.is_file(),'只写入独立工作目录')
    orig=digest(p);work.mkdir()
    f=work/('copy'+ext);create_candidate(f,p.read_bytes())
    require(digest(f)==orig,'副本失配')
    converted=False
    if ext in ('.doc','.ppt'):
        f=convert(f,ext[1:]+'x',work,work/'legacy-profile')
        converted=True
    if ext!='.pdf':
        with zipfile.ZipFile(f) as z:
            require(not any('vbaproject' in s.lower() for s in z.namelist()),'宏内容不执行，另核')
            require(sum(i.file_size for i in z.infolist())<=256*1024**2,'大包待拆分')
    raw=inventory(f,ocr)
    c,role=detect(p.name,raw['units'])
    items,other=split_rows(dict(raw,name=p.name),c)
    visual=f if ext=='.pdf' else convert(f,'pdf',work,work/'profile')
    report=census(visual,raw,items)
    report.update(original=p.name,origin_sha256=orig,visual_sha256=digest(visual),
        source_type=ext,converted=converted,reader='原件 PDF' if ext=='.pdf' else 'LibreOffice 兼容预览',
        role=role,structure=[dict(id=i['id'],loc=i['loc'],number=i.get('number')) for i in items],
        unassigned=other,full_text_sha256=digest(f),independent_visual_signoff=False)
    with pdf.PdfDocument(visual) as d:
        require(len(d)==len(report['pages']),'分页清点不一致')
        for j,ref in enumerate(report['pages']):
            page=d[j];target=work/f'page-{j+1:04d}.png'
            bit=page.render(scale=min(2.0,2600/max(page.get_size())))
            bit.to_pil().save(target)
            bit.close();page.close()
            ref.update(preview=target.name,sha256=digest(target))
    require(orig==digest(p),'原件在清点期间变化')
    create_candidate(work/'pages.json',json.dumps(report,ensure_ascii=False,indent=2).encode())
    return report
