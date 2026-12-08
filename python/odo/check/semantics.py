"""七模型内部语义约束（C 系列）。

`consistency.py` 负责 MU / M5 / 代码之间的引用（E 系列），本模块补模型自身的结构约束：

C1  每个聚合根必须显式声明 tableName
C2  M1 跨聚合关联字段必须是 aggregate_associations，禁止缩写为 associations
C3  triggerType=USER_ACTION 的行为必须被某个 MU actionPoint 引用
C4  M7 behaviorRef ↔ M2 queryReportRef 严格 1:1
C5  M6 的 behaviorRef / ruleRef / nextActivities 引用必须存在，且活动图无环
C6  M2 appliedRules / M3 reusedBy 引用必须存在
C10 COMMAND 行为必须有前置条件与后置条件

由 `odo check` 调用；规则说明见《七模型建模基线模板》§9 与《流水线状态机》。
"""
import io
import os

import yaml

FILE = {
    "m1": "m1-%s-object-model.yaml",
    "m2": "m2-%s-behavior-model.yaml",
    "m3": "m3-%s-rule-model.yaml",
    "m5": "m5-%s-actor-model.yaml",
    "m6": "m6-%s-flow-model.yaml",
    "m7": "m7-%s-report-model.yaml",
    "mu": "mu-%s-ui-model.yaml",
}

ROOT = ""
ONT_DIR = ""
DOMAINS = []


def configure(root=None, ontology_dir=None, domains=None):
    global ROOT, ONT_DIR, DOMAINS
    if root:
        ROOT = os.path.abspath(root)
    if ontology_dir:
        ONT_DIR = ontology_dir
    if domains is not None:
        DOMAINS = list(domains)
    return ROOT, ONT_DIR, DOMAINS


def _load(domain, kind):
    path = os.path.join(ONT_DIR, FILE[kind] % domain)
    if not os.path.exists(path):
        return {}
    with io.open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _action_points(mu):
    refs = set()
    for s in mu.get("screens") or []:
        for ap in s.get("actionPoints") or []:
            if ap.get("behaviorRef"):
                refs.add(ap["behaviorRef"])
    return refs


def _has_cycle(flow):
    adj = {a.get("activityId"): list(a.get("nextActivities") or [])
           for a in flow.get("activities") or []}
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in adj}

    def dfs(n):
        color[n] = GRAY
        for nx in adj.get(n, []):
            if nx not in color:
                continue
            if color[nx] == GRAY:
                return True
            if color[nx] == WHITE and dfs(nx):
                return True
        color[n] = BLACK
        return False

    return any(color[n] == WHITE and dfs(n) for n in adj)


def check(domain):
    """返回 (errors, counts)。"""
    m1 = _load(domain, "m1")
    m2 = _load(domain, "m2")
    m3 = _load(domain, "m3")
    m6 = _load(domain, "m6")
    m7 = _load(domain, "m7")
    mu = _load(domain, "mu")

    errors = []
    errors += _check_c1(m1)
    errors += _check_c2(m1)
    errors += _check_c3(m2, mu)
    errors += _check_c4(m2, m7)
    errors += _check_c5(m2, m3, m6)
    errors += _check_c6(m2, m3)
    errors += _check_c10(m2)
    return errors


def _check_c1(m1):
    missing = [a.get("id") for a in m1.get("aggregates") or [] if not a.get("tableName")]
    return ["C1 聚合根未声明 tableName：%s" % missing] if missing else []


def _check_c2(m1):
    if "associations" in m1 and "aggregate_associations" not in m1:
        return ["C2 M1 使用了 associations，必须改为 aggregate_associations"]
    return []


def _check_c3(m2, mu):
    refs = _action_points(mu)
    bad = [b.get("id") for b in m2.get("behaviors") or []
           if b.get("triggerType") == "USER_ACTION" and b.get("id") not in refs]
    return ["C3 USER_ACTION 行为未被任何 MU actionPoint 引用：%s" % bad] if bad else []


def _check_c4(m2, m7):
    errors = []
    beh = {b.get("id"): b for b in m2.get("behaviors") or []}
    reports = {q.get("id"): q for q in m7.get("query_reports") or []}
    referenced = {}
    for qid, q in reports.items():
        ref = q.get("behaviorRef")
        if not ref:
            errors.append("C4 报表 %s 未声明 behaviorRef" % qid)
            continue
        if ref not in beh:
            errors.append("C4 报表 %s 的 behaviorRef=%s 不存在于 M2" % (qid, ref))
            continue
        referenced.setdefault(ref, []).append(qid)
    for ref, ids in referenced.items():
        if len(ids) > 1:
            errors.append("C4 行为 %s 被多个报表引用（违反 1:1）：%s" % (ref, ids))
    for bid, b in beh.items():
        ref = b.get("queryReportRef")
        if ref:
            if ref not in reports:
                errors.append("C4 行为 %s 的 queryReportRef=%s 不存在于 M7" % (bid, ref))
            elif reports[ref].get("behaviorRef") != bid:
                errors.append("C4 行为 %s 与报表 %s 的 behaviorRef 不成对" % (bid, ref))
    return errors


def _check_c5(m2, m3, m6):
    errors = []
    beh_ids = {b.get("id") for b in m2.get("behaviors") or []}
    rule_ids = {r.get("id") for r in m3.get("rules") or []}
    for flow in m6.get("flows") or []:
        acts = {a.get("activityId") for a in flow.get("activities") or []}
        for a in flow.get("activities") or []:
            aid = a.get("activityId")
            if a.get("behaviorRef") and a["behaviorRef"] not in beh_ids:
                errors.append("C5 活动 %s 的 behaviorRef=%s 不存在" % (aid, a["behaviorRef"]))
            for br in a.get("branches") or []:
                if br.get("ruleRef") and br["ruleRef"] not in rule_ids:
                    errors.append("C5 活动 %s 分支 ruleRef=%s 不存在" % (aid, br["ruleRef"]))
            for nx in a.get("nextActivities") or []:
                if nx not in acts:
                    errors.append("C5 活动 %s 的 nextActivity=%s 不存在" % (aid, nx))
        if _has_cycle(flow):
            errors.append("C5 流程 %s 的活动图存在环" % flow.get("id"))
    return errors


def _check_c6(m2, m3):
    errors = []
    beh_ids = {b.get("id") for b in m2.get("behaviors") or []}
    rule_ids = {r.get("id") for r in m3.get("rules") or []}
    for b in m2.get("behaviors") or []:
        for r in b.get("appliedRules") or []:
            if r not in rule_ids:
                errors.append("C6 行为 %s 的 appliedRule=%s 不存在" % (b.get("id"), r))
    for r in m3.get("rules") or []:
        for b in r.get("reusedBy") or []:
            if b not in beh_ids:
                errors.append("C6 规则 %s 的 reusedBy=%s 不存在" % (r.get("id"), b))
    return errors


def _check_c10(m2):
    errors = []
    for b in m2.get("behaviors") or []:
        if b.get("behaviorType") != "COMMAND":
            continue
        if not b.get("preconditions"):
            errors.append("C10 行为 %s 缺前置条件" % b.get("id"))
        if not b.get("postconditions"):
            errors.append("C10 行为 %s 缺后置条件" % b.get("id"))
    return errors


def main(only=None):
    domains = [only] if only else DOMAINS
    total = 0
    for d in domains:
        errors = check(d)
        total += len(errors)
        if errors:
            print("[%s] 模型语义约束失败（%d）" % (d, len(errors)))
            for e in errors:
                print("  " + e)
        else:
            print("[%s] 模型语义约束通过（C1/C2/C3/C4/C5/C6/C10）" % d)
    return 1 if total else 0
