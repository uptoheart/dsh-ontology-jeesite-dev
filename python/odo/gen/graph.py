"""七模型 YAML → SVG 关系图（自包含，不依赖 Graphviz）。

读取某 L3 域的 m1~mu 七模型 YAML，抽取出对象/行为/规则/流程之间的引用关系，
做简单分层布局，直接输出 SVG 图片，解决「本体建出来了、却看不出关系」的问题。

输出（按图层，落在 {ontology_dir}/graph/）：
  {域}-L1-object.svg              # 对象关系（聚合根 + 子实体 + 关联）
  {域}-L2-object-behavior.svg     # 对象 + 行为（属主 + 联动）
  {域}-L3-flow.svg                # 流程编排（活动链 + 行为调用 + 分支规则）

由 CLI 调用：`odo gen graph [--domain X]`；方法说明见《七模型可视化方法.md》。
"""
import os
from collections import defaultdict, deque

import yaml

ONT_DIR = ""
OUT_DIR = ""

# ──────────────────────────────────────────────────────────────────────────
# 样式常量
# ──────────────────────────────────────────────────────────────────────────
NODE_STYLE = {
    "agg":      ("#DBEAFE", "#2563EB", "#1E3A8A"),  # M1 聚合根
    "ent":      ("#EFF6FF", "#60A5FA", "#1E40AF"),  # M1 子实体
    "beh":      ("#DCFCE7", "#16A34A", "#14532D"),  # M2 行为
    "rule":     ("#FEF3C7", "#D97706", "#78350F"),  # M3 规则
    "role":     ("#F3E8FF", "#9333EA", "#4C1D95"),  # M5 角色
    "act":      ("#CCFBF1", "#0D9488", "#134E4A"),  # M6 活动
    "gateway":  ("#FFEDD5", "#EA580C", "#7C2D12"),  # M6 网关
    "term":     ("#F1F5F9", "#64748B", "#1E293B"),  # M6 起止
    "report":   ("#FCE7F3", "#DB2777", "#831843"),  # M7 报表
    "screen":   ("#F5F5F4", "#78716C", "#292524"),  # MU 界面
}

EDGE_STYLE = {
    "composition": ("#334155", False, "#334155"),   # 聚合含子实体（实线）
    "reference":   ("#2563EB", True,  "#2563EB"),   # 跨聚合引用（虚线）
    "owner":       ("#16A34A", False, "#16A34A"),   # 行为属主
    "sync":        ("#EA580C", False, "#EA580C"),   # 行为联动
    "chain":       ("#0D9488", False, "#0D9488"),   # 流程顺序
    "call":        ("#7C3AED", True,  "#7C3AED"),   # 活动调用行为
    "ruleedge":    ("#D97706", True,  "#D97706"),   # 引用规则
}

NODE_H = 48
V_GAP = 34
H_GAP = 64
MARGIN = 60
TOP = 90  # 标题 + 图例占用的顶部留白


def text_width(s, size):
    w = 0.0
    for ch in s:
        w += size if ord(ch) > 127 else size * 0.56
    return w


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


class Node:
    __slots__ = ("id", "label", "sub", "kind", "rank", "order", "x", "y", "w", "h")

    def __init__(self, nid, label, sub, kind):
        self.id = nid
        self.label = label
        self.sub = sub
        self.kind = kind
        self.rank = 0
        self.order = 0
        self.x = 0
        self.y = 0
        self.w = max(text_width(label, 13), text_width(sub, 9)) + 20
        self.w = max(self.w, 96)
        self.h = NODE_H


class Edge:
    __slots__ = ("src", "dst", "label", "kind")

    def __init__(self, src, dst, label, kind):
        self.src = src
        self.dst = dst
        self.label = label
        self.kind = kind


class Graph:
    def __init__(self, title):
        self.title = title
        self.nodes = {}      # id -> Node
        self.edges = []      # list[Edge]
        self._edge_keys = set()

    def node(self, nid, label, sub, kind):
        if nid not in self.nodes:
            self.nodes[nid] = Node(nid, label, sub, kind)
        return self.nodes[nid]

    def edge(self, src, dst, label, kind):
        if src not in self.nodes or dst not in self.nodes:
            return
        key = (src, dst, label or "", kind)
        if key in self._edge_keys:
            return
        self._edge_keys.add(key)
        self.edges.append(Edge(src, dst, label, kind))

    # ── 布局 ─────────────────────────────────────────────────────────────
    def layout(self):
        nodes = list(self.nodes.values())
        adj = defaultdict(list)
        indeg = {n.id: 0 for n in nodes}
        for e in self.edges:
            if e.src == e.dst:
                continue
            adj[e.src].append(e.dst)
            indeg[e.dst] += 1

        # rank = 距源的层数（BFS/Kahn 最长路径）
        rank = {}
        q = deque(n.id for n in nodes if indeg[n.id] == 0)
        for nid in q:
            rank[nid] = 0
        while q:
            nid = q.popleft()
            for m in adj[nid]:
                rank[m] = max(rank.get(m, 0), rank.get(nid, 0) + 1)
                indeg[m] -= 1
                if indeg[m] == 0:
                    q.append(m)
        for n in nodes:
            if n.id not in rank:
                rank[n.id] = 0
        for n in nodes:
            n.rank = rank[n.id]

        by_rank = defaultdict(list)
        for n in nodes:
            by_rank[n.rank].append(n)
        max_rank = max(by_rank)

        # 同层内排序（barycenter 减少交叉）
        order = {n.id: i for i, n in enumerate(nodes)}
        pred = defaultdict(list)
        succ = defaultdict(list)
        for e in self.edges:
            if e.src != e.dst:
                succ[e.src].append(e.dst)
                pred[e.dst].append(e.src)
        for _ in range(4):
            for r in range(1, max_rank + 1):
                ns = by_rank[r]
                def bary_f(n):
                    ps = pred[n.id]
                    if not ps:
                        return order[n.id]
                    return sum(order[p] for p in ps) / len(ps)
                ns.sort(key=bary_f)
                for i, n in enumerate(ns):
                    order[n.id] = i
            for r in range(max_rank - 1, -1, -1):
                ns = by_rank[r]
                def bary_b(n):
                    ss = succ[n.id]
                    if not ss:
                        return order[n.id]
                    return sum(order[s] for s in ss) / len(ss)
                ns.sort(key=bary_b)
                for i, n in enumerate(ns):
                    order[n.id] = i

        for r in range(max_rank + 1):
            for i, n in enumerate(by_rank[r]):
                n.order = i

        # 坐标：x 按列宽累计，y 同层垂直堆叠并整体垂直居中
        col_width = {}
        col_count = defaultdict(int)
        for n in nodes:
            col_width[n.rank] = max(col_width.get(n.rank, 0), n.w)
            col_count[n.rank] += 1
        x = MARGIN
        rank_x = {}
        for r in sorted(col_width):
            rank_x[r] = x
            x += col_width[r] + H_GAP
        content_w = x - H_GAP - MARGIN

        max_count = max(col_count.values(), default=1)
        content_h = max_count * (NODE_H + V_GAP) - V_GAP
        for n in nodes:
            n.x = rank_x[n.rank]
            col_h = col_count[n.rank] * (NODE_H + V_GAP) - V_GAP
            y0 = (content_h - col_h) / 2
            n.y = TOP + y0 + n.order * (NODE_H + V_GAP)

        return content_w + 2 * MARGIN, TOP + content_h + MARGIN

    # ── SVG 渲染 ─────────────────────────────────────────────────────────
    def render(self, path):
        W, H = self.layout()

        markers = {}
        for kind, (color, _, _) in EDGE_STYLE.items():
            key = color.replace("#", "")
            markers[kind] = (
                f'<marker id="ar-{key}" viewBox="0 0 10 10" refX="9" refY="5" '
                f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{color}"/></marker>'
            )

        parts = []
        parts.append(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}" font-family="Segoe UI, Microsoft YaHei, sans-serif">'
        )
        parts.append(f"<defs>{''.join(markers.values())}</defs>")
        parts.append(
            f'<rect width="100%" height="100%" fill="#FAFAFA"/>'
        )
        parts.append(
            f'<text x="{MARGIN}" y="30" font-size="20" font-weight="bold" fill="#111827">'
            f'{esc(self.title)}</text>'
        )

        # 边
        for e in self.edges:
            color, dashed, _ = EDGE_STYLE[e.kind]
            a = self.nodes[e.src]
            b = self.nodes[e.dst]
            marker = f'url(#ar-{color.replace("#","")})'
            dash = ' stroke-dasharray="6,5"' if dashed else ""

            if e.src == e.dst:
                # 自环：节点右上角小圈
                cx = a.x + a.w - 8
                cy = a.y + 6
                d = (f"M {cx} {cy} C {cx + 22} {cy - 20}, {cx + 22} {cy + 14}, "
                     f"{cx + 2} {cy + 8}")
                parts.append(
                    f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6" '
                    f'marker-end="{marker}"{dash}/>'
                )
                self._edge_label(parts, e, cx + 26, cy - 6)
                continue

            if a.x + a.w < b.x:
                x1, y1 = a.x + a.w, a.y + a.h / 2
                x2, y2 = b.x, b.y + b.h / 2
                cx = (x1 + x2) / 2
                d = f"M {x1} {y1} C {cx} {y1}, {cx} {y2}, {x2} {y2}"
                lx, ly = cx, (y1 + y2) / 2 - 4
            else:
                x1, y1 = a.x + a.w / 2, a.y + a.h
                x2, y2 = b.x + b.w / 2, b.y
                drop = 28 + 14 * abs(a.order - b.order)
                d = (f"M {x1} {y1} C {x1} {y1 + drop}, {x2} {y2 - drop}, {x2} {y2}")
                lx, ly = (x1 + x2) / 2, (y1 + y2) / 2

            parts.append(
                f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6" '
                f'marker-end="{marker}"{dash}/>'
            )
            self._edge_label(parts, e, lx, ly)

        # 节点
        for n in self.nodes.values():
            fill, stroke, txt = NODE_STYLE[n.kind]
            parts.append(
                f'<rect x="{n.x}" y="{n.y}" width="{n.w}" height="{n.h}" rx="8" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            )
            parts.append(
                f'<text x="{n.x + n.w / 2}" y="{n.y + 19}" font-size="13" '
                f'font-weight="600" fill="{txt}" text-anchor="middle">{esc(n.label)}</text>'
            )
            parts.append(
                f'<text x="{n.x + n.w / 2}" y="{n.y + 35}" font-size="9" '
                f'fill="{txt}" opacity="0.85" text-anchor="middle">{esc(n.sub)}</text>'
            )

        # 图例
        self._legend(parts, W)

        parts.append("</svg>")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(parts))
        return path

    @staticmethod
    def _edge_label(parts, e, lx, ly):
        if not e.label:
            return
        color = EDGE_STYLE[e.kind][2]
        parts.append(
            f'<text x="{lx}" y="{ly}" font-size="10" fill="{color}" '
            f'text-anchor="middle" stroke="#FAFAFA" stroke-width="3" '
            f'paint-order="stroke">{esc(e.label)}</text>'
        )

    def _legend(self, parts, W):
        kinds = sorted({n.kind for n in self.nodes.values()})
        x = MARGIN
        y = 48
        label_map = {
            "agg": "聚合根", "ent": "子实体", "beh": "行为", "rule": "规则",
            "role": "角色", "act": "活动", "gateway": "网关", "term": "起止",
            "report": "报表", "screen": "界面",
        }
        for k in kinds:
            fill, stroke, txt = NODE_STYLE[k]
            parts.append(
                f'<rect x="{x}" y="{y}" width="16" height="16" rx="4" '
                f'fill="{fill}" stroke="{stroke}"/>'
            )
            parts.append(
                f'<text x="{x + 22}" y="{y + 12}" font-size="11" fill="#374151">'
                f'{esc(label_map.get(k, k))}</text>'
            )
            x += 22 + text_width(label_map.get(k, k), 11) + 24
        # 图例放不下则换行省略：保留第一行即可


# ──────────────────────────────────────────────────────────────────────────
# 模型读取 + 图构建
# ──────────────────────────────────────────────────────────────────────────
def load(domain, model):
    path = os.path.join(ONT_DIR, f"{model}-{domain}-{_SUFFIX[model]}.yaml")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


_SUFFIX = {
    "m1": "object-model", "m2": "behavior-model", "m3": "rule-model",
    "m5": "actor-model", "m6": "flow-model", "m7": "report-model", "mu": "ui-model",
}


def _add_agg_tree(g, agg):
    """递归添加聚合根 + 全部子实体（含嵌套），并生成组合边。"""
    g.node(agg["id"], agg.get("name", agg["id"]), agg.get("alias", agg["id"]), "agg")

    def walk(parent_id, obj):
        for ent in obj.get("entities", []):
            eid = ent.get("alias", ent.get("name"))
            g.node(eid, ent.get("name", ""), ent.get("alias", ""), "ent")
            g.edge(parent_id, eid, "含", "composition")
            walk(eid, ent)

    walk(agg["id"], agg)


def _ref_edges(g, agg, paired):
    """聚合根/子实体属性里的 AggregateRootRef → 引用边（与 associations 去重）。"""
    containers = [agg]

    def collect(obj):
        for ent in obj.get("entities", []):
            containers.append(ent)
            collect(ent)

    collect(agg)
    for c in containers:
        src_id = agg["id"] if c is agg else c.get("alias", c.get("name"))
        for attr in c.get("attributes", []):
            if attr.get("type") != "AggregateRootRef":
                continue
            tgt = attr.get("targetAggregate")
            if not tgt or tgt not in g.nodes:
                continue
            if frozenset((src_id, tgt)) in paired:
                continue
            g.edge(src_id, tgt, "引用", "reference")


def build_l1(m1):
    g = Graph("对象关系图（M1）")
    aggs = m1.get("aggregates", [])
    for agg in aggs:
        _add_agg_tree(g, agg)
    # aggregate_associations（跨聚合关系，权威；禁止缩写为 associations）
    paired = set()
    for a in m1.get("aggregate_associations", []):
        s, t = a.get("sourceAggregate"), a.get("targetAggregate")
        if s in g.nodes and t in g.nodes:
            label = a.get("sourceRole") or "关联"
            g.edge(s, t, label, "reference")
            paired.add(frozenset((s, t)))
    # 属性引用边（未覆盖的部分）
    for agg in aggs:
        _ref_edges(g, agg, paired)
    return g


def build_l2(m1, m2):
    g = Graph("对象—行为图（M1 + M2）")
    for agg in m1.get("aggregates", []):
        g.node(agg["id"], agg.get("name", agg["id"]), agg.get("alias", agg["id"]), "agg")
    for b in m2.get("behaviors", []):
        g.node(b["id"], b.get("name", b["id"]), b["id"], "beh")
    for b in m2.get("behaviors", []):
        g.edge(b["id"], b.get("ownerEntity"), "属主", "owner")
        for t in b.get("syncTriggers", []):
            ref = t.get("behaviorRef")
            if ref:
                g.edge(b["id"], ref, "联动", "sync")
    return g


def build_l3(m2, m3, m6):
    g = Graph("流程编排图（M6 + M2 + M3）")
    flows = m6.get("flows", [])
    for fl in flows:
        for a in fl.get("activities", []):
            at = a.get("activityType", "SYSTEM_TASK")
            kind = "term" if at in ("START", "END") else ("gateway" if at == "GATEWAY" else "act")
            g.node(a["activityId"], a.get("name", a["activityId"]), a["activityId"], kind)
    # 活动链
    for fl in flows:
        for a in fl.get("activities", []):
            for nx in a.get("nextActivities", []):
                g.edge(a["activityId"], nx, "", "chain")
    # 活动 → 行为 / 规则
    for fl in flows:
        for a in fl.get("activities", []):
            if a.get("behaviorRef"):
                g.node(a["behaviorRef"], a["behaviorRef"], a["behaviorRef"], "beh")
                g.edge(a["activityId"], a["behaviorRef"], "调用", "call")
            for br in a.get("branches", []):
                if br.get("ruleRef"):
                    rid = br["ruleRef"]
                    name = _rule_name(m3, rid)
                    g.node(rid, name, rid, "rule")
                    g.edge(a["activityId"], rid, "规则", "ruleedge")
    # 行为联动
    for b in m2.get("behaviors", []):
        if b["id"] in g.nodes:
            for t in b.get("syncTriggers", []):
                ref = t.get("behaviorRef")
                if ref and ref in g.nodes:
                    g.edge(b["id"], ref, "联动", "sync")
    return g


def _rule_name(m3, rid):
    for r in m3.get("rules", []):
        if r.get("id") == rid:
            return r.get("name", rid)
    return rid


def generate(cfg, domains):
    """按域生成三层关系图；返回 [(输出相对路径, 节点数, 边数)]，跳过层不返回。"""
    global ONT_DIR, OUT_DIR
    ONT_DIR = cfg.ontology_dir
    OUT_DIR = os.path.join(ONT_DIR, "graph")

    produced = []
    made_dir = False
    for domain in domains:
        m1 = load(domain, "m1")
        m2 = load(domain, "m2")
        m3 = load(domain, "m3")
        m6 = load(domain, "m6")

        targets = [
            (f"{domain}-L1-object.svg", build_l1(m1)),
            (f"{domain}-L2-object-behavior.svg", build_l2(m1, m2)),
            (f"{domain}-L3-flow.svg", build_l3(m2, m3, m6)),
        ]
        for fname, g in targets:
            if not g.nodes:
                print(f"  [跳过] {fname}（该域无此层内容）")
                continue
            if not made_dir:
                os.makedirs(OUT_DIR, exist_ok=True)
                made_dir = True
            path = g.render(os.path.join(OUT_DIR, fname))
            produced.append((os.path.relpath(path, cfg.root), len(g.nodes), len(g.edges)))
            print(f"  [OK] {os.path.relpath(path, cfg.root)}  ({len(g.nodes)} nodes, {len(g.edges)} edges)")
    return produced
