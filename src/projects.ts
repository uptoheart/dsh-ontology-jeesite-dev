import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { getStorageRoot } from 'dsh-ontology/engine'
import type { JeeSiteProject } from './types.js'

/** 多工程注册表：一个插件实例管理 N 个 JeeSite 工程，工程之间互不影响 */

async function registryFile(): Promise<string> {
  const root = await getStorageRoot()
  const dir = join(root, 'jeesite-dev')
  await mkdir(dir, { recursive: true })
  return join(dir, 'projects.json')
}

export async function listProjects(): Promise<JeeSiteProject[]> {
  try {
    const raw = await readFile(await registryFile(), 'utf-8')
    const data = JSON.parse(raw) as { projects?: JeeSiteProject[] }
    return Array.isArray(data.projects) ? data.projects : []
  } catch {
    return []
  }
}

async function persist(projects: JeeSiteProject[]): Promise<void> {
  const file = await registryFile()
  await writeFile(file, JSON.stringify({ projects }, null, 2), 'utf-8')
}

export function newProjectId(name: string, existing: JeeSiteProject[]): string {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'project'
  if (!existing.some(p => p.id === base)) return base
  let i = 2
  while (existing.some(p => p.id === `${base}-${i}`)) i++
  return `${base}-${i}`
}

export async function getProject(id: string): Promise<JeeSiteProject | null> {
  const all = await listProjects()
  return all.find(p => p.id === id) ?? null
}

export async function upsertProject(input: {
  id?: string
  name: string
  path: string
  suiteId?: string
  domain?: string
  modules?: string[]
  jeesiteTarget?: string
}): Promise<JeeSiteProject> {
  const all = await listProjects()
  const now = Date.now()
  const existing = input.id ? all.find(p => p.id === input.id) : all.find(p => p.path === input.path)
  if (existing) {
    Object.assign(existing, {
      name: input.name || existing.name,
      path: input.path || existing.path,
      suiteId: input.suiteId ?? existing.suiteId,
      domain: input.domain ?? existing.domain,
      modules: input.modules ?? existing.modules,
      jeesiteTarget: input.jeesiteTarget ?? existing.jeesiteTarget,
      updatedAt: now,
    })
    await persist(all)
    return existing
  }
  const project: JeeSiteProject = {
    id: newProjectId(input.name, all),
    name: input.name,
    path: input.path,
    suiteId: input.suiteId,
    domain: input.domain,
    modules: input.modules ?? [],
    jeesiteTarget: input.jeesiteTarget,
    createdAt: now,
    updatedAt: now,
  }
  all.push(project)
  await persist(all)
  return project
}

export async function removeProject(id: string): Promise<boolean> {
  const all = await listProjects()
  const next = all.filter(p => p.id !== id)
  if (next.length === all.length) return false
  await persist(next)
  return true
}

export async function touchProject(id: string, patch: Partial<JeeSiteProject>): Promise<JeeSiteProject | null> {
  const all = await listProjects()
  const p = all.find(x => x.id === id)
  if (!p) return null
  Object.assign(p, patch, { updatedAt: Date.now() })
  await persist(all)
  return p
}
