"""Bounded cross-process appends; never rotate unrelated historical evidence."""
from pathlib import Path
import os,fcntl

def managed(path):
    root=os.getenv('LUCKY_PROTECTED_ROOT')
    if not root:return False
    root=Path(root).resolve();path=Path(path).resolve()
    return (root/'instance.json').is_file() and any(path.is_relative_to(root/sub) for sub in ('logs','data'))

def append(path,payload,max_bytes=5*1024*1024,backups=3):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=os.open(str(path)+'.lock',os.O_CREAT|os.O_RDWR,0o600)
    try:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if path.exists() and path.stat().st_size+len(payload)>max_bytes:
            for i in range(backups,0,-1):
                src=path if i==1 else Path(str(path)+'.'+str(i-1));dest=Path(str(path)+'.'+str(i))
                if src.exists():os.replace(src,dest)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        try:
            if os.write(fd,payload)!=len(payload):raise OSError('Short private log append')
        finally:os.close(fd)
    finally:os.close(lock)
