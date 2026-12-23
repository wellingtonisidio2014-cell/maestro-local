import os, fcntl, stat, functools
from pathlib import Path
from contextlib import contextmanager
@contextmanager
def exclusao(root):
    p=Path(root)/'.maestro_46e.lock'
    fd=os.open(p,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_nlink!=1 or s.st_mode & 0o077: raise RuntimeError('Lock inseguro')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally: os.close(fd)
def proteger(fn):
    @functools.wraps(fn)
    def wrapper(*a,**kw):
        if os.environ.get('MAESTRO_LINUX_46E_ATIVO')!='1': return fn(*a,**kw)
        with exclusao(Path(__file__).resolve().parent):
            return fn(*a,**kw)
    return wrapper
