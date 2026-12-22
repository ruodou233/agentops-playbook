#!/usr/bin/env python3
"""单向安装固定版本的 Playbook。默认仅核对，不提交、不推送、不向公开库写入。"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = Path(os.getenv("AGENTOPS_PLAYBOOK", Path.home() / "Documents/agentops-playbook"))
LOCK = ROOT / "playbook.lock.json"


def git(*args, cwd=None):
    return subprocess.check_output(["git", "-C", str(cwd or PUBLIC), *args])


def tree(rev):
    if not re.fullmatch("[a-f0-9]{40}", rev):
        raise SystemExit("请指定完整的已验证提交号")
    result = {}
    for row in git("ls-tree", "-rz", rev).split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            mode, _, oid = meta.decode().split()
            result[name.decode()] = (mode, oid)
    return result


def render(dest, data, alias=False):
    if dest.startswith("tools/tests/test_review_") and alias:
        return data.replace(b'review_runtime.py', b'review.py')
    return data


def merge(old, current, new, name):
    if current == old or current == new:
        return new
    if old == new:
        return current
    with tempfile.TemporaryDirectory() as td:
        files = [Path(td) / n for n in ("local", "base", "next")]
        for path, value in zip(files, (current, old, new)):
            path.write_bytes(value)
        run = subprocess.run(["git", "merge-file", "-p", *files], capture_output=True)
        if run.returncode:
            raise SystemExit("本机差异与公开更新冲突，未安装：" + name)
        return run.stdout


def replace(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.chmod(tmp.name, mode)
    os.replace(tmp.name, path)


def module_error(path, expected):
    if not (path / ".git").exists() or git("rev-parse", "HEAD", cwd=path).decode().strip() != expected:
        return "子模块版本不符"
    if git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none", cwd=path):
        return "子模块有未提交或未跟踪的改动，保留现场"
    return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="待安装的公开提交，默认检查锁定版本")
    parser.add_argument("--write", action="store_true", help="确认后安装，覆盖前核对全部路径")
    args = parser.parse_args()
    if not LOCK.is_file():
        raise SystemExit("此命令只用于带 playbook.lock.json 的独立部署。直接使用公开仓时请用 Git 更新。")
    original = LOCK.read_bytes()
    lock = json.loads(original)
    before = tree(lock["revision"])
    rev = args.revision or lock["revision"]
    after = tree(rev)
    allowed = set(lock["files"]) | set(lock["private_overlays"]) | set(lock["standalone"]) | set(lock["modules"])
    if set(after) != allowed or set(before) != allowed:
        raise SystemExit("新增或缺失的公开文件需分类：" + str(sorted((set(after)^allowed)|(set(before)^allowed))))
    changes = {}
    errors = []
    for name in lock["modules"]:
        problem = module_error(ROOT / name, after[name][1]) if after[name][0] == "160000" else "类型异常"
        if problem:
            errors.append(name + " " + problem)
    for name in lock["files"] + lock["private_overlays"]:
        dest = lock["rename"].get(name, name)
        path = ROOT / dest
        if not path.is_file() or path.is_symlink() or ROOT not in path.resolve().parents:
            errors.append(dest + " 路径异常")
            continue
        mode, oid = after[name]
        if mode not in ("100644", "100755"):
            errors.append(name + " 类型异常")
            continue
        old, new = [render(dest, git("cat-file", "blob", item), lock["rename"].get("tools/review_runtime.py") == "tools/review.py") for item in (before[name][1], oid)]
        current = path.read_bytes()
        if name in lock["private_overlays"]:
            new = merge(old, current, new, dest)
        elif current not in (old, new):
            errors.append(dest + " 本机副本有独立修改，请先在公开来源合并")
            continue
        perm = (path.stat().st_mode & 0o666) | (int(mode[-3:], 8) & 0o111)
        if current != new or (path.stat().st_mode & 0o777) != perm:
            changes[path] = current, new, perm
    if errors:
        raise SystemExit("\n".join(errors))
    for path in changes:
        print("待安装", path.relative_to(ROOT))
    if args.write and rev != lock["revision"]:
        lock["revision"] = rev
        changes[LOCK] = original, (json.dumps(lock, indent=2, ensure_ascii=False)+"\n").encode(), 0o644
    if args.write:
        written = []
        try:
            for path, (old, data, mode) in changes.items():
                if path.read_bytes() != old:
                    raise SystemExit("文件正被修改，停止：" + str(path))
                prior_mode = path.stat().st_mode & 0o777
                replace(path, data, mode)
                written.append((path, old, data, prior_mode))
        except BaseException:
            for path, old, data, prior_mode in reversed(written):
                if path.read_bytes() == data:
                    replace(path, old, prior_mode)
            raise
    print(f"{rev[:10]} · {len(lock['files'])} 个通用文件，{len(lock['private_overlays'])} 个本机定制，{len(lock['modules'])} 个独立技能")
    return int(not args.write and (bool(changes) or rev != lock["revision"]))


if __name__ == "__main__":
    raise SystemExit(main())
