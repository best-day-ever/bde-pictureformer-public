"""Optional seekable, read-only transport via an existing SSH host alias."""

import io
import json
import re
import shlex
import subprocess
from contextlib import contextmanager

# The path travels on stdin. The remote shell receives only this constant program.
READER = """
import json, os, sys, stat
inp, out = sys.stdin.buffer, sys.stdout.buffer
path = json.loads(inp.readline())
if not stat.S_ISREG(os.stat(path).st_mode):
    raise ValueError('Expected a regular file')
with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 'rb') as f:
    s = os.fstat(f.fileno())
    if not stat.S_ISREG(s.st_mode):
        raise ValueError('Expected a regular file')
    print(s.st_size, flush=True)
    for line in inp:
        start, n = map(int, line.split())
        if start < 0 or n < 0 or n > 96 * 1024**2 or start+n > s.st_size:
            raise ValueError('Invalid read range')
        f.seek(start)
        b = f.read(n)
        if len(b) != n:
            raise ValueError('Short remote read')
        out.write(b)
        out.flush()
"""


class _Remote(io.RawIOBase):
    def __init__(self, process, path):
        self.p = process
        self.p.stdin.write(json.dumps(path).encode("ascii") + b"\n")
        self.p.stdin.flush()
        reply = self.p.stdout.readline(32).strip()
        if not reply.isdigit():
            raise OSError("SSH reader could not open the file")
        self.size = int(reply)
        self.position = 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        pos = (0, self.position, self.size)[whence] + offset
        if not 0 <= pos <= self.size:
            raise OSError("Invalid seek")
        self.position = pos
        return pos

    def readinto(self, target):
        n = min(len(target), self.size - self.position, 96 * 1024**2)
        if not n:
            return 0
        self.p.stdin.write(f"{self.position} {n}\n".encode())
        self.p.stdin.flush()
        b = self.p.stdout.read(n)
        if len(b) != n:
            raise OSError("Short SSH response")
        target[:n] = b
        self.position += n
        return n


@contextmanager
def read_only(host, path):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", host) or not path.startswith(
        "/"
    ):
        raise ValueError("Provide a configured host alias and absolute path")
    args = [
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oConnectTimeout=8",
        "-oClearAllForwardings=yes",
        "-oForwardAgent=no",
        host,
        "python3 -B -c " + shlex.quote(READER),
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        try:
            with io.BufferedReader(_Remote(p, path), buffer_size=65536) as f:
                yield f
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if p.returncode:
            raise OSError("SSH reader failed")
