"""建模基线门禁：有 M1 就必须有对应的建模基线文档。

规则：
    docs/ontology/m1-{domain}-object-model.yaml 存在
        → docs/ontology/七模型建模基线-{domain}.md 必须存在
    例外：无——所有域统一使用 docs/ontology/七模型建模基线-{domain}.md

为什么需要这道门禁：
    基线的职责是记录「为什么这样建模」（对象分类、生命周期、联动矩阵）。
    它不在任何生成器的输入链路里，因此缺失时 validate / check / gen 都不会报错——
    2026-11 曾出现 6 个域里只有 ctrl 有基线、其余 5 域整体跳过而无人发现。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ONT = os.path.join(ROOT, "docs", "ontology")


def configure(root=None, ontology_dir=None):
    global ROOT, ONT
    if root:
        ROOT = os.path.abspath(root)
    if ontology_dir:
        ONT = ontology_dir
    return ROOT, ONT


def baseline_path(domain):
    name = "七模型建模基线-%s.md" % domain
    return name if os.path.exists(os.path.join(ONT, name)) else None


def discover():
    if not os.path.isdir(ONT):
        return []
    out = []
    for f in sorted(os.listdir(ONT)):
        if f.startswith("m1-") and f.endswith("-object-model.yaml"):
            out.append(f[len("m1-"):-len("-object-model.yaml")])
    return out


def main(only=None):
    domains = [only] if only else discover()
    if not domains:
        print("未发现任何域（docs/ontology/m1-*-object-model.yaml）")
        return 0
    missing = [d for d in domains if not baseline_path(d)]
    for d in domains:
        got = baseline_path(d)
        if got:
            print("[%s] 基线：%s" % (d, got))
    if missing:
        print("\n[FAIL] %d 个域缺少建模基线：%s" % (len(missing), ", ".join(missing)))
        print("       从 docs/ontology/_建模基线模板.md 复制为 "
              "七模型建模基线-{域}.md 后重新执行")
        return 1
    print("OK: %d 个域均有建模基线" % len(domains))
    return 0
