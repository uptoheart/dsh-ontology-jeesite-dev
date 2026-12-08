"""odo 命令行入口。

命令：
    odo init [目标目录]            用模板初始化一个新项目
    odo status                     查看各域所处阶段
    odo validate [--domain X]      JSON Schema 结构校验
    odo check [--domain X] [--cq]  一致性门禁 + 模型语义约束 + PRD 覆盖（+ CQ）
    odo doctor [--strict]          文档引用体检（文档漂移 / 跨仓死链）+ 分支检查
    odo gen ddl|entity|menu|graph|all   生成 DDL / Entity / 菜单 SQL / 关系图
    odo mcp                        以 stdio 启动 MCP Server
"""
import argparse
import datetime
import io
import json
import os
import shutil
import subprocess
import sys

from . import __version__, config as config_mod

TEMPLATE_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "project"
)


def _cfg():
    return config_mod.load()


def _log(msg):
    print(msg)


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
def cmd_init(args):
    target = os.path.abspath(args.target or os.getcwd())
    if not os.path.isdir(TEMPLATE_ROOT):
        return _fail("模板目录不存在：%s" % TEMPLATE_ROOT)
    os.makedirs(target, exist_ok=True)
    project = os.path.basename(target.rstrip(os.sep)) or "project"
    tokens = {"{{PROJECT_NAME}}": project, "{{L1}}": args.l1, "{{L2}}": args.l2}
    copied = 0
    for root, _dirs, files in os.walk(TEMPLATE_ROOT):
        rel = os.path.relpath(root, TEMPLATE_ROOT)
        dest_root = target if rel == "." else os.path.join(target, rel)
        os.makedirs(dest_root, exist_ok=True)
        for name in files:
            dest = os.path.join(dest_root, name)
            if os.path.exists(dest) and not args.force:
                _log("跳过已存在：%s" % os.path.relpath(dest, target))
                continue
            if name.endswith((".yaml", ".yml", ".md", ".json")):
                with io.open(os.path.join(root, name), "r", encoding="utf-8") as f:
                    text = f.read()
                for k, v in tokens.items():
                    text = text.replace(k, v)
                with io.open(dest, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            else:
                shutil.copy2(os.path.join(root, name), dest)
            copied += 1
    state_dir = os.path.join(target, ".ontology")
    os.makedirs(state_dir, exist_ok=True)
    state = os.path.join(state_dir, "state.json")
    if not os.path.exists(state):
        with io.open(state, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"stages": {}, "approvals": []}, f, ensure_ascii=False, indent=2)
    for d in ("docs/inputs", "docs/design", "code/db/mysql"):
        os.makedirs(os.path.join(target, d), exist_ok=True)
    _log("已初始化：%s（项目 %s，复制 %d 个文件）" % (target, project, copied))
    return 0


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
def cmd_status(args):
    cfg = _cfg()
    state_path = os.path.join(cfg.root, ".ontology", "state.json")
    state = {}
    if os.path.exists(state_path):
        with io.open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
    stages = state.get("stages") or {}
    domains = cfg.discover_domains()
    _log("项目：%s ｜ 引擎 %s ｜ 规范 %s" % (cfg.project["name"], __version__, cfg.methodology_version))
    if not domains:
        _log("未发现任何域（docs/ontology/m1-*-object-model.yaml）")
        return 0
    _log("%-10s %-10s %s" % ("域", "前缀", "阶段"))
    for d in domains:
        try:
            prefix = cfg.domain_prefix(d)
        except config_mod.ConfigError:
            prefix = "?"
        _log("%-10s %-10s %s" % (d, prefix, stages.get(d, "未开始")))
    return 0


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------
def cmd_validate(args):
    cfg = _cfg()
    from .model.schema import validate_domain

    domains = [args.domain] if args.domain else cfg.discover_domains()
    if not domains:
        return _fail("未发现任何域")
    total_errors = 0
    for d in domains:
        result = validate_domain(cfg.ontology_dir, d)
        if result.errors:
            total_errors += len(result.errors)
            _log("[%s] 结构校验失败（%d）" % (d, len(result.errors)))
            for e in result.errors:
                _log("  " + e)
        else:
            _log("[%s] 结构校验通过（%d 个文件）" % (d, result.checked))
    return 1 if total_errors else 0


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------
def cmd_check(args):
    cfg = _cfg()
    from .check import baseline, consistency, prd_coverage, semantics

    domains = cfg.discover_domains()
    if not domains:
        return _fail("未发现任何域")

    consistency.configure(
        root=cfg.root,
        ontology_dir=cfg.ontology_dir,
        views=cfg.frontend_views,
        domains=domains,
    )
    prd_coverage.configure(root=cfg.root, ontology_dir=cfg.ontology_dir)
    baseline.configure(root=cfg.root, ontology_dir=cfg.ontology_dir)
    semantics.configure(root=cfg.root, ontology_dir=cfg.ontology_dir, domains=domains)

    rc_baseline = baseline.main(args.domain)
    _log("")
    rc_consistency = consistency.main(args.domain)
    _log("")
    rc_semantics = semantics.main(args.domain)
    _log("")
    rc_prd = prd_coverage.main(args.domain)

    rc_cq = 0
    if getattr(args, "cq", False):
        from .check import cq

        cq.configure(root=cfg.root, ontology_dir=cfg.ontology_dir,
                     test_dir=cfg.test_dir, domains=domains)
        _log("")
        rc_cq = cq.main(args.domain)
    return 1 if (rc_baseline or rc_consistency or rc_semantics or rc_prd or rc_cq) else 0


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------
def cmd_doctor(args):
    root = None
    branch = args.branch
    try:
        cfg = _cfg()
        root = cfg.root
        if branch is None:
            branch = (cfg.raw.get("git") or {}).get("main_branch", "main")
    except config_mod.ConfigError:
        pass  # 在工具仓自身等无配置目录下也可运行
    from .doctor import main as doctor_main

    rc = doctor_main(root or os.getcwd(), expected_branch=branch or "main",
                     strict=args.strict)

    from .check import prd_skeleton

    rc2 = prd_skeleton.main(root or os.getcwd())

    from .check import ears

    ears.main(root or os.getcwd())  # 提示级，不参与退出码
    return 1 if (rc or rc2) else 0


# ---------------------------------------------------------------------------
# gen
# ---------------------------------------------------------------------------
def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip() + "\n")


def _gen_ddl(cfg, domains):
    from .gen import ddl

    count = 0
    for d in domains:
        m1 = os.path.join(cfg.ontology_dir, "m1-%s-object-model.yaml" % d)
        if not os.path.exists(m1):
            _log("[%s] 跳过：无 M1" % d)
            continue
        sql = ddl.generate_ddl(m1)
        if not sql or "CREATE TABLE" not in sql:
            _log("[%s] 跳过：M1 未产出建表语句" % d)
            continue
        out = os.path.join(cfg.ddl_dir, "init_%s.sql" % d)
        if os.path.exists(out) and not cfg.raw.get("_force"):
            pass
        _write(out, sql)
        count += sql.count("CREATE TABLE")
        _log("[%s] DDL → %s" % (d, os.path.relpath(out, cfg.root)))
    if not count:
        raise RuntimeError("未生成任何建表语句；检查 M1 的 aggregates 结构")
    _log("合计 %d 张表" % count)


def _gen_entity(cfg, domains):
    from .gen import entity

    entity.configure(cfg.entity_pkg)
    lengths = entity.load_ddl_lengths(cfg.ddl_dir)
    if not lengths:
        raise RuntimeError(
            "DDL 目录无建表语句：%s；Entity 将缺少 @Size 注解（静默错误），请先执行 gen ddl"
            % cfg.ddl_dir
        )
    entity_root = os.path.join(cfg.backend_java, *cfg.entity_pkg.split("."))
    total = 0
    for d in domains:
        m1 = os.path.join(cfg.ontology_dir, "m1-%s-object-model.yaml" % d)
        if not os.path.exists(m1):
            continue
        prefix = cfg.domain_prefix(d)
        if not any(t.startswith(prefix + "_") for t in lengths):
            raise RuntimeError("[%s] DDL 中无 %s_* 表，先执行 gen ddl" % (d, prefix))
        files = entity.generate_entities(m1, entity_root, lengths)
        total += len(files)
        _log("[%s] Entity %d 个" % (d, len(files)))
    _log("合计 %d 个 Entity → %s" % (total, entity_root))


def _gen_menu(cfg, domains):
    from .gen import menu_sql

    out = os.path.join(cfg.ddl_dir, "init_menu_permission.sql")
    menus, roles, perms = menu_sql.generate(
        cfg.ontology_dir, domains, out, module_code=cfg.module_code)
    _log("菜单 %d 个 / 角色 %d 个 → %s" % (menus, roles, os.path.relpath(out, cfg.root)))
    for code, n in perms.items():
        _log("  %s: %d 项权限" % (code, n))


def _gen_graph(cfg, domains):
    from .gen import graph

    produced = graph.generate(cfg, domains)
    if not produced:
        raise RuntimeError("未生成任何关系图；检查七模型 YAML 是否存在")
    _log("关系图 %d 张 → %s" % (len(produced), os.path.relpath(
        os.path.join(cfg.ontology_dir, "graph"), cfg.root)))


def cmd_gen(args):
    cfg = _cfg()
    cfg.raw["_force"] = args.force
    domains = [args.domain] if args.domain else cfg.discover_domains()
    if not domains:
        return _fail("未发现任何域")
    try:
        if args.what in ("ddl", "all"):
            _gen_ddl(cfg, domains)
        if args.what in ("entity", "all"):
            _gen_entity(cfg, domains)
        if args.what in ("menu", "all"):
            _gen_menu(cfg, cfg.discover_domains())
        if args.what in ("graph", "all"):
            _gen_graph(cfg, cfg.discover_domains())
    except Exception as e:  # noqa: BLE001 - CLI 边界统一转成退出码
        return _fail(str(e))
    return 0


# ---------------------------------------------------------------------------
# approve
# ---------------------------------------------------------------------------
def _state_path(cfg):
    return os.path.join(cfg.root, ".ontology", "state.json")


def _read_state(cfg):
    path = _state_path(cfg)
    if not os.path.exists(path):
        return {"stages": {}, "approvals": []}
    with io.open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_state(cfg, state):
    path = _state_path(cfg)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _stage_no(stage):
    """S1~S6 → 1~6；无法解析返回 0。"""
    try:
        return int(str(stage).lstrip("Ss"))
    except (TypeError, ValueError):
        return 0


def cmd_approve(args):
    cfg = _cfg()
    domains = cfg.discover_domains()
    if args.domain not in domains:
        return _fail("未知域 %s；已发现：%s" % (args.domain, ", ".join(domains) or "无"))
    if not args.reason:
        return _fail("必须提供 --reason：审批凭据要记录批准理由")
    state = _read_state(cfg)
    stages = state.setdefault("stages", {})
    approvals = state.setdefault("approvals", [])
    approvals.append({
        "domain": args.domain,
        "stage": args.stage,
        "by": args.by,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "reason": args.reason,
        "status": args.status,
    })
    # 进度只前进不后退：补审早期阶段不应把已到达的后期阶段覆盖掉
    current = stages.get(args.domain, "S0")
    if _stage_no(args.stage) >= _stage_no(current):
        stages[args.domain] = args.stage
    _write_state(cfg, state)
    tag = "（accepted-risk，不得进入生产）" if args.status == "accepted-risk" else ""
    _log("已记录审批：%s %s by %s%s；当前阶段 %s"
         % (args.domain, args.stage, args.by, tag, stages.get(args.domain)))
    return 0


# ---------------------------------------------------------------------------
# sync
# ---------------------------------------------------------------------------
def _sync_plan(cfg):
    target = cfg.project.get("jeesite_target") or ""
    if not target:
        raise config_mod.ConfigError(
            "未配置 project.jeesite_target；如需同步请在 ontology.config.yaml 填写目标工程路径"
        )
    target = os.path.abspath(target)
    if not os.path.isdir(os.path.join(target, "modules")):
        raise config_mod.ConfigError("目标工程下没有 modules 目录：%s" % target)
    module = cfg.module_code
    dest_java = os.path.join(target, "modules", module, "src", "main", "java")
    dest_res = os.path.join(target, "modules", module, "src", "main", "resources", "mappings")
    src_mappings = os.path.join(
        cfg.backend_resources, "mappings", "modules", module)
    return target, module, dest_java, dest_res, src_mappings


def cmd_sync(args):
    cfg = _cfg()
    try:
        target, module, dest_java, dest_res, src_mappings = _sync_plan(cfg)
    except config_mod.ConfigError as e:
        return _fail(str(e))

    src_java = cfg.backend_java
    if not os.path.isdir(src_java):
        return _fail("源 Java 目录不存在：%s" % src_java)

    java_count = sum(len(f) for _r, _d, f in os.walk(src_java))
    has_mappings = os.path.isdir(src_mappings)

    _log("同步计划：")
    _log("  Java   %s → %s（%d 个文件）" % (src_java, dest_java, java_count))
    if has_mappings:
        _log("  XML    %s → %s" % (src_mappings, dest_res))
    else:
        _log("  XML    跳过（源目录不存在）")
    _log("  模块   %s" % module)

    if not args.apply:
        _log("\n[dry-run] 未做任何改动；确认无误后加 --apply 执行")
        return 0

    backup = None
    if not args.no_backup:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
        backup = os.path.join(os.path.dirname(target), "_backup_%s_%s" % (module, stamp))
        module_dir = os.path.join(target, "modules", module)
        if os.path.isdir(module_dir):
            shutil.copytree(
                module_dir, backup,
                ignore=shutil.ignore_patterns("target"))
            _log("已备份 → %s" % backup)
        else:
            _log("目标模块不存在，跳过备份（首次接入）")

    shutil.copytree(src_java, dest_java, dirs_exist_ok=True)
    _log("已同步 Java")
    if has_mappings:
        shutil.copytree(src_mappings, dest_res, dirs_exist_ok=True)
        _log("已同步 MyBatis XML")

    if not args.no_build:
        module_dir = os.path.join(target, "modules", module)
        _log("\n编译验证：mvn -o -DskipTests compile")
        rc = subprocess.run(
            ["mvn", "-o", "-DskipTests", "compile"], cwd=module_dir).returncode
        if rc != 0:
            return _fail("编译失败（退出码 %d）；备份保留在 %s" % (rc, backup))
        _log("编译通过")
    return 0


# ---------------------------------------------------------------------------
# mcp
# ---------------------------------------------------------------------------
def cmd_mcp(args):
    from .mcp.server import serve

    return serve(transport=args.transport, host=args.host, port=args.port)


def _fail(msg):
    print("[FAIL] %s" % msg, file=sys.stderr)
    return 1


def build_parser():
    p = argparse.ArgumentParser(prog="odo", description="本体驱动开发工具链")
    p.add_argument("--version", action="version", version="odo %s" % __version__)
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("init", help="用模板初始化新项目")
    sp.add_argument("target", nargs="?", help="目标目录（默认当前目录）")
    sp.add_argument("--force", action="store_true", help="覆盖已存在文件")
    sp.add_argument("--l1", default="fin", help="L1 领域缩写（默认 fin）")
    sp.add_argument("--l2", default="bud", help="L2 子域缩写（默认 bud）")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("status", help="查看各域阶段")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("validate", help="JSON Schema 结构校验")
    sp.add_argument("--domain")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("check", help="一致性门禁 + 模型语义约束 + PRD 覆盖")
    sp.add_argument("--domain")
    sp.add_argument("--cq", action="store_true", help="同时执行 docs/test/cq-{域}.yaml 的 CQ 验证")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("doctor", help="文档引用体检 + 分支检查")
    sp.add_argument("--branch", help="约定的主分支名（默认读配置，缺省 main）")
    sp.add_argument("--strict", action="store_true", help="分支不符合约定也判失败")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("gen", help="生成 DDL / Entity / 菜单 SQL / 关系图")
    sp.add_argument("what", choices=["ddl", "entity", "menu", "graph", "all"])
    sp.add_argument("--domain")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_gen)

    sp = sub.add_parser("approve", help="记录阶段审批凭据")
    sp.add_argument("--domain", required=True)
    sp.add_argument("--stage", required=True, help="阶段编号，如 S2 / S3 / S4")
    sp.add_argument("--by", default="平台负责人", help="审批人")
    sp.add_argument("--reason", required=True, help="批准理由（必填）")
    sp.add_argument("--status", choices=["verified", "accepted-risk"],
                    default="verified", help="accepted-risk 不得进入生产")
    sp.set_defaults(func=cmd_approve)

    sp = sub.add_parser("sync", help="同步到 JeeSite 工程（默认 dry-run）")
    sp.add_argument("--apply", action="store_true", help="真正执行写入")
    sp.add_argument("--no-backup", action="store_true", help="跳过备份")
    sp.add_argument("--no-build", action="store_true", help="跳过 mvn 编译")
    sp.set_defaults(func=cmd_sync)

    sp = sub.add_parser("mcp", help="启动 MCP Server")
    sp.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.set_defaults(func=cmd_mcp)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except config_mod.ConfigError as e:
        return _fail(str(e))


if __name__ == "__main__":
    sys.exit(main())
