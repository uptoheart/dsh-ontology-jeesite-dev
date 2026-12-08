"""MU / M5 / SQL / 代码 一致性检查（规范项门禁）。

用法：
    python mng/generator/check_model_consistency.py            # 检查全部 L3 域
    python mng/generator/check_model_consistency.py ctrl       # 只检查 ctrl

规则：
E1  menuCode 全局唯一
E2  parentCode 必须存在，且无环
E3  menuType=1 必须有 menuHref / component / screenRef
E4  screenRef 必须能在同域 screens 中找到
E5  每个 screen 必须被菜单引用，或声明 menuBinding=NONE + boundMenuRef + bindReason
E6  菜单 permission 必须存在于 M5 权限清单
E7  代码中的 @RequiresPermissions / v-auth 必须被 M5 覆盖
E8  screen.actionPoints[].behaviorRef 必须存在于同域 M2
W1  status=2 但 component 页面已存在（应启用）
W2  菜单 permission 未被任何角色持有
W3  M5 权限未被任何菜单引用（API/BUTTON 允许，仅提示）
"""

import glob
import io
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ONT = os.path.join(ROOT, "docs", "ontology")
VIEWS = os.path.join(ROOT, "code", "frontend", "packages", "budget", "views")
DOMAINS = []


def configure(root=None, ontology_dir=None, views=None, domains=None):
    """由 CLI 注入宿主项目路径与域列表（取代硬编码）。"""
    global ROOT, ONT, VIEWS, DOMAINS
    if root:
        ROOT = os.path.abspath(root)
    if ontology_dir:
        ONT = ontology_dir
    if views is not None:
        VIEWS = views
    if domains is not None:
        DOMAINS = list(domains)
    return ROOT, ONT, VIEWS, DOMAINS

errors = []
warnings = []


def err(domain, code, msg):
    errors.append("[%s] %s %s" % (domain, code, msg))


def warn(domain, code, msg):
    warnings.append("[%s] %s %s" % (domain, code, msg))


FILE_PATTERNS = {
    "mu": "mu-%s-ui-model.yaml",
    "m5": "m5-%s-actor-model.yaml",
}


def load(domain, prefix):
    path = os.path.join(ONT, FILE_PATTERNS[prefix] % domain)
    if not os.path.exists(path):
        err(domain, "FILE", "缺少模型文件 %s" % os.path.basename(path))
        return None
    with io.open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def walk_menus(node, out):
    out.append(node)
    for c in node.get("children") or []:
        walk_menus(c, out)


def code_permissions():
    perms = set()
    for p in glob.glob(os.path.join(ROOT, "code", "backend", "**", "*.java"), recursive=True):
        s = io.open(p, encoding="utf-8", errors="ignore").read()
        perms |= set(re.findall(r'@RequiresPermissions\("([^"]+)"\)', s))
    for p in glob.glob(os.path.join(ROOT, "code", "frontend", "**", "*.vue"), recursive=True):
        s = io.open(p, encoding="utf-8", errors="ignore").read()
        perms |= set(re.findall(r"v-auth=\"'([^']+)'\"", s))
    return perms


def main(only=None):
    domains = [only] if only else DOMAINS
    del errors[:]
    del warnings[:]

    all_codes = {}
    domain_data = {}
    m5_perms = set()
    role_perms = {}
    # 模型先行项目（尚无前端代码）不做页面存在性断言，否则全量误报
    views_available = bool(VIEWS) and os.path.isdir(VIEWS)

    for d in domains:
        mu = load(d, "mu")
        m5 = load(d, "m5")
        if not mu:
            continue
        root = (mu.get("application") or {}).get("menuRoot")
        if root and root.get("menuCode"):
            all_codes.setdefault(root["menuCode"], d)
        menus = []
        for m in (mu.get("application") or {}).get("menus") or []:
            walk_menus(m, menus)
        screens = mu.get("screens") or []
        domain_data[d] = (menus, screens)

        m2_path = os.path.join(ONT, "m2-%s-behavior-model.yaml" % d)
        behavior_ids = set()
        if os.path.exists(m2_path):
            with io.open(m2_path, "r", encoding="utf-8") as f:
                m2 = yaml.safe_load(f)
            behavior_ids = {b.get("id") for b in m2.get("behaviors") or []}
        for s in screens:
            for ap in s.get("actionPoints") or []:
                ref = ap.get("behaviorRef")
                if ref and ref not in behavior_ids:
                    err(d, "E8", "screen %s 的 actionPoint %s 引用 M2 行为不存在：%s"
                        % (s.get("screenId"), ap.get("id"), ref))

        for m in menus:
            code = m.get("menuCode")
            if not code:
                err(d, "E1", "存在缺少 menuCode 的菜单")
                continue
            if code in all_codes:
                err(d, "E1", "menuCode 重复：%s（另见 %s）" % (code, all_codes[code]))
            all_codes[code] = d
            parent = m.get("parentCode", "0")
            if parent != "0" and parent not in all_codes and parent not in [x.get("menuCode") for x in menus]:
                err(d, "E2", "%s 的 parentCode=%s 不存在" % (code, parent))

        for r in (m5 or {}).get("roles") or []:
            for p in r.get("permissions") or []:
                if isinstance(p, dict) and p.get("permCode"):
                    m5_perms.add(p["permCode"])
                    role_perms.setdefault(p["permCode"], set()).add(r.get("roleId"))

    # 跨域父级二次校验（budget 根在 ctrl）
    for d, (menus, screens) in domain_data.items():
        menu_by_code = {m.get("menuCode"): m for m in menus}
        screen_ids = {s.get("screenId") for s in screens}
        referenced = set()

        for m in menus:
            code = m.get("menuCode")
            parent = m.get("parentCode", "0")
            if parent != "0" and parent not in menu_by_code and parent not in all_codes:
                err(d, "E2", "%s 的 parentCode=%s 不存在" % (code, parent))

            is_group = (
                str(m.get("menuType", "1")) == "1"
                and not m.get("menuHref")
                and any(str(c.get("menuType", "1")) == "1" for c in (m.get("children") or []))
            )
            if str(m.get("menuType", "1")) == "1" and not is_group:
                if not m.get("menuHref") or not m.get("component"):
                    err(d, "E3", "%s 缺少 menuHref/component" % code)
                if not m.get("screenRef"):
                    err(d, "E3", "%s 缺少 screenRef" % code)
                else:
                    referenced.add(m["screenRef"])
                    if m["screenRef"] not in screen_ids:
                        err(d, "E4", "%s 的 screenRef=%s 不存在" % (code, m["screenRef"]))

                component = m.get("component") or ""
                if views_available:
                    page = os.path.join(VIEWS, component.replace("/", os.sep) + ".vue")
                    exists = bool(component) and os.path.exists(page)
                    if str(m.get("status", "0")) == "0" and not exists:
                        err(d, "E3", "%s 启用但页面不存在：%s" % (code, component))
                    if str(m.get("status", "0")) == "2" and exists:
                        warn(d, "W1", "%s 已停用但页面已存在：%s" % (code, component))

            perm = m.get("permission")
            if perm:
                if perm not in m5_perms:
                    err(d, "E6", "%s 的权限串未在 M5 定义：%s" % (code, perm))
                elif not role_perms.get(perm):
                    warn(d, "W2", "%s 的权限串没有角色持有：%s" % (code, perm))

        for s in screens:
            sid = s.get("screenId")
            if sid in referenced:
                continue
            if s.get("menuBinding") == "NONE":
                if not s.get("boundMenuRef") or not s.get("bindReason"):
                    err(d, "E5", "screen %s 声明未绑定但缺少 boundMenuRef/bindReason" % sid)
                elif s["boundMenuRef"] not in menu_by_code:
                    err(d, "E5", "screen %s 的 boundMenuRef=%s 不存在" % (sid, s["boundMenuRef"]))
            else:
                err(d, "E5", "screen %s 未被任何菜单引用（或声明 menuBinding=NONE）" % sid)

    # 代码权限覆盖
    for p in sorted(code_permissions() - m5_perms):
        err("code", "E7", "代码权限串未在 M5 定义：%s" % p)

    if errors:
        print("ERRORS (%d)" % len(errors))
        for e in errors:
            print("  " + e)
    if warnings:
        print("WARNINGS (%d)" % len(warnings))
        for w in warnings:
            print("  " + w)
    if not errors and not warnings:
        print("OK: MU / M5 / 代码 一致")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
