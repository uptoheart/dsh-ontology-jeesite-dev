"""PRD 规范骨架 ↔ PRD 模板 的章节对齐校验。

背景：
    《PRD编写规范》§3 定义了必备章节骨架，《_PRD模板.md》提供可复制的空白骨架。
    两者分属不同目录（规范集中在规范目录，模板随产物目录），变更频率也不同，
    容易出现「规范改了、模板没改」的漂移，且肉眼难以发现。
    本校验把"骨架是否对齐"变成机器可判定的门禁项。

判定规则：
    规范 §3 代码块中列出的每个章节号 + 章节名，必须能在模板中找到同名标题。
    第 0 章「头部」是信息表而非章节标题，不参与比对。
"""
import io
import os
import re

SPEC_CANDIDATES = ("mng/strd/PRD编写规范.md", "docs/方法论/PRD编写规范.md")
TMPL_CANDIDATES = ("docs/prd/_PRD模板.md", "templates/project/docs/prd/_PRD模板.md")


def _find(root, candidates):
    for rel in candidates:
        p = os.path.join(root, rel.replace("/", os.sep))
        if os.path.exists(p):
            return p
    return None


def _spec_items(text):
    """从规范 §3 提取 (章节号, 章节名) 与附录清单。"""
    m = re.search(r"##\s*3\s+必备章节结构(.*?)(?:\n##\s|\Z)", text, re.S)
    if not m:
        return [], []
    block = m.group(1)
    items = re.findall(r"^\s*(\d+)\s+([^\s（(]+)", block, re.M)
    apps = re.findall(r"^\s*(附录\s*[A-Z])\s*([^\s]+)", block, re.M)
    return items, apps


def _tmpl_headings(text):
    heads = re.findall(r"^#{1,3}\s*(\d+(?:\.\d+)?)\s+([^\s（(]+)", text, re.M)
    apps = re.findall(r"^#{1,3}\s*(附录\s*[A-Z])\s*([^\s]+)", text, re.M)
    return heads, apps


def check(root):
    """返回 (问题列表, 规范路径, 模板路径)。任一侧缺失则返回空问题列表。"""
    spec = _find(root, SPEC_CANDIDATES)
    tmpl = _find(root, TMPL_CANDIDATES)
    if not spec or not tmpl:
        return [], spec, tmpl
    items, apps = _spec_items(io.open(spec, encoding="utf-8").read())
    heads, tapps = _tmpl_headings(io.open(tmpl, encoding="utf-8").read())
    headmap = dict(heads)
    tapp_ids = {a for a, _ in tapps}

    issues = []
    for num, title in items:
        if num == "0":
            continue  # 头部为信息表，非章节标题
        got = headmap.get(num)
        if not got:
            issues.append("模板缺少第 %s 章（规范要求：%s）" % (num, title))
        elif got != title:
            issues.append("第 %s 章标题不一致：规范「%s」/ 模板「%s」" % (num, title, got))
    for ap, _title in apps:
        if ap not in tapp_ids:
            issues.append("模板缺少 %s" % ap)
    return issues, spec, tmpl


def main(root):
    issues, spec, tmpl = check(root)
    print("[PRD骨架] 规范 ↔ 模板 章节对齐校验")
    if not spec or not tmpl:
        print("  跳过：未找到规范或模板（规范 %s / 模板 %s）" % (bool(spec), bool(tmpl)))
        return 0
    if issues:
        for i in issues:
            print("  [漂移] " + i)
        print("[FAIL] %d 处骨架不一致" % len(issues))
        return 1
    print("  [OK] 规范 §3 骨架与模板章节一致")
    return 0
