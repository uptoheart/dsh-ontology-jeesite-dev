"""MCP Server：把 odo 的能力暴露给任意支持 MCP 的客户端（DSH / Trae / Claude 等）。

协议：JSON-RPC 2.0，stdio 传输为按行分隔的 JSON；http 传输为 POST 单次请求。
不依赖任何 MCP SDK，便于内网离线部署。

暴露的工具：
    odo_status     查看各域阶段
    odo_validate   JSON Schema 结构校验
    odo_check      一致性门禁 + PRD 覆盖
    odo_gen_ddl    生成 DDL
    odo_gen_entity 生成 Entity（依赖 DDL）
    odo_gen_menu   生成菜单/权限 SQL
"""
import io
import json
import os
import sys
import traceback

from .. import __version__, config as config_mod

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "odo_status",
        "description": "查看项目各 L3 域所处阶段与 domain_prefix。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "odo_validate",
        "description": "对七模型 YAML 做 JSON Schema 结构校验（字段/类型/枚举/命名）。",
        "inputSchema": {
            "type": "object",
            "properties": {"domain": {"type": "string", "description": "只校验指定域，省略则全部"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "odo_check",
        "description": "跨文件语义门禁：MU/M5/代码一致性 + PRD ↔ 七模型双向覆盖。",
        "inputSchema": {
            "type": "object",
            "properties": {"domain": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "odo_gen_ddl",
        "description": "由 M1 生成 MySQL 建表语句（先于 Entity 执行）。",
        "inputSchema": {
            "type": "object",
            "properties": {"domain": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "odo_gen_entity",
        "description": "由 M1 生成 JeeSite Entity；必须在 DDL 已落盘后执行，否则缺少 @Size。",
        "inputSchema": {
            "type": "object",
            "properties": {"domain": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "odo_gen_menu",
        "description": "由 MU/M5 生成 JeeSite 菜单与权限初始化 SQL。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


class ToolError(Exception):
    pass


def _cfg():
    return config_mod.load()


def _status(_args):
    cfg = _cfg()
    state_path = os.path.join(cfg.root, ".ontology", "state.json")
    stages = {}
    if os.path.exists(state_path):
        with io.open(state_path, "r", encoding="utf-8") as f:
            stages = (json.load(f).get("stages") or {})
    rows = []
    for d in cfg.discover_domains():
        try:
            prefix = cfg.domain_prefix(d)
        except config_mod.ConfigError:
            prefix = "?"
        rows.append({"domain": d, "prefix": prefix, "stage": stages.get(d, "未开始")})
    return {"project": cfg.project["name"], "engine": __version__, "domains": rows}


def _validate(args):
    cfg = _cfg()
    from ..model.schema import validate_domain

    domain = args.get("domain")
    domains = [domain] if domain else cfg.discover_domains()
    out = []
    for d in domains:
        r = validate_domain(cfg.ontology_dir, d)
        out.append({"domain": d, "checked": r.checked, "errors": r.errors})
    return {"results": out, "ok": all(not x["errors"] for x in out)}


def _check(args):
    cfg = _cfg()
    from ..check import consistency, prd_coverage

    domains = cfg.discover_domains()
    consistency.configure(root=cfg.root, ontology_dir=cfg.ontology_dir,
                          views=cfg.frontend_views, domains=domains)
    prd_coverage.configure(root=cfg.root, ontology_dir=cfg.ontology_dir)
    rc1 = consistency.main(args.get("domain"))
    rc2 = prd_coverage.main(args.get("domain"))
    return {"consistency_errors": list(consistency.errors),
            "prd_errors": list(prd_coverage.errors),
            "ok": rc1 == 0 and rc2 == 0}


def _gen_ddl(args):
    cfg = _cfg()
    from ..gen import ddl

    domains = [args["domain"]] if args.get("domain") else cfg.discover_domains()
    written = {}
    for d in domains:
        m1 = os.path.join(cfg.ontology_dir, "m1-%s-object-model.yaml" % d)
        if not os.path.exists(m1):
            continue
        sql = ddl.generate_ddl(m1)
        if not sql or "CREATE TABLE" not in sql:
            continue
        out = os.path.join(cfg.ddl_dir, "init_%s.sql" % d)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with io.open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(sql.rstrip() + "\n")
        written[d] = {"path": os.path.relpath(out, cfg.root), "tables": sql.count("CREATE TABLE")}
    if not written:
        raise ToolError("未生成任何建表语句，检查 M1 的 aggregates")
    return {"written": written}


def _gen_entity(args):
    cfg = _cfg()
    from ..gen import entity

    entity.configure(cfg.entity_pkg)
    lengths = entity.load_ddl_lengths(cfg.ddl_dir)
    if not lengths:
        raise ToolError("DDL 目录无建表语句，请先调用 odo_gen_ddl")
    entity_root = os.path.join(cfg.backend_java, *cfg.entity_pkg.split("."))
    domains = [args["domain"]] if args.get("domain") else cfg.discover_domains()
    out = {}
    for d in domains:
        m1 = os.path.join(cfg.ontology_dir, "m1-%s-object-model.yaml" % d)
        if not os.path.exists(m1):
            continue
        prefix = cfg.domain_prefix(d)
        if not any(t.startswith(prefix + "_") for t in lengths):
            raise ToolError("[%s] DDL 中无 %s_* 表，请先调用 odo_gen_ddl" % (d, prefix))
        out[d] = len(entity.generate_entities(m1, entity_root, lengths))
    return {"entities": out, "root": os.path.relpath(entity_root, cfg.root)}


def _gen_menu(_args):
    cfg = _cfg()
    from ..gen import menu_sql

    out = os.path.join(cfg.ddl_dir, "init_menu_permission.sql")
    menus, roles, perms = menu_sql.generate(
        cfg.ontology_dir, cfg.discover_domains(), out, module_code=cfg.module_code)
    return {"path": os.path.relpath(out, cfg.root), "menus": menus, "roles": roles,
            "permissions": perms}


HANDLERS = {
    "odo_status": _status,
    "odo_validate": _validate,
    "odo_check": _check,
    "odo_gen_ddl": _gen_ddl,
    "odo_gen_entity": _gen_entity,
    "odo_gen_menu": _gen_menu,
}


def _response(req_id, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": req_id}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    return msg


def handle(msg):
    """处理单条 JSON-RPC 消息；通知类返回 None。"""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        return _response(req_id, {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "odo", "version": __version__},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return _response(req_id, {})
    if method == "tools/list":
        return _response(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        handler = HANDLERS.get(name)
        if not handler:
            return _response(req_id, error={"code": -32602, "message": "未知工具：%s" % name})
        try:
            data = handler(args)
            return _response(req_id, {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "isError": False,
            })
        except Exception as e:  # noqa: BLE001 - 工具错误要回给客户端
            return _response(req_id, {
                "content": [{"type": "text", "text": str(e)}],
                "isError": True,
            })
    if req_id is None:
        return None
    return _response(req_id, error={"code": -32601, "message": "未实现的方法：%s" % method})


def _serve_stdio():
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            resp = handle(msg)
        except Exception:  # noqa: BLE001
            resp = _response(msg.get("id"), error={"code": -32603,
                                                   "message": traceback.format_exc()})
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


def _serve_http(host, port):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            try:
                msg = json.loads(body)
            except ValueError:
                self.send_error(400, "invalid json")
                return
            resp = handle(msg)
            payload = json.dumps(resp or {}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    print("odo MCP Server listening on http://%s:%d" % (host, port), file=sys.stderr)
    HTTPServer((host, port), Handler).serve_forever()
    return 0


def serve(transport="stdio", host="127.0.0.1", port=8765):
    if transport == "http":
        return _serve_http(host, port)
    return _serve_stdio()
