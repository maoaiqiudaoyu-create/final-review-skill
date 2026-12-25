"""Crash-recoverable create-only publication. Staging and journal stay outside output."""
import json
import os
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from crb_bank import fingerprint, load
from crb_edit import ordinary, unlocked
from crb_scan import digest
from one_page import create_candidate, require


def atomic_record(path,record):
    create_candidate(ordinary(path),json.dumps(record,ensure_ascii=False,sort_keys=True,indent=2).encode())
    require(load(path)==record,'交付记录回读失败')


@contextmanager
def mutex(directory):
    """OS lock disappears automatically on process termination."""
    with ordinary(directory/'guard.lock').open('a+b') as lock:
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                from fcntl import flock,LOCK_EX,LOCK_NB
                flock(lock,LOCK_EX|LOCK_NB)
        except OSError as exc:raise ValueError('此批交付正在执行，禁止并发') from exc
        yield


def publish(todo,dest,binding,guard,resume=False):
    """Publish one selected batch, or explicitly recover that exact pending batch.

    Each fully formed file becomes visible via O_EXCL-like link. The set is
    committed only when every target still has the new inode and expected hash.
    Never remove a user-owned, replaced, edited or busy file.
    """
    require(todo and len({t for _,t,_ in todo})==len(todo),'没有成品或文件名冲突')
    dest=ordinary(dest)
    dirs={ordinary(t).parent for _,t,_ in todo}
    require(len(dirs)==1,'交付目录不唯一')
    out=dirs.pop()
    require(out.is_dir() and out.name=='output' and not dest.is_relative_to(out)
            and not out.is_relative_to(dest),'工作区和课程 output 须分开')
    require(dest.stat().st_dev==out.stat().st_dev,'在同一磁盘建试排批次后再交付')
    todo=[(ordinary(p),ordinary(t),h) for p,t,h in todo]
    payload={'output':str(out),'binding':binding,
             'targets':[{'name':t.name,'source':str(p),'sha256':h} for p,t,h in todo]}
    payload=json.loads(json.dumps(payload,allow_nan=False))
    journal=ordinary(dest/('.publish-'+fingerprint([str(out),sorted(t.name for _,t,_ in todo)])[:32]))
    for p,t,h in todo:
        require(p.is_file() and t.suffix.lower()=='.docx' and p.is_relative_to(dest)
                and unlocked(p) and unlocked(t) and digest(p)==h,'候选变化或文档占用 '+t.name)
        require(resume or not t.exists(),'目标已存在 '+t.name)
    guard()
    if resume:require(journal.is_dir(),'没有可恢复的交付事务')
    else:journal.mkdir(mode=0o700,exist_ok=True)
    with mutex(journal):
        plan=ordinary(journal/'prepared.json')
        done=ordinary(journal/'committed.json')
        require(not done.exists(),'交付已经完成，不可重复申请恢复')
        if plan.exists():
            require(resume and load(plan)==payload,'交付未完成，请沿用已审批次和 --resume')
        else:
            require(not resume,'没有已冻结的交付计划')
            atomic_record(plan,payload)
        stages=[]
        for index,(p,t,h) in enumerate(todo):
            stage=ordinary(journal/f'{index}.pending')
            if not stage.exists():
                require(not t.exists(),'发现他人文件，禁止覆盖 '+t.name)
                raw=p.read_bytes()
                require(sha256(raw).hexdigest()==h,'读取候选时发生变化')
                create_candidate(stage,raw)
            require(stage.is_file() and digest(stage)==h,'交付暂存副本发生变化 '+t.name)
            if t.exists():
                require(resume and stage.samefile(t) and digest(t)==h,'已存在文件不属于此交付 '+t.name)
            stages.append((stage,t,h))

        def check(stage,t,h):
            return (ordinary(stage).is_file() and ordinary(t).is_file() and unlocked(t)
                    and stage.samefile(t) and digest(t)==h)

        def recheck():
            guard()
            require(load(ordinary(plan))==payload,'交付计划有变')
            for p,t,h in todo:
                require(unlocked(ordinary(p)) and unlocked(ordinary(t)) and digest(p)==h,'文档占用或候选过期 '+t.name)

        linked=[]
        try:
            for stage,t,h in stages:
                recheck()
                if t.exists():
                    require(resume and check(stage,t,h),'发现其他文件 '+t.name)
                else:
                    require(digest(ordinary(stage))==h,'暂存副本变化')
                    os.link(stage,t)
                    linked.append((stage,t,h))
                require(check(stage,t,h),'交付期间文件被改动或占用 '+t.name)
            recheck()
            require(all(check(*triple) for triple in stages),'成品一致性复核异常')
            created={t.name:h for _,t,h in stages}
            atomic_record(done,dict(created=created,plan_sha256=digest(plan),resumed=resume))
        except Exception:
            # A process crash bypasses this handler. On recovery, only an original
            # hard link to our private stage is considered already installed.
            if not done.exists():
                for stage,t,h in reversed(linked):
                    try:
                        if check(stage,t,h):t.unlink()
                    except (OSError,ValueError):pass
            raise
        # Drop only our private links. Candidates and deposited documents are independent.
        for stage,t,h in stages:
            if check(stage,t,h):stage.unlink()
        return dict(release_allowed=True,created=created,physical_print=False,resumed=resume,
                    transaction=str(done))
