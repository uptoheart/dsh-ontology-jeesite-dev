#!/usr/bin/env python3
"""
M1 YAML → DDL SQL 生成器
读取 docs/ontology/m1*.yaml，为每个聚合根/子实体自动生成 CREATE TABLE SQL。

表名来源（优先级）：
  1. M1 中的 tableName 字段（权威，由 migrate_m1_add_tablename.py 写入）
  2. 回退到 to_snake(alias)（仅用于未迁移的 M1）

字段类型映射：
  String          → varchar(64)
  Integer         → int
  Decimal         → decimal(20,4)
  DateTime        → datetime
  Boolean         → char(1)
  Enum            → varchar(32)
  AggregateRootRef→ varchar(64)
  DictionaryRef   → varchar(32)

输出到 stdout。
用法: python3 generate_ddl.py [m1_dir]
"""
import os, re, sys, yaml

# 业务字段类型 → MySQL 列定义
TYPE_MAP = {
    "String":    "varchar(64)",
    "Integer":   "int",
    "Decimal":   "decimal(20,4)",
    "DateTime":  "datetime",
    "Boolean":   "char(1)",
    "Enum":      "varchar(32)",
    "AggregateRootRef": "varchar(64)",
    "DictionaryRef":    "varchar(32)",
}

PUBLIC_COLUMNS_HEAD = """  `id`            varchar(64)  NOT NULL COMMENT '编号',
  `version`       bigint       NOT NULL DEFAULT 0 COMMENT '乐观锁版本',"""

PUBLIC_COLUMNS_TAIL = """  `status`        char(1)      NOT NULL DEFAULT '0' COMMENT '状态',
  `create_by`     varchar(64)  NULL,
  `create_date`   datetime     NULL,
  `update_by`     varchar(64)  NULL,
  `update_date`   datetime     NULL,
  `remarks`       varchar(500) NULL,"""

SNAKE_RE = re.compile(r'(?<=[a-z])[A-Z]|[A-Z]+(?=[A-Z][a-z])')


def to_snake(camel: str) -> str:
    """PascalCase → snake_case（兜底用，仅在 M1 缺 tableName 时）"""
    s = SNAKE_RE.sub(lambda m: '_' + m.group(0), camel).lower()
    return s


def table_name_of(domain_prefix: str, node: dict, alias: str) -> str:
    """优先用 tableName 字段，否则回退 to_snake"""
    tn = node.get("tableName")
    if tn:
        return f"{domain_prefix}_{tn}"
    return f"{domain_prefix}_{to_snake(alias)}"


def attr_to_column(at: dict):
    """单个属性 → (列SQL, [索引SQL列表])"""
    name = at.get("name", "")
    label = at.get("label", "").replace("|", "/")
    atype = (at.get("type", "String") or "String").split(",")[0].strip()
    required = at.get("required", False)
    is_unique = at.get("unique", False)
    mysql_type = TYPE_MAP.get(atype, "varchar(64)")

    col_name = to_snake(name)
    nullable = "NOT NULL" if required else "NULL"
    default = ""
    if atype == "Enum" and at.get("defaultValue"):
        dv = at["defaultValue"]
        default = f" DEFAULT '{dv}'"

    col_sql = f"  `{col_name}` {mysql_type} {nullable}{default} COMMENT '{label}'"
    indexes = []
    if is_unique:
        indexes.append(f"  UNIQUE KEY `uk_{col_name}` (`{col_name}`)")
    if atype == "AggregateRootRef" and not col_name.startswith("parent"):
        indexes.append(f"  KEY `idx_{col_name}` (`{col_name}`)")
    return col_sql, indexes


def gen_aggregate_ddl(domain_prefix: str, agg: dict, out):
    alias = agg.get("alias", "")
    table = table_name_of(domain_prefix, agg, alias)
    comment = agg.get("name", alias)

    out.append(f"CREATE TABLE `{table}` (")
    out.append(PUBLIC_COLUMNS_HEAD)
    for at in agg.get("attributes", []):
        col, idxs = attr_to_column(at)
        out.append(col + ",")
    out.append(PUBLIC_COLUMNS_TAIL)
    for at in agg.get("attributes", []):
        _, idxs = attr_to_column(at)
        out.extend(idxs)
    out.append(f"  PRIMARY KEY (`id`)")
    out.append(f") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='{comment}';")
    out.append("")

    # 子实体 → 从表（递归）
    for ent in agg.get("entities", []):
        gen_entity_ddl(domain_prefix, agg, ent, out)


def gen_entity_ddl(domain_prefix: str, parent: dict, ent: dict, out):
    ent_alias = ent.get("alias", "")
    parent_alias = parent.get("alias", "")
    # tableName 已含完整后缀（如 orgmap_value / field_convert_def），直接用
    ent_tn = ent.get("tableName") or to_snake(ent_alias)
    table = f"{domain_prefix}_{ent_tn}"

    parent_ref = ent.get("parentRefColumn") or to_snake(parent_alias) + "_id"
    comment = f"{parent.get('name','')} - {ent.get('name', ent_alias)}"

    out.append(f"-- 子实体: {ent.get('name', ent_alias)}")
    out.append(f"CREATE TABLE `{table}` (")
    out.append(PUBLIC_COLUMNS_HEAD)
    out.append(f"  `{parent_ref}` varchar(64) NOT NULL COMMENT '所属{parent.get('name','')}',")
    for at in ent.get("attributes", []):
        col, idxs = attr_to_column(at)
        out.append(col + ",")
    out.append(PUBLIC_COLUMNS_TAIL)
    out.append(f"  KEY `idx_{table}_{parent_ref}` (`{parent_ref}`)")
    out.append(f"  PRIMARY KEY (`id`)")
    out.append(f") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='{comment}';")
    out.append("")

    # 孙级子实体（递归）
    for sub in ent.get("entities", []):
        gen_entity_ddl(domain_prefix, ent, sub, out)


def generate_ddl(m1_path: str):
    with open(m1_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    domain_prefix = data.get("domain_prefix", "")
    if not data.get("aggregates"):
        return

    out = []
    out.append(f"-- =========================================")
    out.append(f"-- 域: {data.get('domain','')} ({domain_prefix})")
    out.append(f"-- 来源: {os.path.basename(m1_path)}")
    out.append(f"-- =========================================")
    out.append("")
    for agg in data["aggregates"]:
        gen_aggregate_ddl(domain_prefix, agg, out)
    return "\n".join(out)


if __name__ == "__main__":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    m1_dir = os.path.join(script_dir, "../../docs/ontology")
    if len(sys.argv) > 1:
        m1_dir = sys.argv[1]
    for fname in sorted(os.listdir(m1_dir)):
        if fname.startswith("m1") and fname.endswith(".yaml"):
            result = generate_ddl(os.path.join(m1_dir, fname))
            if result:
                print(result)