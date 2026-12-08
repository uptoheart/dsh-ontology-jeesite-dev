#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
M1 YAML → JeeSite Entity Java 生成器

对齐 JeeSite 5.11 标准（参考 modules/test 的 TestData / TestDataChild）：
  - @Table(name="fin_bud_xxx", alias="a", label="中文名", columns={...}, orderBy="a.update_date DESC")
    （业务表自带 fin_bud_ 前缀，不套 ${_prefix}；${_prefix} 仅用于平台 js_ 表）
  - 主键 @Column(name="id", attrName="id", label="编号", isPK=true)
  - version 乐观锁字段显式 @Column（否则 JeeSite 乐观锁静默失效）
  - 公共字段 @Column(includeEntity=DataEntity.class)
  - 字符串 getter 加 @Size(min=0, max=N)，N 取自 code/db/mysql/*.sql 的 varchar(N)
  - 日期字段 getter 加 @JsonFormat(pattern="yyyy-MM-dd"|"yyyy-MM-dd HH:mm")，@Column(isUpdateForce=true)
  - 名称类字段 queryType=QueryType.LIKE
  - 子表：外键 @Column(name="父_id", attrName="父对象.id") + private 父对象 父对象; 父表持 List<子>
  - 子表构造器：Xxx() / Xxx(父对象)

表名：domain_prefix + "_" + M1.tableName（tableName 缺失时回退 table_name_map.py）
输出：
  code/backend/src/main/java/com/jeesite/modules/budget/entity/{域子包}/Xxx.java
  其中 ctrl 域无子包（直接 entity/ 下）。

用法: python3 generate_entity.py [m1_dir] [output_dir] [ddl_dir]
"""
import os
import re
import sys

import yaml

from ..model.table_map import TABLE_NAME_MAP

BASE_PKG = "com.jeesite.modules.budget.entity"


def configure(base_pkg=None):
    """由 CLI 注入宿主项目的 Entity 包名。"""
    global BASE_PKG
    if base_pkg:
        BASE_PKG = base_pkg
    return BASE_PKG

# M1 类型 → Java 类型
JAVA_TYPE = {
    "String": "String",
    "Integer": "Integer",
    "Decimal": "BigDecimal",
    "DateTime": "java.util.Date",
    "Boolean": "String",
    "Enum": "String",
    "AggregateRootRef": "String",
    "DictionaryRef": "String",
}


def to_snake(camel: str) -> str:
    """lowerCamel / PascalCase → snake_case"""
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', camel)
    s = re.sub(r'([a-z\d])([A-Z])', r'\1_\2', s)
    return s.lower()


def to_camel(snake: str) -> str:
    parts = snake.split('_')
    return parts[0] + ''.join(p[:1].upper() + p[1:] for p in parts[1:])


def cap(name: str) -> str:
    return name[:1].upper() + name[1:]


def lower_first(name: str) -> str:
    return name[:1].lower() + name[1:]


def domain_subpkg(domain_prefix: str) -> str:
    """fin_bud_ctrl → ''，fin_bud_basecfg → 'basecfg'"""
    abbr = domain_prefix.replace('fin_bud_', '')
    return '' if abbr == 'ctrl' else abbr


def table_suffix(node: dict) -> str:
    tn = node.get("tableName")
    if tn:
        return tn
    alias = node.get("alias", "")
    if alias in TABLE_NAME_MAP:
        return TABLE_NAME_MAP[alias]
    raise KeyError(f"M1 缺少 tableName 且 table_name_map.py 无映射：alias={alias}")


# ---------------------------------------------------------------------------
# DDL 解析：table → {column: varchar 长度}
# ---------------------------------------------------------------------------
CREATE_TABLE_RE = re.compile(r'CREATE TABLE\s+`?(\w+)`?\s*\((.*?)\)\s*ENGINE', re.S | re.I)
COLUMN_RE = re.compile(r'^\s*`(\w+)`\s+(\w+)(?:\((\d+)(?:\s*,\s*\d+)?\))?', re.M)


def load_ddl_lengths(ddl_dir: str) -> dict:
    lengths = {}
    if not os.path.isdir(ddl_dir):
        return lengths
    for fname in os.listdir(ddl_dir):
        if not fname.lower().endswith('.sql'):
            continue
        with open(os.path.join(ddl_dir, fname), 'r', encoding='utf-8') as f:
            sql = f.read()
        for table, body in CREATE_TABLE_RE.findall(sql):
            cols = {}
            for col, dtype, size in COLUMN_RE.findall(body):
                if size and dtype.lower() in ('varchar', 'char'):
                    cols[col] = int(size)
            lengths[table] = cols
    return lengths


# ---------------------------------------------------------------------------
# 单个 Entity 生成
# ---------------------------------------------------------------------------
def java_type_of(attr: dict) -> str:
    atype = (attr.get("type") or "String").split(',')[0].strip()
    return JAVA_TYPE.get(atype, "String")


def build_entity(domain_prefix: str, node: dict, subpkg: str, parent: dict,
                 children: list, ddl_cols: dict) -> str:
    alias = node["alias"]
    class_name = alias
    table = f"{domain_prefix}_{table_suffix(node)}"
    label = node.get("name", alias)
    pkg = BASE_PKG + (("." + subpkg) if subpkg else "")

    attrs = []
    seen = set()
    for a in node.get("attributes", []):
        n = a.get("name", "")
        if not n or n in seen:
            continue
        seen.add(n)
        attrs.append(a)

    # 父引用（子表才有）
    parent_attr = to_camel(to_snake(parent["alias"])) if parent else None
    parent_col = (node.get("parentRefColumn") or to_snake(parent["alias"]) + "_id") if parent else None

    types = {java_type_of(a) for a in attrs}
    has_date = 'java.util.Date' in types
    has_bigdecimal = 'BigDecimal' in types
    has_like = any(a.get("name", "").endswith("Name") for a in attrs)
    has_string = any(java_type_of(a) == "String" for a in attrs) or parent_attr

    lines = []
    lines.append("/**")
    lines.append(f" * {label}Entity")
    lines.append(" * @author ontology-driven-dev")
    lines.append(" * @version 2026-11-16")
    lines.append(" */")
    lines.append(f"package {pkg};")
    lines.append("")

    imps = []
    java_imps = []
    if has_date:
        java_imps.append("import java.util.Date;")
    if children:
        java_imps.append("import java.util.List;")
    if has_bigdecimal:
        java_imps.append("import java.math.BigDecimal;")
    if java_imps:
        imps.extend(java_imps)
        imps.append("")
    if has_string:
        imps.append("import jakarta.validation.constraints.Size;")
        imps.append("")
    com_imps = []
    if has_date:
        com_imps.append("import com.fasterxml.jackson.annotation.JsonFormat;")
    if children:
        com_imps.append("import com.jeesite.common.collect.ListUtils;")
    com_imps.append("import com.jeesite.common.entity.DataEntity;")
    com_imps.append("import com.jeesite.common.mybatis.annotation.Column;")
    com_imps.append("import com.jeesite.common.mybatis.annotation.Table;")
    if has_like:
        com_imps.append("import com.jeesite.common.mybatis.mapper.query.QueryType;")
    imps.extend(com_imps)
    lines.extend(imps)
    lines.append("")

    # @Table（业务表自带 fin_bud_ 前缀，不能套 ${_prefix}，否则运行期会拼成 js_fin_bud_*）
    lines.append('@Table(name="%s", alias="a", label="%s", columns={' % (table, label))
    lines.append('\t\t@Column(name="id", attrName="id", label="编号", isPK=true),')
    for a in attrs:
        name = a["name"]
        col = to_snake(name)
        lbl = (a.get("label") or name).replace('"', '\\"')
        extras = ""
        if name.endswith("Name"):
            extras += ", queryType=QueryType.LIKE"
        if java_type_of(a) == "java.util.Date":
            extras += ", isUpdateForce=true"
        lines.append(f'\t\t@Column(name="{col}", attrName="{name}", label="{lbl}"{extras}),')
    if parent:
        lines.append(f'\t\t@Column(name="{parent_col}", attrName="{parent_attr}.id", '
                     f'label="所属{parent.get("name", parent["alias"])}"),')
    lines.append('\t\t@Column(name="version", attrName="version", label="版本号"),')
    lines.append('\t\t@Column(includeEntity=DataEntity.class),')
    lines.append('\t}, orderBy="a.update_date DESC")')

    # class
    lines.append(f"public class {class_name} extends DataEntity<{class_name}> {{")
    lines.append("")
    lines.append("\tprivate static final long serialVersionUID = 1L;")
    for a in attrs:
        jt = java_type_of(a)
        lines.append(f"\tprivate {jt} {a['name']};\t\t// {a.get('label', a['name'])}")
    if parent:
        lines.append(f"\tprivate {parent['alias']} {parent_attr};\t\t// 所属{parent.get('name', parent['alias'])}")
    lines.append("\tprivate Long version;\t\t// 版本号")
    for child in children:
        child_field = lower_first(child["alias"]) + "List"
        lines.append(f"\tprivate List<{child['alias']}> {child_field} = ListUtils.newArrayList();"
                     f"\t\t// {child.get('name', child['alias'])}列表")
    lines.append("")

    # 构造器
    lines.append(f"\tpublic {class_name}() {{")
    lines.append("\t\tthis(null);")
    lines.append("\t}")
    lines.append("")
    if parent:
        lines.append(f"\tpublic {class_name}({parent['alias']} {parent_attr}) {{")
        lines.append(f"\t\tthis.{parent_attr} = {parent_attr};")
        lines.append("\t}")
    else:
        lines.append(f"\tpublic {class_name}(String id) {{")
        lines.append("\t\tsuper(id);")
        lines.append("\t}")
    lines.append("")

    # getter/setter
    for a in attrs:
        name = a["name"]
        jt = java_type_of(a)
        col = to_snake(name)
        size_len = ddl_cols.get(col)
        if jt == "String" and size_len:
            lines.append(f'\t@Size(min=0, max={size_len}, message="{a.get("label", name)}长度不能超过 {size_len} 个字符")')
        elif jt == "java.util.Date":
            pattern = "yyyy-MM-dd HH:mm" if name.lower().endswith("time") or name.endswith("Date") else "yyyy-MM-dd"
            if col.endswith("_date"):
                pattern = "yyyy-MM-dd"
            elif col.endswith("_time") or col.endswith("_datetime"):
                pattern = "yyyy-MM-dd HH:mm"
            lines.append(f'\t@JsonFormat(pattern = "{pattern}")')
        lines.append(f"\tpublic {jt} get{cap(name)}() {{")
        lines.append(f"\t\treturn {name};")
        lines.append("\t}")
        lines.append("")
        lines.append(f"\tpublic void set{cap(name)}({jt} {name}) {{")
        lines.append(f"\t\tthis.{name} = {name};")
        lines.append("\t}")
        lines.append("")

    if parent:
        lines.append(f"\tpublic {parent['alias']} get{cap(parent_attr)}() {{")
        lines.append(f"\t\treturn {parent_attr};")
        lines.append("\t}")
        lines.append("")
        lines.append(f"\tpublic void set{cap(parent_attr)}({parent['alias']} {parent_attr}) {{")
        lines.append(f"\t\tthis.{parent_attr} = {parent_attr};")
        lines.append("\t}")
        lines.append("")

    lines.append("\tpublic Long getVersion() {")
    lines.append("\t\treturn version;")
    lines.append("\t}")
    lines.append("")
    lines.append("\tpublic void setVersion(Long version) {")
    lines.append("\t\tthis.version = version;")
    lines.append("\t}")
    lines.append("")

    for child in children:
        child_field = lower_first(child["alias"]) + "List"
        lines.append(f"\tpublic List<{child['alias']}> get{cap(child_field)}() {{")
        lines.append(f"\t\treturn {child_field};")
        lines.append("\t}")
        lines.append("")
        lines.append(f"\tpublic void set{cap(child_field)}(List<{child['alias']}> {child_field}) {{")
        lines.append(f"\t\tthis.{child_field} = {child_field};")
        lines.append("\t}")
        lines.append("")

    lines.append("}")
    return "\n".join(lines)


def generate_entities(m1_path: str, out_root: str, ddl_lengths: dict) -> list:
    with open(m1_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    domain_prefix = data.get("domain_prefix", "")
    if not data.get("aggregates"):
        return []
    subpkg = domain_subpkg(domain_prefix)
    pkg_dir = os.path.join(out_root, subpkg) if subpkg else out_root
    os.makedirs(pkg_dir, exist_ok=True)

    generated = []

    def emit(node: dict, parent: dict = None):
        children = node.get("entities", []) or []
        table = f"{domain_prefix}_{table_suffix(node)}"
        code = build_entity(domain_prefix, node, subpkg, parent, children,
                            ddl_lengths.get(table, {}))
        path = os.path.join(pkg_dir, f"{node['alias']}.java")
        with open(path, 'w', encoding='utf-8') as f:
            f.write(code + "\n")
        generated.append(path)
        for child in children:
            emit(child, node)

    for agg in data["aggregates"]:
        emit(agg)
    return generated


if __name__ == "__main__":
    # 直接执行本文件仅用于临时调试；正式入口是 `odo gen entity`（路径由项目配置决定）
    m1_dir = sys.argv[1] if len(sys.argv) > 1 else "docs/ontology"
    out_root = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        *BASE_PKG.split("."))
    ddl_dir = sys.argv[3] if len(sys.argv) > 3 else "code/db/mysql"

    ddl_lengths = load_ddl_lengths(ddl_dir)
    all_files = []
    for fname in sorted(os.listdir(m1_dir)):
        if fname.startswith("m1") and fname.endswith(".yaml"):
            all_files.extend(generate_entities(os.path.join(m1_dir, fname), out_root, ddl_lengths))

    print(f"共生成 {len(all_files)} 个 Entity 类（DDL 长度表 {len(ddl_lengths)} 张）")
    for f in all_files:
        print("  " + os.path.relpath(f, out_root))
