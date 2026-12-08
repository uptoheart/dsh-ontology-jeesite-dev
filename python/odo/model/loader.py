"""七模型 YAML 加载。"""
import io
import os

import yaml

MODEL_FILES = {
    "M1": ("m1-%s-object-model.yaml", "aggregates"),
    "M2": ("m2-%s-behavior-model.yaml", "behaviors"),
    "M3": ("m3-%s-rule-model.yaml", "rules"),
    "M5": ("m5-%s-actor-model.yaml", "roles"),
    "M6": ("m6-%s-flow-model.yaml", "flows"),
    "M7": ("m7-%s-report-model.yaml", "query_reports"),
    "MU": ("mu-%s-ui-model.yaml", "screens"),
}

SCHEMA_NAMES = {
    "M1": "m1-object-model.schema.json",
    "M2": "m2-behavior-model.schema.json",
    "M3": "m3-rule-model.schema.json",
    "M5": "m5-actor-model.schema.json",
    "M6": "m6-flow-model.schema.json",
    "M7": "m7-report-model.schema.json",
    "MU": "mu-ui-model.schema.json",
}


def model_path(ontology_dir, domain, kind):
    pattern = MODEL_FILES[kind][0]
    return os.path.join(ontology_dir, pattern % domain)


def load_yaml(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_domain(ontology_dir, domain):
    """加载某域全部已存在的模型文件；缺失的键为 None（由门禁报告）。"""
    out = {}
    for kind in MODEL_FILES:
        path = model_path(ontology_dir, domain, kind)
        out[kind] = load_yaml(path) if os.path.exists(path) else None
    return out


def missing_files(ontology_dir, domain):
    return [
        MODEL_FILES[k][0] % domain
        for k in MODEL_FILES
        if not os.path.exists(model_path(ontology_dir, domain, k))
    ]
