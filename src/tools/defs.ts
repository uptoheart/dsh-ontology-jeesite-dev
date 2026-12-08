import { defineTool } from '@deepseek-ai/dsh-tools'
import { existsSync } from 'node:fs'
import { mkdir } from 'node:fs/promises'
import { isAbsolute, resolve } from 'node:path'
import { detectPython, odoBundleOk, runOdo } from '../python.js'
import { getProject, listProjects, upsertProject, touchProject } from '../projects.js'
import { importOntology } from '../ontology-import.js'
import { buildStatus } from '../status.js'
import type { OdoResult } from '../types.js'

const OUTPUT = {
  schema: {
    type: 'object',
    properties: {
      success: { type: 'boolean', required: true, description: '是否成功' },
      message: { type: 'string', required: true, description: '结果摘要' },
      exitCode: { type: 'number', description: 'odo 退出码（未执行时为 -1）' },
      command: { type: 'string', description: '实际执行的命令' },
      stdout: { type: 'string', description: '标准输出（尾部 200 行）' },
      stderr: { type: 'string', description: '标准错误（尾部 200 行）' },
      durationMs: { type: 'number', description: '耗时（毫秒）' },
      data: { type: 'string', description: '附加数据（JSON 字符串）' },
    },
    additionalProperties: false,
  },
  render: (_args: unknown, value: unknown) => [{ type: 'text' as const, text: JSON.stringify(value, null, 2) }],
} as const

function toResult(r: OdoResult, message: string, data?: unknown) {
  return {
    success: r.ok,
    message,
    exitCode: r.exitCode,
    command: r.command,
    stdout: r.stdout,
    stderr: r.stderr,
    durationMs: r.durationMs,
    data: data === undefined ? '' : JSON.stringify(data),
  }
}

function fail(message: string) {
  return { success: false, message, exitCode: -1, command: '', stdout: '', stderr: '', durationMs: 0, data: '' }
}

async function resolveProject(projectId?: string) {
  if (projectId) {
    const p = await getProject(projectId)
    if (!p) throw new Error(`工程 ${projectId} 不存在；先执行 jeesite-project-init`)
    return p
  }
  const all = await listProjects()
  if (all.length === 1) return all[0]
  if (all.length === 0) throw new Error('尚未注册任何 JeeSite 工程；先执行 jeesite-project-init')
  throw new Error(`存在多个工程，请指定 projectId：${all.map(p => `${p.id}(${p.name})`).join('、')}`)
}

function ensurePython(): string | null {
  if (!odoBundleOk()) return '插件内置 odo 引擎缺失（python/odo/cli.py），请重新安装插件'
  const py = detectPython()
  if (!py.available) return py.message
  return null
}

// ─────────────── 1. 初始化工程 ───────────────

export const projectInitTool = defineTool({
  name: 'jeesite-project-init',
  description: '初始化一个 JeeSite 本体驱动开发工程：拷贝七模型模板与目录骨架，注册到多工程清单；给 suiteId 时同时从本体套件导入七模型草稿。',
  parameters: {
    name: { type: 'string', required: true, description: '工程名称（用作模块名，如 budget）' },
    path: { type: 'string', required: true, description: '工程根目录绝对路径（不存在会自动创建）' },
    suiteId: { type: 'string', description: '要绑定/导入的本体套件 ID（来自 dsh-ontology）' },
    domain: { type: 'string', description: '默认域标识（如 budget；缺省取套件域名）' },
    l1: { type: 'string', description: '表前缀 L1，缺省 app' },
    l2: { type: 'string', description: '表前缀 L2，缺省取域名' },
    modules: { type: 'array', items: { type: 'string' }, description: 'JeeSite 模块编码列表，缺省 [name]' },
    force: { type: 'boolean', description: '覆盖已存在的模板/模型文件' },
  },
  output: OUTPUT,
  async execute(args) {
    const err = ensurePython()
    if (err) return fail(err)
    const dir = isAbsolute(args.path) ? args.path : resolve(args.path)
    await mkdir(dir, { recursive: true })

    const l1 = args.l1 || 'app'
    const l2 = args.l2 || (args.domain || args.name).toLowerCase().replace(/[^a-z0-9]+/g, '')
    const odoArgs = ['init', dir, '--l1', l1, '--l2', l2]
    if (args.force) odoArgs.push('--force')
    const r = runOdo(dir, odoArgs, 120000)
    if (!r.ok) return toResult(r, 'odo init 失败', { dir })

    const project = await upsertProject({
      name: args.name,
      path: dir,
      suiteId: args.suiteId,
      domain: args.domain,
      modules: args.modules?.length ? args.modules : [args.name],
    })

    let imported: unknown = null
    if (args.suiteId) {
      imported = await importOntology({
        project,
        suiteId: args.suiteId,
        domain: args.domain,
        l1,
        l2,
        force: args.force,
      })
      await touchProject(project.id, { domain: (imported as { domain: string }).domain })
    }

    return toResult(r, `工程 ${project.name} 初始化完成${args.suiteId ? '，并已导入本体七模型' : ''}`, {
      project,
      imported,
    })
  },
})

// ─────────────── 2. 工程状态 ───────────────

export const projectStatusTool = defineTool({
  name: 'jeesite-project-status',
  description: '查看 JeeSite 工程状态：Python 环境、七模型文件完整度、已生成 DDL/Entity/关系图数量、各域阶段。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
  },
  output: OUTPUT,
  async execute(args) {
    try {
      const project = await resolveProject(args.projectId)
      const status = await buildStatus(project)
      const missing = Object.entries(status.modelFiles).filter(([, ok]) => !ok).map(([f]) => f)
      return {
        success: true,
        message: `工程 ${project.name}：${status.domains.length} 个域，DDL ${status.generated.ddl.length} 个，Entity ${status.generated.entity.length} 个，缺模型 ${missing.length} 个`,
        exitCode: 0, command: '', stdout: '', stderr: '', durationMs: 0,
        data: JSON.stringify(status),
      }
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

// ─────────────── 3. 结构校验 ───────────────

export const modelValidateTool = defineTool({
  name: 'jeesite-model-validate',
  description: '对工程的七模型 YAML 执行 JSON Schema 结构校验（M1/M2/M3/M5/M6/M7/MU）。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
    domain: { type: 'string', description: '只校验指定域；缺省校验全部域' },
  },
  output: OUTPUT,
  async execute(args) {
    const err = ensurePython()
    if (err) return fail(err)
    try {
      const project = await resolveProject(args.projectId)
      const odoArgs = ['validate']
      if (args.domain) odoArgs.push('--domain', args.domain)
      const r = runOdo(project.path, odoArgs, 120000)
      return toResult(r, r.ok ? '结构校验通过' : '结构校验未通过，请查看 stdout')
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

// ─────────────── 4. 一致性门禁 ───────────────

export const gateCheckTool = defineTool({
  name: 'jeesite-gate-check',
  description: '执行一致性门禁：基线、跨模型引用一致性、语义约束、PRD 覆盖；可附加 CQ 能力问题验证。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
    domain: { type: 'string', description: '只检查指定域' },
    cq: { type: 'boolean', description: '同时执行 docs/test/cq-{域}.yaml 的 CQ 验证' },
  },
  output: OUTPUT,
  async execute(args) {
    const err = ensurePython()
    if (err) return fail(err)
    try {
      const project = await resolveProject(args.projectId)
      const odoArgs = ['check']
      if (args.domain) odoArgs.push('--domain', args.domain)
      if (args.cq) odoArgs.push('--cq')
      const r = runOdo(project.path, odoArgs, 240000)
      return toResult(r, r.ok ? '一致性门禁通过' : '门禁未通过，请按 stdout 修复')
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

// ─────────────── 5. 代码生成 ───────────────

export const generateTool = defineTool({
  name: 'jeesite-generate',
  description: '生成 JeeSite 资产：ddl（建表 SQL）、entity（Java 实体）、menu（菜单权限 SQL）、graph（七模型关系图）或 all（按序全部生成）。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
    what: { type: 'string', required: true, enum: ['ddl', 'entity', 'menu', 'graph', 'all'], description: '生成目标' },
    domain: { type: 'string', description: '只生成指定域' },
    force: { type: 'boolean', description: '覆盖已生成文件' },
  },
  output: OUTPUT,
  async execute(args) {
    const err = ensurePython()
    if (err) return fail(err)
    try {
      const project = await resolveProject(args.projectId)
      const odoArgs = ['gen', args.what]
      if (args.domain) odoArgs.push('--domain', args.domain)
      if (args.force) odoArgs.push('--force')
      const r = runOdo(project.path, odoArgs, 300000)
      return toResult(r, r.ok ? `生成 ${args.what} 完成` : `生成 ${args.what} 失败`)
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

// ─────────────── 6. 环境诊断 ───────────────

export const doctorTool = defineTool({
  name: 'jeesite-doctor',
  description: '诊断工程：文档引用漂移、跨仓死链、PRD 骨架、EARS 句式与分支约定。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
    strict: { type: 'boolean', description: '分支不符合约定也判失败' },
  },
  output: OUTPUT,
  async execute(args) {
    const err = ensurePython()
    if (err) return fail(err)
    try {
      const project = await resolveProject(args.projectId)
      const odoArgs = ['doctor']
      if (args.strict) odoArgs.push('--strict')
      const r = runOdo(project.path, odoArgs, 180000)
      return toResult(r, r.ok ? '体检通过' : '体检发现问题，请查看 stdout')
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

// ─────────────── 7. 本体导入 ───────────────

export const importOntologyTool = defineTool({
  name: 'jeesite-import-ontology',
  description: '把 dsh-ontology 的套件（实体/关系/流程画板）导入为工程 docs/ontology 下的七模型 YAML 草稿。',
  parameters: {
    projectId: { type: 'string', description: '工程 ID；仅有一个工程时可省略' },
    suiteId: { type: 'string', description: '本体套件 ID；缺省使用工程绑定的套件' },
    domain: { type: 'string', description: '目标域标识；缺省取套件域名' },
    force: { type: 'boolean', description: '覆盖已存在的模型文件' },
  },
  output: OUTPUT,
  async execute(args) {
    try {
      const project = await resolveProject(args.projectId)
      const suiteId = args.suiteId || project.suiteId
      if (!suiteId) throw new Error('未指定 suiteId，且工程未绑定套件')
      const result = await importOntology({
        project,
        suiteId,
        domain: args.domain || project.domain,
        force: args.force,
      })
      await touchProject(project.id, { suiteId, domain: result.domain })
      return {
        success: true,
        message: `已导入 ${result.written.length} 个模型文件（${result.aggregates} 个聚合，前缀 ${result.prefix}）`,
        exitCode: 0, command: '', stdout: '', stderr: '', durationMs: 0,
        data: JSON.stringify(result),
      }
    } catch (e) {
      return fail(e instanceof Error ? e.message : String(e))
    }
  },
})

export const JEESITE_TOOLS = [
  projectInitTool,
  projectStatusTool,
  modelValidateTool,
  gateCheckTool,
  generateTool,
  doctorTool,
  importOntologyTool,
]

/** 供面板复用的动作执行（与工具保持同一实现） */
export async function runProjectAction(projectId: string, action: string, opts: {
  domain?: string; cq?: boolean; what?: string; force?: boolean; strict?: boolean
}): Promise<OdoResult> {
  const project = await resolveProject(projectId)
  const map: Record<string, string[]> = {
    validate: ['validate'],
    check: ['check'],
    doctor: ['doctor'],
    gen: ['gen', opts.what || 'all'],
    status: ['status'],
  }
  const base = map[action]
  if (!base) throw new Error(`未知动作 ${action}`)
  if (opts.domain && action !== 'status') base.push('--domain', opts.domain)
  if (action === 'check' && opts.cq) base.push('--cq')
  if (action === 'gen' && opts.force) base.push('--force')
  if (action === 'doctor' && opts.strict) base.push('--strict')
  return runOdo(project.path, base, 300000)
}

export function projectDirExists(path: string): boolean {
  return existsSync(path)
}
