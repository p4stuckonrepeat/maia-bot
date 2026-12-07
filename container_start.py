"""Initialize the mounted volume and drop privileges before running the server."""
import os
from pathlib import Path
import sys
if os.geteuid()==0:
    data=Path('/data')
    if not data.is_dir() or data.is_symlink(): raise SystemExit('invalid data volume')
    os.chown(data,10001,10001)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
os.umask(0o077)
os.execv(sys.executable,[sys.executable,'server.py',*sys.argv[1:]])
