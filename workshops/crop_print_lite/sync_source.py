"""Compare upstream Crop Print with the pinned snapshot. Write only with --apply."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source"
LOCK = HERE / "source-lock.json"
ABOUT = HERE / "ABOUT.md"
REMOTE = "https://github.com/HxTruongVn/nghiencuu.git"
FILES = ("requirements.txt", "requirements-ai.txt", "requirements-windows.txt",
         "weights/IMG-LY-LICENSE.md", "weights/IMG-LY-ThirdPartyLicenses.json",
         "weights/U-2-Net-LICENSE.txt")


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def sync(repo, apply=False):
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    old = lock["git_blobs"]
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    tree = git(repo, "ls-tree", "-rz", commit + ":apps/crop-print", "--", "studio", *FILES)
    new = {}
    for row in tree.decode().split("\0"):
        if not row:
            continue
        meta, name = row.split("\t", 1)
        mode, kind, sha = meta.split()
        path = SOURCE / name
        if (mode != "100644" or kind != "blob" or not path.resolve().is_relative_to(SOURCE.resolve())
                or "\\" in name or ":" in name or path.is_symlink()):
            raise SystemExit(f"Unsupported source entry: {name}")
        new[name] = sha
    if not set((*FILES, "studio/app.py", "studio/ui/main_window.py")) <= new.keys():
        raise SystemExit("Incomplete Crop Print source")
    changed = sorted(name for name in new.keys() | old.keys() if new.get(name) != old.get(name))
    print(commit, len(changed), "changes", *changed, sep="\n")
    if not changed or not apply:
        return
    if old.keys() - new.keys():
        raise SystemExit("Source files removed upstream. Review the migration manually.")
    if git(HERE, "status", "--porcelain", "--", "source", LOCK.name, ABOUT.name):
        raise SystemExit("Commit or stash local changes first.")
    actual = {row.split("\t", 1)[1][7:]: row.split()[2] for row in
              git(HERE, "ls-tree", "-r", "HEAD", "--", "source").decode().splitlines()}
    if actual != old or any((SOURCE / x).exists() for x in new.keys() - old.keys()):
        raise SystemExit("Local source differs from the lock or a new path already exists.")
    data = {name: git(repo, "cat-file", "blob", new[name]) for name in changed}
    about = ABOUT.read_text(encoding="utf-8").replace(lock["commit"], commit)
    for name, content in data.items():
        dest = SOURCE / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    lock.update(commit=commit, git_blobs=new)
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    ABOUT.write_text(about, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Update working files without committing")
    parser.add_argument("--checkout", type=Path, help="Use HEAD of a local nghiencuu checkout")
    args = parser.parse_args()
    if args.checkout:
        sync(args.checkout, args.apply)
    else:
        with TemporaryDirectory() as tmp:
            git(tmp, "clone", "--depth=1", "--no-checkout", "--filter=blob:none",
                "--branch=main", REMOTE, ".")
            sync(tmp, args.apply)
