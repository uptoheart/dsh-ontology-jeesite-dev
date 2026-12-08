"""EARS 需求句式检查（提示级，不阻断门禁）。

依据：Alistair Mavin 的 EARS（Easy Approach to Requirements Syntax），
    将需求分为五类句式：无处不在 / 事件驱动 / 状态驱动 / 异常行为 / 可选特性。

作用：扫描各域 M3 规则描述，按关键词归类，无法归类的列为「待补全」，
    提醒哪些规则还没写清触发条件、生效状态或异常分支。

为什么只做提示级：
    中文规则描述普遍存在简写，关键词归类必然有误判；
    强行阻断会把"写法不同但语义完整"的规则误判为不合格。
    真正起阻断作用的是《需求采集引导》§3⑤ 的出口门禁。
"""
import io
import os

import yaml

PATTERNS = (
    ("异常行为", ("如果", "若", "失败", "异常", "不通过", "不满足", "篡改", "越界")),
    ("事件驱动", ("当", "每当", "收到", "提交时", "保存时", "删除时", "执行时", "新增时")),
    ("状态驱动", ("状态", "期间", "启用中", "停用后")),
    ("可选特性", ("可配置", "开关", "开启时", "启用该特性")),
    ("无处不在", ("必须", "不得", "不可", "最多", "只能", "一律", "始终", "应当")),
)


def classify(text):
    for name, keys in PATTERNS:
        if any(k in text for k in keys):
            return name
    return None


def collect(root):
    ont = os.path.join(root, "docs", "ontology")
    if not os.path.isdir(ont):
        return None
    rows = []
    for f in sorted(os.listdir(ont)):
        if not (f.startswith("m3-") and f.endswith("-rule-model.yaml")):
            continue
        data = yaml.safe_load(io.open(os.path.join(ont, f), encoding="utf-8"))
        for r in (data or {}).get("rules") or []:
            text = "%s %s" % (r.get("name") or "", r.get("description") or "")
            rows.append((f, r.get("id"), classify(text)))
    return rows


def main(root):
    rows = collect(root)
    print("[EARS] M3 规则句式检查（提示级，不影响退出码）")
    if rows is None:
        print("  跳过：未找到 docs/ontology/")
        return 0
    if not rows:
        print("  跳过：未发现 M3 规则")
        return 0
    tally = {}
    unknown = []
    for f, rid, cat in rows:
        if cat:
            tally[cat] = tally.get(cat, 0) + 1
        else:
            unknown.append((f, rid))
    for name, _ in PATTERNS:
        print("  %-6s %d 条" % (name, tally.get(name, 0)))
    if unknown:
        print("  待补全 %d 条（未识别出触发条件/状态/异常分支，建议按 EARS 补写）：" % len(unknown))
        for f, rid in unknown[:10]:
            print("    - %s (%s)" % (rid, f))
        if len(unknown) > 10:
            print("    … 其余 %d 条略" % (len(unknown) - 10))
    else:
        print("  全部规则均可归类到 EARS 句式")
    return 0
