#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PRD → 七模型 正向覆盖检查（漏建 / 臆造）

用途：
    从 PRD 抽取「应有元素」（功能 F0x / 规则 R0x / 角色 ROLE-x），
    与 docs/ontology/prd-map-{domain}.json 的映射做差集，输出两类清单：
      - 漏建：PRD 有、模型无（未映射，或映射指向不存在的模型元素）
      - 臆造：模型有、PRD 无（必须覆盖的模型元素没被任何 PRD 条目引用）

    「必须覆盖」的模型元素类型：M1 聚合根 / M2 USER_ACTION 行为 / M3 规则 / M7 报表 / MU 界面。
    SYSTEM 行为属内部实现，不强制被 PRD 引用。

用法：
    python mng/generator/check_prd_coverage.py            # 检查全部已配置映射的域
    python mng/generator/check_prd_coverage.py ctrl       # 只检查 ctrl

映射文件格式（docs/ontology/prd-map-{domain}.json）：
    {
      "domain": "ctrl",
      "source_prd": "../prd/预算控制-需求规格说明书-V1.md",
      "features": { "F01": {"name": "...", "model": ["M1:AGG-...", "M2:...", "MU:frm..."]} },
      "rules":    { "R01": {"name": "...", "model": ["M3:RULE-..."]} },
      "roles":    { "ROLE-ADMIN": {"name": "...", "model": ["M5:ROLE-ADMIN"]} }
    }

    规范类条目（如拼写约束）允许 "model": [] 并写 "note" 说明豁免原因。
"""
import io
import json
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ONT = os.path.join(ROOT, "docs", "ontology")


def configure(root=None, ontology_dir=None):
    """由 CLI 注入宿主项目路径。"""
    global ROOT, ONT
    if root:
        ROOT = os.path.abspath(root)
    if ontology_dir:
        ONT = ontology_dir
    return ROOT, ONT

MODEL_FILES = {
    "M1": ("m1-%s-object-model.yaml", "aggregates"),
    "M2": ("m2-%s-behavior-model.yaml", "behaviors"),
    "M3": ("m3-%s-rule-model.yaml", "rules"),
    "M5": ("m5-%s-actor-model.yaml", "roles"),
    "M7": ("m7-%s-report-model.yaml", "query_reports"),
}

RE_FEATURE = re.compile(r"^\|\s*(F\d{2})\s*\|\s*([^|]+?)\s*\|")
RE_RULE = re.compile(r"^\|\s*(R\d{2})\s*\|\s*([^|]+?)\s*\|")
RE_ROLE = re.compile(r"^\|\s*(ROLE-[A-Z]+)\s*\|\s*([^|]+?)\s*\|")

errors = []
warnings = []


def err(code, msg):
    errors.append("%s %s" % (code, msg))


def warn(code, msg):
    warnings.append("%s %s" % (code, msg))


def parse_prd(path):
    """抽取 PRD 中的功能 / 规则 / 角色编号与名称"""
    out = {"features": {}, "rules": {}, "roles": {}}
    if not os.path.exists(path):
        err("E0", "PRD 不存在：%s" % path)
        return out
    for line in io.open(path, encoding="utf-8"):
        m = RE_FEATURE.match(line)
        if m:
            out["features"][m.group(1)] = m.group(2)
            continue
        m = RE_RULE.match(line)
        if m:
            out["rules"][m.group(1)] = m.group(2)
            continue
        m = RE_ROLE.match(line)
        if m:
            out["roles"][m.group(1)] = m.group(2)
    return out


def load_model(domain):
    """构建模型元素索引：{'M1': {...}, 'M2': {id: triggerType}, ...}"""
    idx = {"M1": {}, "M2": {}, "M3": {}, "M5": {}, "M7": {}, "MU": {}}
    for kind, (pattern, key) in MODEL_FILES.items():
        path = os.path.join(ONT, pattern % domain)
        if not os.path.exists(path):
            err("E0", "缺少模型文件 %s" % os.path.basename(path))
            continue
        data = yaml.safe_load(io.open(path, encoding="utf-8")) or {}
        for item in data.get(key) or []:
            if not isinstance(item, dict):
                continue
            if kind == "M5":
                idx[kind][item.get("roleId")] = item.get("name")
            elif kind == "M2":
                idx[kind][item.get("id")] = item.get("triggerType")
            else:
                idx[kind][item.get("id")] = item.get("name")

    mu_path = os.path.join(ONT, "mu-%s-ui-model.yaml" % domain)
    if os.path.exists(mu_path):
        mu = yaml.safe_load(io.open(mu_path, encoding="utf-8")) or {}
        for s in mu.get("screens") or []:
            idx["MU"][s.get("screenId")] = s.get("name")
    else:
        err("E0", "缺少模型文件 mu-%s-ui-model.yaml" % domain)
    return idx


def check(domain):
    map_path = os.path.join(ONT, "prd-map-%s.json" % domain)
    if not os.path.exists(map_path):
        warn("W0", "%s 未配置映射文件 %s，跳过" % (domain, os.path.basename(map_path)))
        return
    spec = json.load(io.open(map_path, encoding="utf-8"))
    prd_path = os.path.normpath(os.path.join(ONT, spec.get("source_prd", "")))
    prd = parse_prd(prd_path)
    model = load_model(domain)

    covered = set()   # 被 PRD 引用的模型元素 "KIND:id"
    sections = [("features", "功能"), ("rules", "规则"), ("roles", "角色")]

    for sec, cn in sections:
        prd_items = prd[sec]
        mapped = spec.get(sec) or {}
        for pid, pname in prd_items.items():
            if pid not in mapped:
                err("E1-漏建", "%s %s「%s」未在映射中出现（PRD 有、模型无）" % (cn, pid, pname))
                continue
            entry = mapped[pid] or {}
            refs = entry.get("model") or []
            if not refs and not entry.get("note"):
                err("E1-漏建", "%s %s「%s」映射为空且未说明豁免原因" % (cn, pid, pname))
            for ref in refs:
                if ":" not in ref:
                    err("E2-格式", "%s %s 的映射 %r 缺少 KIND: 前缀" % (cn, pid, ref))
                    continue
                kind, eid = ref.split(":", 1)
                if kind not in model:
                    err("E2-格式", "%s %s 的映射类型未知：%s" % (cn, pid, kind))
                    continue
                if eid not in model[kind]:
                    err("E2-悬空", "%s %s「%s」映射到不存在的模型元素 %s" % (cn, pid, pname, ref))
                else:
                    covered.add(ref)
        for pid in mapped:
            if pid not in prd_items:
                warn("W1-多余", "%s 映射里的 %s 在 PRD 中不存在（PRD 编号已变更？）" % (cn, pid))

    # 臆造：必须覆盖的模型元素未被任何 PRD 条目引用
    required = []
    for aid in model["M1"]:
        required.append(("M1", aid, model["M1"][aid]))
    for bid, trigger in model["M2"].items():
        if trigger == "USER_ACTION":
            required.append(("M2", bid, model["M2"][bid]))
    for rid in model["M3"]:
        required.append(("M3", rid, model["M3"][rid]))
    for rid in model["M7"]:
        required.append(("M7", rid, model["M7"][rid]))
    for sid in model["MU"]:
        required.append(("MU", sid, model["MU"][sid]))

    for kind, eid, name in required:
        if "%s:%s" % (kind, eid) not in covered:
            err("E3-臆造", "%s %s「%s」未被任何 PRD 元素覆盖（模型有、PRD 无）" % (kind, eid, name))

    total_prd = sum(len(prd[s]) for s, _ in sections)
    print("[%s] PRD 元素 %d（功能 %d / 规则 %d / 角色 %d）；模型必须覆盖 %d；已映射 %d"
          % (domain, total_prd, len(prd["features"]), len(prd["rules"]), len(prd["roles"]),
             len(required), len(covered)))


def main(only=None):
    domains = [only] if only else [
        f[len("prd-map-"):-len(".json")]
        for f in sorted(os.listdir(ONT)) if f.startswith("prd-map-") and f.endswith(".json")
    ]
    del errors[:]
    del warnings[:]
    if not domains:
        print("未找到 prd-map-*.json，请先创建映射文件")
        return 0
    for d in domains:
        check(d)

    if errors:
        print("\nERRORS (%d)" % len(errors))
        for e in errors:
            print("  " + e)
    if warnings:
        print("\nWARNINGS (%d)" % len(warnings))
        for w in warnings:
            print("  " + w)
    if not errors and not warnings:
        print("\nOK: PRD / 七模型 双向覆盖一致")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
