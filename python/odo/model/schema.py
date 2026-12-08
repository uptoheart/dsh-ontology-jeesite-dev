"""JSON Schema 校验：单文件结构是否正确（跨文件引用交给 check 模块）。

与 Python 门禁的分工：
  本模块  —— 字段是否存在、类型、枚举、命名 pattern
  check    —— 跨文件引用（M6 roleRef 在 M5 是否存在等）
"""
import io
import json
import os

from .loader import MODEL_FILES, SCHEMA_NAMES, model_path


def _schemas_dir():
    # schemas/ 与 odo/ 同级
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(here, "schemas")


class SchemaResult:
    def __init__(self):
        self.errors = []
        self.checked = 0

    @property
    def ok(self):
        return not self.errors


def validate_file(yaml_path, schema_path):
    try:
        import jsonschema
    except ImportError:
        raise RuntimeError(
            "schema 校验需要 jsonschema：pip install jsonschema"
        )
    from .loader import load_yaml

    with io.open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)
    data = load_yaml(yaml_path)
    validator = jsonschema.Draft7Validator(schema)
    return [
        "%s: %s" % (os.path.basename(yaml_path), e.message)
        for e in sorted(validator.iter_errors(data), key=lambda x: list(x.path))
    ]


def validate_domain(ontology_dir, domain, schemas_dir=None):
    schemas_dir = schemas_dir or _schemas_dir()
    result = SchemaResult()
    for kind in MODEL_FILES:
        yaml_path = model_path(ontology_dir, domain, kind)
        schema_path = os.path.join(schemas_dir, SCHEMA_NAMES[kind])
        if not os.path.exists(yaml_path):
            continue
        if not os.path.exists(schema_path):
            result.errors.append(
                "%s: 未找到 schema %s" % (os.path.basename(yaml_path), SCHEMA_NAMES[kind])
            )
            continue
        result.checked += 1
        result.errors.extend(validate_file(yaml_path, schema_path))
    return result
