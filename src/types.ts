/** JeeSite 工程与执行结果类型 */

export interface JeeSiteProject {
  id: string
  name: string
  /** 工程根目录（含 ontology.config.yaml） */
  path: string
  /** 绑定的本体套件（来自 dsh-ontology） */
  suiteId?: string
  /** 默认域（docs/ontology/m1-{domain}-object-model.yaml） */
  domain?: string
  /** JeeSite 模块编码，如 budget、safety */
  modules: string[]
  /** JeeSite 主工程路径（可为空，填写后 sync 可用） */
  jeesiteTarget?: string
  createdAt: number
  updatedAt: number
}

export interface PythonInfo {
  available: boolean
  command: string
  version: string
  /** >= 3.8 且依赖齐备 */
  ready: boolean
  missing: string[]
  message: string
}

export interface OdoResult {
  ok: boolean
  exitCode: number
  command: string
  cwd: string
  durationMs: number
  stdout: string
  stderr: string
}

export interface ProjectStatus {
  project: JeeSiteProject
  python: PythonInfo
  configFound: boolean
  domains: string[]
  modelFiles: Record<string, boolean>
  generated: {
    ddl: string[]
    entity: string[]
    menu: string[]
    graph: string[]
  }
  stage: Record<string, string>
}

export interface GenerateInput {
  what: 'ddl' | 'entity' | 'menu' | 'graph' | 'all'
  domain?: string
  force?: boolean
}
