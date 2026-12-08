"""odo —— 本体驱动开发（Ontology-Driven Development）工具链。

对外暴露的稳定接口只有本包；具体实现分布在：
  odo.config      项目配置与域发现
  odo.model       七模型加载与 schema 校验
  odo.gen         DDL / Entity / 菜单 SQL 生成
  odo.check       一致性门禁与 PRD 覆盖检查
  odo.mcp         MCP Server
  odo.cli         命令行入口
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
