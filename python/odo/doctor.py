"""文档引用体检（odo doctor）。

解决两类问题：
1. 文档漂移：Markdown 里声明的文件在磁盘上不存在（如"依据：xx规范.md"指向一个没写的文件）
2. 跨仓死链：示例工程引用了工具工程的路径（mng/strd/...），该路径在本仓库不存在

同时检查当前 git 分支是否符合约定（默认 main），避免提交落到错误分支。

豁免规则写在 `docs/_跨仓引用白名单.md`，每行一条，支持 glob：
    - `mng/strd/领域术语规范.md`
    - `docs/design/*`
"""
from __future__ import annotations

import fnmatch
import io
import os
import posixpath
import re
import subprocess

SKIP_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".tox", "node_modules", "target", "dist", "build", ".idea", ".vscode", ".ontology",
}

# 只认"带已知扩展名"的 token，避免把普通英文单词当路径
EXTS = r"(?:md|markdown|yaml|yml|json|sql|py|java|xml|vue|ts|tsx|toml)"
TOKEN_RE = re.compile(
    r"[A-Za-z0-9_.\u4e00-\u9fa5][A-Za-z0-9_\-./\\\u4e00-\u9fa5]*\.%s" % EXTS)

# 运行时产物目录，不是文档引用
RUNTIME_PREFIXES = (".ontology/", ".venv/", "node_modules/", "target/", "dist/")

WHITELIST_REL = os.path.join("docs", "_跨仓引用白名单.md")


def _norm(p):
    return p.replace("\\", "/").strip()


def _strip(t):
    t = _norm(t).split("#", 1)[0]
    t = t.strip("`'\"()[]<>,;:|：，。、；）（【】 ")
    return t.rstrip(".")  # 只去尾部句点，保留 .ontology 这类前导点


def _is_external(t):
    """绝对路径、URL、占位符、通配一律不校验（属于历史路径或模板）。"""
    if not t or "://" in t or t.startswith(("#", "mailto:", "~")):
        return True
    if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith(("/", "\\\\")):
        return True
    if re.search(r"[{}<>$%*]", t):
        return True
    return False


def _is_fragment(line, start):
    """判断 token 是否是占位符/通配的碎片（如 `{域}-需求规格说明书-V1.md` 的尾部），
    或只是 URL 去掉协议头后的残片（`https://github.com/...`）。"""
    head = line[max(0, start - 2):start]
    if any(ch in head for ch in "-{}*$<>%"):
        return True
    return line[max(0, start - 3):start] == "://"


def _walk(root):
    """返回 (全部文件的规范化相对路径列表, 文件名集合)。"""
    files, names = [], set()
    for cur, dirs, names_ in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names_:
            rel = _norm(os.path.relpath(os.path.join(cur, n), root))
            files.append(rel)
            names.add(n)
    return files, names


def _load_whitelist(root):
    path = os.path.join(root, WHITELIST_REL)
    if not os.path.exists(path):
        return []
    patterns = []
    with io.open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith(">"):
                continue
            if set(line) <= set("-| "):
                continue
            line = re.sub(r"^[-*]\s+", "", line).strip()
            if line.startswith("|"):
                line = line.strip("|").split("|")[0].strip()
            tok = _strip(line.split("  ")[0])
            if tok and not tok.startswith("<!--"):
                patterns.append(tok)
    return patterns


def _exempt(token, patterns):
    for p in patterns:
        if token == p or fnmatch.fnmatch(token, p):
            return True
    return False


def _resolve(token, md_rel_dir, file_set, names, all_files):
    candidates = []
    if md_rel_dir:
        candidates.append(posixpath.normpath(posixpath.join(md_rel_dir, token)))
    candidates.append(posixpath.normpath(token))
    for c in candidates:
        if c in file_set:
            return True
    if "/" not in token and token in names:
        return True
    for f in all_files:
        if f.endswith("/" + token):
            return True
    return False


def _current_branch(root):
    if not os.path.isdir(os.path.join(root, ".git")):
        return None
    try:
        r = subprocess.run(
            ["git", "-C", root, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True)
    except (OSError, FileNotFoundError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def run(root, expected_branch="main", strict=False, quiet=False):
    root = os.path.abspath(root)
    all_files, names = _walk(root)
    file_set = set(all_files)
    patterns = _load_whitelist(root)
    whitelist_abs = _norm(os.path.join(root, WHITELIST_REL))

    missing = []
    scanned = refs = 0
    for rel in sorted(all_files):
        if not rel.lower().endswith((".md", ".markdown")):
            continue
        if _norm(os.path.join(root, rel)) == whitelist_abs:
            continue
        scanned += 1
        md_rel_dir = posixpath.dirname(rel)
        with io.open(os.path.join(root, rel), "r", encoding="utf-8", errors="ignore") as f:
            for lineno, line in enumerate(f, 1):
                for m in TOKEN_RE.finditer(line):
                    if _is_fragment(line, m.start()):
                        continue
                    token = _strip(m.group(0))
                    if not token or _is_external(token):
                        continue
                    if token.startswith(RUNTIME_PREFIXES) or ("/" + RUNTIME_PREFIXES[0]) in token:
                        continue
                    refs += 1
                    if _exempt(token, patterns):
                        continue
                    if not _resolve(token, md_rel_dir, file_set, names, all_files):
                        missing.append((rel, lineno, token))

    print("==== odo doctor ====")
    print("[文档引用] 扫描 %d 个 Markdown，检查 %d 条路径引用" % (scanned, refs))
    for rel, lineno, token in missing:
        print("  [缺失] %s:%d → %s" % (rel, lineno, token))
    if not missing and not quiet:
        print("  [OK] 全部引用可解析")

    branch = _current_branch(root)
    if branch is not None:
        if branch != expected_branch:
            print("[分支] 当前 %s，约定 %s（如需在分支上开发可忽略）" % (branch, expected_branch))
        else:
            print("[分支] %s ✓" % branch)

    failed = bool(missing) or (strict and branch is not None and branch != expected_branch)
    if missing:
        print("[FAIL] %d 处引用缺失；如需豁免请写入 %s"
              % (len(missing), _norm(WHITELIST_REL)))
    elif strict and branch is not None and branch != expected_branch:
        print("[FAIL] 分支不符合约定（--strict）")
    else:
        print("[PASS] doctor 体检通过")
    return 1 if failed else 0


def main(root=None, expected_branch="main", strict=False, quiet=False):
    return run(root or os.getcwd(), expected_branch, strict, quiet)
