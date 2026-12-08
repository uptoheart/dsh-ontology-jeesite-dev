"""能力问题（CQ）执行器 —— 验证「模型够不够用」。

约束层（consistency / semantics）查「结构违规」，CQ 查「语义够用」：每条 CQ 是业务方
必须能从模型中回答的问题，答不出即模型缺元素。方法见《模型验证方法.md》。

CQ 定义放在宿主项目 `docs/test/cq-{domain}.yaml`（test_dir 可配置）：

    domain: ctrl
    questions:
      - id: CQ-01
        question: 一个控制对象可以关联多少个控制对象模型？
        assert:
          model: m1
          source: aggregate_associations
          where: {sourceAggregate: AGG-CONTROL-OBJECT-001}
          field: cardinality
          op: in
          value: ["0..N", "1..N"]

支持 op：exists / count_le / count_ge / count_eq / equals / in / contains / regex
退出码：0=全部可回答（或无 CQ 文件）；1=存在答不出的 CQ。
"""
import io
import os
import re

import yaml

DEFAULT_SOURCE = {
    "m1": "aggregates",
    "m2": "behaviors",
    "m3": "rules",
    "m5": "roles",
    "m6": "flows",
    "m7": "query_reports",
    "mu": "screens",
}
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
TEST_DIR = ""
DOMAINS = []


def configure(root=None, ontology_dir=None, test_dir=None, domains=None):
    global ROOT, ONT_DIR, TEST_DIR, DOMAINS
    if root:
        ROOT = os.path.abspath(root)
    if ontology_dir:
        ONT_DIR = ontology_dir
    if test_dir:
        TEST_DIR = test_dir
    if domains is not None:
        DOMAINS = list(domains)
    return ROOT, ONT_DIR, TEST_DIR, DOMAINS


def _get(obj, path):
    """按点号路径取值；任一层缺失返回 None。"""
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _matches(item, where):
    for key, expected in (where or {}).items():
        actual = _get(item, key)
        if isinstance(expected, list):
            if actual not in expected:
                return False
        elif actual != expected:
            return False
    return True


def _load_model(domain, kind):
    path = os.path.join(ONT_DIR, FILE[kind] % domain)
    if not os.path.exists(path):
        return None
    with io.open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _evaluate(spec):
    """执行单条断言，返回 (ok, expected_desc, actual_desc)。"""
    kind = spec.get("model")
    if kind not in FILE:
        return False, "model ∈ %s" % "/".join(FILE), "model=%s" % kind
    data = _load_model(spec.get("_domain"), kind)
    if data is None:
        return False, "模型文件存在", "缺少 %s" % (FILE[kind] % spec.get("_domain"))

    items = data.get(spec.get("source") or DEFAULT_SOURCE[kind]) or []
    if not isinstance(items, list):
        return False, "列表型 source", "source=%s 不是列表" % spec.get("source")
    items = [it for it in items if isinstance(it, dict) and _matches(it, spec.get("where"))]

    op = spec.get("op")
    field = spec.get("field")
    value = spec.get("value")

    if op == "exists":
        if field:
            ok = any(_get(it, field) not in (None, "", [], {}) for it in items)
        else:
            ok = bool(items)
        actual = "%d 项匹配%s" % (len(items), "，字段非空" if field and ok else "")
        return ok, "存在匹配项%s" % ("且 %s 非空" % field if field else ""), actual

    if op in ("count_le", "count_ge", "count_eq"):
        n = len(items)
        cmp = {"count_le": n <= value, "count_ge": n >= value, "count_eq": n == value}
        return bool(cmp[op]), "%s %s" % (op, value), "实际 %d" % n

    if not field or op not in ("equals", "in", "contains", "regex"):
        return False, "op ∈ exists/count_*/equals/in/contains/regex", "op=%s, field=%s" % (op, field)

    values = [_get(it, field) for it in items]
    present = [v for v in values if v is not None]
    if op == "equals":
        ok = bool(values) and all(v == value for v in values)
    elif op == "in":
        ok = any(v in (value or []) for v in present)
    elif op == "contains":
        ok = any(str(value) in str(v) for v in present)
    else:  # regex
        ok = any(re.search(str(value), str(v)) for v in present)
    return bool(ok), "%s %s=%s" % (op, field, value), "%s=%s" % (field, values)


def run(domain):
    path = os.path.join(TEST_DIR, "cq-%s.yaml" % domain)
    if not os.path.exists(path):
        return None
    with io.open(path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    questions = doc.get("questions") or []
    results = []
    for q in questions:
        cid = q.get("id") or "?"
        question = q.get("question") or ""
        spec = dict(q.get("assert") or {})
        if not spec:
            results.append((cid, question, False, "存在 assert 断言", "缺少 assert"))
            continue
        spec["_domain"] = domain
        ok, expected, actual = _evaluate(spec)
        results.append((cid, question, ok, expected, actual))
    return results


def main(only=None, quiet=False):
    domains = [only] if only else (DOMAINS or sorted(_discover()))
    found = 0
    failed = 0
    for d in domains:
        results = run(d)
        if results is None:
            continue
        found += 1
        passed = sum(1 for r in results if r[2])
        print("==== CQ 语义验证（%s） ====" % d)
        for cid, question, ok, expected, actual in results:
            print("  [%s] %s: %s" % ("PASS" if ok else "FAIL", cid, question))
            if not ok:
                print("         期望: %s\n         实际: %s" % (expected, actual))
        print("  通过 %d / %d" % (passed, len(results)))
        failed += len(results) - passed
        if not quiet:
            print("")
    if not found:
        print("[CQ] 未发现 docs/test/cq-{域}.yaml，跳过（CQ 为可选层）")
        return 0
    return 1 if failed else 0


def _discover():
    if not os.path.isdir(ONT_DIR):
        return []
    return [n[len("m1-"):-len("-object-model.yaml")]
            for n in os.listdir(ONT_DIR)
            if n.startswith("m1-") and n.endswith("-object-model.yaml")]
