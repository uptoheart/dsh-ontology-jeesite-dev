import { existsSync } from 'node:fs'
import { readdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { detectPython } from './python.js'
import type { JeeSiteProject, ProjectStatus } from './types.js'

const MODEL_SUFFIXES = [
  'm1-{d}-object-model.yaml',
  'm2-{d}-behavior-model.yaml',
  'm3-{d}-rule-model.yaml',
  'm5-{d}-actor-model.yaml',
  'm6-{d}-flow-model.yaml',
  'm7-{d}-report-model.yaml',
  'mu-{d}-ui-model.yaml',
]

async function safeReaddir(dir: string): Promise<string[]> {
  try { return await readdir(dir) } catch { return [] }
}

async function walkFiles(dir: string, exts: string[], limit = 5000): Promise<string[]> {
  const out: string[] = []
  const stack = [dir]
  while (stack.length && out.length < limit) {
    const cur = stack.pop() as string
    const entries = await safeReaddir(cur)
    for (const name of entries) {
      const full = join(cur, name)
      if (name.includes('.')) {
        if (exts.some(ext => name.endsWith(ext))) out.push(full)
      } else {
        stack.push(full)
      }
    }
  }
  return out
}

export async function buildStatus(project: JeeSiteProject): Promise<ProjectStatus> {
  const python = detectPython()
  const configFound = existsSync(join(project.path, 'ontology.config.yaml'))
  const ontDir = join(project.path, 'docs', 'ontology')
  const entries = await safeReaddir(ontDir)
  const domains = entries
    .filter(n => n.startsWith('m1-') && n.endsWith('-object-model.yaml'))
    .map(n => n.slice(3, -'-object-model.yaml'.length))

  const modelFiles: Record<string, boolean> = {}
  for (const d of domains) {
    for (const tpl of MODEL_SUFFIXES) modelFiles[tpl.replace('{d}', d)] = entries.includes(tpl.replace('{d}', d))
  }

  const ddlDir = join(project.path, 'code', 'db', 'mysql')
  const ddl = (await safeReaddir(ddlDir)).filter(n => n.endsWith('.sql')).map(n => join(ddlDir, n))
  const entityDir = join(project.path, 'code', 'backend', 'src', 'main', 'java')
  const entity = await walkFiles(entityDir, ['.java'])
  const graphDir = join(ontDir, 'graph')
  const graph = (await safeReaddir(graphDir)).filter(n => /\.(md|mmd|svg|json)$/.test(n)).map(n => join(graphDir, n))

  let stage: Record<string, string> = {}
  try {
    const raw = await readFile(join(project.path, '.ontology', 'state.json'), 'utf-8')
    const parsed = JSON.parse(raw) as { stages?: Record<string, string> }
    stage = parsed.stages ?? {}
  } catch { /* 未初始化 */ }

  return {
    project,
    python,
    configFound,
    domains,
    modelFiles,
    generated: {
      ddl,
      entity,
      menu: ddl.filter(f => /menu|permission/i.test(f)),
      graph,
    },
    stage,
  }
}
