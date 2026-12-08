"""MU/M5 → JeeSite 菜单与权限初始化 SQL。

与旧版差异：不再在模块 import 时执行，全部收敛到 generate()，由 CLI 显式调用。
"""
import io
import os

import yaml

HEADER = """-- =============================================================
-- JeeSite 菜单与权限初始化（MySQL）
-- 依据：MU UI 模型（docs/ontology/mu-*-ui-model.yaml）
--       M5 主体模型（docs/ontology/m5-*-actor-model.yaml）
-- 说明：menu_code 唯一；tree_* 由 parentCode/treeSort 派生；
--       menu_type 1菜单 2权限；is_show 1显示 0隐藏；status 2=页面待实现
-- 规范：平台表对齐 JeeSite 原生 DDL，本机 tablePrefix=js_ → js_sys_menu / js_sys_role / js_sys_role_menu
-- 幂等：menu 使用 REPLACE；role 使用 ON DUPLICATE KEY；role_menu 使用 REPLACE
-- 本文件由 odo 生成，禁止手改
-- =============================================================

SET NAMES utf8mb4;
"""

ROLE_ORDER = ["ROLE-ADMIN", "ROLE-OPERATOR", "ROLE-AUDITOR", "ROLE-SYSTEM"]
ROLE_SORT = {"ROLE-ADMIN": 10, "ROLE-OPERATOR": 20, "ROLE-AUDITOR": 30, "ROLE-SYSTEM": 90}
DEFAULT_MODULE_CODE = "budget"


def _load(ontology_dir, name):
    path = os.path.join(ontology_dir, name)
    with io.open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _pick(node, key, default=""):
    v = node.get(key, default)
    return default if v is None else v


def _esc(s):
    return str(s).replace("\\", "\\\\").replace("'", "''")


def _q(s):
    return "'%s'" % _esc(s)


def _walk(node, domain, out):
    out.append({
        "menuCode": _pick(node, "menuCode"),
        "menuName": _pick(node, "menuName"),
        "parentCode": _pick(node, "parentCode"),
        "menuType": str(_pick(node, "menuType", "1")),
        "menuHref": _pick(node, "menuHref"),
        "component": _pick(node, "component"),
        "permission": _pick(node, "permission"),
        "menuIcon": _pick(node, "menuIcon"),
        "treeSort": int(_pick(node, "treeSort", 10)),
        "isShow": str(_pick(node, "isShow", "1")),
        "status": str(_pick(node, "status", "0")),
        "domain": domain,
    })
    for child in node.get("children") or []:
        _walk(child, domain, out)


def generate(ontology_dir, domains, out_path, module_code=DEFAULT_MODULE_CODE,
             role_order=None):
    """生成菜单/权限 SQL，返回 (菜单数, 角色数, 各角色权限数)。

    module_code  写入 js_sys_menu.module_codes，由项目配置提供，不再写死 budget。
    role_order   角色输出顺序；缺省用内置顺序，M5 中出现的其他角色追加在后，不会被丢弃。
    """
    preferred = list(role_order or ROLE_ORDER)
    menus = []
    root_menu = None
    for d in domains:
        doc = _load(ontology_dir, "mu-%s-ui-model.yaml" % d)
        app = doc.get("application") or {}
        if root_menu is None and app.get("menuRoot"):
            root_menu = app["menuRoot"]
        for m in app.get("menus") or []:
            _walk(m, d, menus)

    if root_menu is None:
        raise RuntimeError("MU 模型中未找到 application.menuRoot")

    root = {
        "menuCode": root_menu["menuCode"],
        "menuName": root_menu["menuName"],
        "parentCode": str(root_menu["parentCode"]),
        "menuType": "1",
        "menuHref": root_menu.get("menuHref", ""),
        "component": "",
        "permission": "",
        "menuIcon": root_menu.get("menuIcon", ""),
        "treeSort": int(root_menu.get("treeSort", 900)),
        "isShow": str(root_menu.get("isShow", "1")),
        "status": "0",
        "domain": "root",
    }
    all_menus = [root] + menus

    by_code = {}
    for m in all_menus:
        if m["menuCode"] in by_code:
            raise RuntimeError("menuCode 重复：%s" % m["menuCode"])
        by_code[m["menuCode"]] = m

    def chain(m):
        codes, cur, seen = [], m, set()
        while cur["parentCode"] != "0":
            p = by_code.get(cur["parentCode"])
            if p is None:
                raise RuntimeError("menuCode=%s 的 parentCode=%s 不存在"
                                   % (cur["menuCode"], cur["parentCode"]))
            if p["menuCode"] in seen:
                raise RuntimeError("菜单树存在环：%s" % p["menuCode"])
            seen.add(p["menuCode"])
            codes.append(p)
            cur = p
        return list(reversed(codes))

    for m in all_menus:
        anc = chain(m)
        m["level"] = len(anc)
        m["parentCodes"] = "0," + "".join(a["menuCode"] + "," for a in anc)
        m["treeSorts"] = "".join("%010d," % a["treeSort"] for a in anc + [m])
        m["treeNames"] = "/".join([a["menuName"] for a in anc] + [m["menuName"]])
        m["leaf"] = "0" if any(c["parentCode"] == m["menuCode"] for c in all_menus) else "1"

    lines = [HEADER]
    w = lines.append
    w("-- -------------------------------------------------------------")
    w("-- 1. 菜单（menu）")
    w("-- -------------------------------------------------------------")
    cols = ("menu_code, menu_name, parent_code, parent_codes, tree_sort, tree_sorts, tree_leaf, "
            "tree_level, tree_names, menu_type, menu_href, menu_target, menu_icon, menu_color, "
            "menu_title, permission, weight, is_show, sys_code, module_codes, component, params, "
            "status, create_by, create_date, update_by, update_date, remarks")

    cur_domain = None
    for m in all_menus:
        if m["domain"] != cur_domain:
            cur_domain = m["domain"]
            label = "根节点" if cur_domain == "root" else cur_domain
            w("")
            w("-- %s" % label)
        remark = "MU 模型生成"
        if m["status"] == "2":
            remark += "；页面待实现，暂停用"
        vals = [
            _q(m["menuCode"]), _q(m["menuName"]), _q(m["parentCode"]), _q(m["parentCodes"]),
            str(m["treeSort"]), _q(m["treeSorts"]), _q(m["leaf"]), str(m["level"]),
            _q(m["treeNames"]), _q(m["menuType"]), _q(m["menuHref"]), _q(""), _q(m["menuIcon"]), _q(""),
            _q(m["menuName"]), _q(m["permission"]), "1", _q(m["isShow"]), _q("default"),
            _q(module_code), _q(m["component"]), _q(""), _q(m["status"]), _q("admin"), "NOW()",
            _q("admin"), "NOW()", _q(remark),
        ]
        w("REPLACE INTO js_sys_menu (%s) VALUES (%s);" % (cols, ", ".join(vals)))

    role_meta, role_perms = {}, {}
    for d in domains:
        doc = _load(ontology_dir, "m5-%s-actor-model.yaml" % d)
        for r in doc.get("roles") or []:
            code = r["roleId"]
            role_meta.setdefault(code, {
                "name": r.get("name", code),
                "roleType": r.get("roleType", "业务域"),
                "sort": ROLE_SORT.get(code, 50),
            })
            s = role_perms.setdefault(code, set())
            for p in r.get("permissions") or []:
                if isinstance(p, dict) and p.get("permCode"):
                    s.add(p["permCode"])
                elif isinstance(p, str) and ":" in p:
                    s.add(p)

    # 优先按配置顺序输出；M5 中出现的其他角色追加在后，避免被静默丢弃
    role_sequence = [c for c in preferred if c in role_meta]
    role_sequence += sorted(c for c in role_meta if c not in role_sequence)

    w("")
    w("-- -------------------------------------------------------------")
    w("-- 2. 角色（role）")
    w("-- -------------------------------------------------------------")
    for code in role_sequence:
        if code not in role_meta:
            continue
        meta = role_meta[code]
        w("INSERT INTO js_sys_role (role_code, role_name, role_type, role_sort, is_sys, user_type, "
          "data_scope, status, create_by, create_date, update_by, update_date, remarks) VALUES "
          "(%s, %s, %s, %d, '1', 'employee', '1', '0', 'admin', NOW(), 'admin', NOW(), %s) "
          "ON DUPLICATE KEY UPDATE role_name=VALUES(role_name), role_type=VALUES(role_type), "
          "role_sort=VALUES(role_sort), status='0', update_by='admin', update_date=NOW();"
          % (_q(code), _q(meta["name"]), _q(meta["roleType"]), meta["sort"],
             _q("角色（M5 模型生成）")))

    w("")
    w("-- -------------------------------------------------------------")
    w("-- 3. 角色菜单授权（role_menu）")
    w("-- -------------------------------------------------------------")
    for code in role_sequence:
        if code not in role_meta:
            continue
        perms = role_perms.get(code, set())
        granted = {m["menuCode"] for m in all_menus if m["permission"] and m["permission"] in perms}
        for mc in list(granted):
            for a in chain(by_code[mc]):
                granted.add(a["menuCode"])
        if not granted:
            w("")
            w("-- %s：无菜单授权（系统内部调用）" % code)
            continue
        w("")
        w("-- %s：%d 个菜单/权限节点" % (code, len(granted)))
        for mc in sorted(granted, key=lambda c: (by_code[c]["treeSorts"], c)):
            w("REPLACE INTO js_sys_role_menu (role_code, menu_code) VALUES (%s, %s);"
              % (_q(code), _q(mc)))

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with io.open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return len(all_menus), len(role_meta), {k: len(v) for k, v in role_perms.items()}
