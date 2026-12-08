"""项目配置：替代散落在各脚本里的 ROOT / DOMAINS / BASE_PKG / VIEWS 硬编码。

配置文件 ontology.config.yaml 位于宿主项目根目录；引擎只读它，不假设目录布局。
"""
import io
import os

import yaml

CONFIG_NAME = "ontology.config.yaml"

DEFAULTS = {
    "engine_version": "1.0.0",
    "methodology_version": "2.1",
    "project": {
        "name": "project",
        "l1": "fin",
        "l2": "bud",
        "module_code": "",
        "module_root": "com.jeesite.modules.budget",
        "backend_java": "code/backend/src/main/java",
        "backend_resources": "code/backend/src/main/resources",
        "frontend_views": "code/frontend/packages/budget/views",
        "ddl_dir": "code/db/mysql",
        "ontology_dir": "docs/ontology",
        "prd_dir": "docs/prd",
        "design_dir": "docs/design",
        "inputs_dir": "docs/inputs",
        "test_dir": "docs/test",
        "jeesite_target": "",
    },
    "domains": {},
}


class ConfigError(Exception):
    pass


class Config:
    """解析后的项目配置；所有路径都是绝对路径。"""

    def __init__(self, root, raw):
        self.root = os.path.abspath(root)
        self.raw = raw
        self.project = dict(DEFAULTS["project"])
        self.project.update(raw.get("project") or {})
        self.engine_version = raw.get("engine_version", DEFAULTS["engine_version"])
        self.methodology_version = raw.get(
            "methodology_version", DEFAULTS["methodology_version"]
        )
        self.domains = dict(raw.get("domains") or {})

    # -- 路径 ---------------------------------------------------------------
    def path(self, key):
        rel = self.project.get(key)
        if not rel:
            return ""
        return os.path.join(self.root, rel.replace("/", os.sep))

    @property
    def ontology_dir(self):
        return self.path("ontology_dir")

    @property
    def prd_dir(self):
        return self.path("prd_dir")

    @property
    def design_dir(self):
        return self.path("design_dir")

    @property
    def ddl_dir(self):
        return self.path("ddl_dir")

    @property
    def test_dir(self):
        return self.path("test_dir")

    @property
    def backend_java(self):
        return self.path("backend_java")

    @property
    def backend_resources(self):
        return self.path("backend_resources")

    @property
    def frontend_views(self):
        return self.path("frontend_views")

    @property
    def module_root(self):
        return self.project["module_root"]

    @property
    def module_code(self):
        """写入 js_sys_menu.module_codes 的模块标识；缺省取项目名。"""
        return self.project.get("module_code") or self.project.get("name") or "budget"

    @property
    def entity_pkg(self):
        return self.module_root + ".entity"

    # -- 域 -----------------------------------------------------------------
    def discover_domains(self):
        """扫描 m1-*-object-model.yaml 自动发现域，避免任何硬编码域列表。

        配置里显式声明的域优先（可覆盖 prefix），未声明的按文件名兜底。
        """
        found = []
        if not os.path.isdir(self.ontology_dir):
            return found
        for name in sorted(os.listdir(self.ontology_dir)):
            if name.startswith("m1-") and name.endswith("-object-model.yaml"):
                domain = name[len("m1-"):-len("-object-model.yaml")]
                found.append(domain)
        ordered = [d for d in self.domains if d in found]
        ordered += [d for d in found if d not in self.domains]
        return ordered

    def domain_prefix(self, domain):
        meta = self.domains.get(domain) or {}
        if meta.get("prefix"):
            return meta["prefix"]
        m1 = os.path.join(self.ontology_dir, "m1-%s-object-model.yaml" % domain)
        if os.path.exists(m1):
            with io.open(m1, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data.get("domain_prefix"):
                return data["domain_prefix"]
        raise ConfigError(
            "无法确定域 %s 的 domain_prefix：请在 ontology.config.yaml 的 domains.%s.prefix "
            "或 M1 的 domain_prefix 中声明" % (domain, domain)
        )


def find_root(start=None):
    """自 start 向上查找含 ontology.config.yaml 的目录。"""
    cur = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.exists(os.path.join(cur, CONFIG_NAME)):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def load(root=None):
    root = root or find_root()
    if not root:
        raise ConfigError(
            "未找到 %s；请先运行 `odo init` 或在项目根目录执行" % CONFIG_NAME
        )
    path = os.path.join(root, CONFIG_NAME)
    with io.open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return Config(root, raw)


def save(config):
    path = os.path.join(config.root, CONFIG_NAME)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(config.raw, f, allow_unicode=True, sort_keys=False)
