"""One homepage release via cPanel Deploy HEAD Commit, after owner clearance.

Use a pull checkout only. Never push directly to cPanel. The hosting owner
must create ~/.homepage-pr5 (0700) outside the checkout and document root.
Only after separate approval, create its regular file approval (0600) with
one line "deploy <reviewed-main-HEAD>" and a final LF. Use the full 40 hex
digits of the accepted configuration merge. Run within ten minutes.
For separately approved rollback use "rollback <same-HEAD>" instead.
Each attempt consumes the gate. Retain the private original for recovery.
"""
import fcntl
import hashlib
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile
import time


HOME_HASH = "36a84ff4831bf0ae387e850eb25f4cd6625249820b590d43dc2d868085bbf623"
SOURCE = "4ee05bca24a3a32c01a464364fac4ba9b52477b4"
BEFORE = "9a78fa9f3d1b3673f79df3cc78677cc33ac4a588b6511da76af9671072cd59db"
AFTER = "acb19f0b809639d402a19c90a4a774c204704ec3727e77f17f3bdd952f47b166"


def require(ok):
    if not ok:
        raise ValueError("release precondition failed")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   env={"PATH": os.environ["PATH"], "LC_ALL": "C"})


def checked(path, mode, expected=None):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == mode)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())))
        data = stream.read()
    require(expected is None or digest(data) == expected)
    return data


def release():
    os.umask(0o077)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    require(os.getuid() != 0 and digest(bytes(home)) == HOME_HASH)
    repo = home / "repositories/asimcpa-website"
    root = home / "public_html"
    private = home / ".homepage-pr5"
    for folder in (home, repo, root, private):
        info = folder.stat()
        require(folder.resolve(strict=True) == folder and stat.S_ISDIR(info.st_mode)
                and info.st_uid == os.getuid() and not info.st_mode & 0o022)
    require(Path.cwd() == repo and stat.S_IMODE(private.stat().st_mode) == 0o700)
    require(private.stat().st_dev == root.stat().st_dev)
    lock = os.open(private, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    gate = private / "approval"
    token = checked(gate, 0o600)
    age = time.time() - gate.stat().st_mtime
    gate.unlink()
    os.fsync(lock)
    require(0 <= age <= 600)
    head = git("rev-parse", "HEAD")
    require(git("symbolic-ref", "HEAD") == b"refs/heads/main\n")
    require(git("rev-parse", "origin/main") == head)
    require(not git("status", "--porcelain"))
    git("merge-base", "--is-ancestor", SOURCE, "HEAD")
    require(token in (b"deploy " + head, b"rollback " + head))
    live = root / "index.html"
    backup = private / "original.html"
    if token.startswith(b"deploy "):
        old, new = BEFORE, AFTER
        payload = git("show", SOURCE + ":index.html")
        require(digest(payload) == new and git("show", "HEAD:index.html") == payload)
        original = checked(live, 0o644, old)
        with backup.open("xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(lock)
        checked(backup, 0o600, old)
    else:
        old, new = AFTER, BEFORE
        payload = checked(backup, 0o600, new)
    with tempfile.NamedTemporaryFile(dir=private, delete=False) as stream:
        staged = Path(stream.name)
        stream.write(payload)
        stream.flush()
        os.fchmod(stream.fileno(), 0o644)
        os.fsync(stream.fileno())
    checked(staged, 0o644, new)
    require(git("rev-parse", "HEAD") == head)
    checked(live, 0o644, old)
    os.replace(staged, live)
    os.fsync(os.open(root, os.O_RDONLY | os.O_DIRECTORY))
    checked(live, 0o644, new)
    print("Verified index.html SHA-256", new)


if __name__ == "__main__":
    try:
        release()
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise SystemExit("Release stopped. Verify live hash and private original before retrying.")
