"""Local, content-addressed evidence cache. Never cache sign-off, Word edits or a release."""
from pathlib import Path
import json, os, shutil, platform, tempfile, zipfile, hashlib, plistlib
import importlib.metadata as md
from functools import lru_cache
from crb_bank import fingerprint,load
from crb_scan import digest
from one_page import require,create_candidate

@lru_cache(maxsize=2048)
def _digest(path,size,mtime,ctime,inode):
    return digest(path)

def identity(p):
    if not p.is_file():return None
    s=p.stat()
    return _digest(p,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino)

def environment():
    base=Path(__file__).resolve().parents[1]
    code={str(p.relative_to(base)):identity(p) for p in base.rglob('*') if p.is_file() and p.suffix in ('.py','.json','.swift','.md','.yaml')}
    versions={}
    for name in 'python-docx pillow lxml pypdfium2 pdfplumber numpy python-pptx pypdf'.split():
        try:versions[name]=md.version(name)
        except md.PackageNotFoundError:versions[name]=None
    fonts={}
    for root in map(Path,('/System/Library/Fonts','/Library/Fonts',Path.home()/'Library/Fonts','/usr/share/fonts',Path.home()/'.local/share/fonts')):
        if not root.is_dir():continue
        for f in root.rglob('*'):
            if f.suffix.lower() not in ('.ttf','.otf','.ttc','.dfont'):continue
            info=f.stat()
            relevant=any(x in f.name.lower() for x in ('heiti','arial','times','songti','symbol','cambria','pingfang','stix','math','noto','liberation','dejavu','helvetica'))
            fonts[str(f)]=identity(f) if relevant else [info.st_size,info.st_mtime_ns,info.st_ctime_ns]
    tools={n:identity(Path(shutil.which(n))) if shutil.which(n) else None for n in ('soffice','swift','swiftc')}
    if shutil.which('soffice'):
        exe=Path(shutil.which('soffice')).resolve()
        if len(exe.parents)>=3:
            for f in (exe.parents[2]/'native/libreoffice-headless/libreoffice').glob('*.app/Contents/Info.plist'):
                tools['lo']=identity(f)
                tools['lo_exe']=identity(f.parent/'MacOS/soffice')
    wps=Path('/Applications/wpsoffice.app/Contents/Info.plist')
    tools['wps_manifest']=identity(wps)
    if wps.exists():
        tools['wps_version']=plistlib.loads(wps.read_bytes()).get('CFBundleShortVersionString')
    return dict(python=platform.python_version(),os=platform.platform(),deps=versions,tools=tools,
                fonts=fingerprint(fonts),rules=fingerprint(code),locale=os.environ.get('LANG',''))

def package_hash(p):
    """Ignore only ZIP timestamps. Retain all package parts including document properties."""
    with zipfile.ZipFile(p) as z:
        return fingerprint([(n,hashlib.sha256(z.read(n)).hexdigest()) for n in sorted(z.namelist())])

class Cache:
    def __init__(self,root,context=None):
        from crb_edit import ordinary
        self.root=Path(root).absolute()
        ordinary(self.root)
        require('output' not in self.root.parts,'缓存不能写入交付目录')
        self.root.mkdir(exist_ok=True,mode=0o700)
        require(self.root.is_dir() and not self.root.is_symlink(),'必须使用普通缓存目录')
        self.env=context or environment()
        self.stats=[]
    def address(self,group,key):
        return self.root/fingerprint([group,key,self.env])
    def get(self,group,key):
        folder=self.address(group,key)
        data=folder/'payload';meta=folder/'bound.json'
        require(not any(i.is_symlink() for i in (folder,data,meta)),'缓存路径含链接')
        status='miss';raw=None
        if folder.exists():
            require(data.is_file() and meta.is_file(),'缓存不完整，换用新目录')
            obj=load(meta)
            require(obj=={'id':folder.name,'group':group,'sha256':digest(data)},'缓存校验失败，须隔离')
            raw=data.read_bytes()
            require(hashlib.sha256(raw).hexdigest()==obj['sha256'],'缓存读取期间发生变化')
            status='hit'
        self.stats.append(dict(id=folder.name,group=group,status=status))
        return raw
    def put(self,group,key,raw):
        addr=self.address(group,key)
        with tempfile.TemporaryDirectory(dir=self.root) as t:
            part=Path(t)/'entry';part.mkdir()
            meta={'id':addr.name,'group':group,'sha256':hashlib.sha256(raw).hexdigest()}
            create_candidate(part/'payload',raw)
            create_candidate(part/'bound.json',json.dumps(meta).encode())
            if not addr.exists():
                try:part.rename(addr)
                except OSError:
                    if not addr.exists():raise
    def memo(self,group,key,produce):
        require(group in ('recognition','calculation','analysis'),'不可复用审阅或交付')
        raw=self.get(group,key)
        if raw is None:
            obj=produce()
            raw=json.dumps(obj,allow_nan=False,ensure_ascii=False).encode()
            self.put(group,key,raw)
        return json.loads(raw)
    def render(self,paths,dest,renderer):
        dest.mkdir(exist_ok=False)
        out={p:dest/(p.stem+'.pdf') for p in paths}
        keys={p:package_hash(p) for p in paths};pending=[]
        for p,key in keys.items():
            raw=self.get('render',key)
            if raw is None:pending.append(p)
            else:create_candidate(out[p],raw)
        if pending:
            with tempfile.TemporaryDirectory(dir=dest) as t:
                pdfs=renderer(pending,Path(t)/'new')
                for p,pdf in pdfs.items():
                    raw=pdf.read_bytes()
                    require(raw.startswith(b'%PDF') and b'%%EOF' in raw[-2048:] and package_hash(p)==keys[p],'渲染证据异常')
                    create_candidate(out[p],raw);self.put('render',keys[p],raw)
        return out
