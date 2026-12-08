import type { IncomingMessage, ServerResponse } from 'node:http'
import { resolve, dirname } from 'node:path'
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import {
  createPluginServer, sendJson, readJsonBody,
  listImportedSuites,
  type RouteDef,
} from 'dsh-ontology/engine'
import { detectPython, odoBundleOk, runOdo } from './python.js'
import { listProjects, getProject, upsertProject, removeProject, touchProject } from './projects.js'
import { buildStatus } from './status.js'
import { importOntology } from './ontology-import.js'
import { runProjectAction } from './tools/defs.js'

const __dirname = dirname(fileURLToPath(import.meta.url))
type Query = Record<string, string>
type Params = Record<string, string>

const ok = (res: ServerResponse, data: unknown): void => sendJson(res, 200, { success: true, data })
const fail = (res: ServerResponse, code: number, message: string): void =>
  sendJson(res, code, { success: false, message })

const errText = (e: unknown): string => e instanceof Error ? e.message : String(e)

// ─────────────── 环境 ───────────────

async function apiEnv(_req: IncomingMessage, res: ServerResponse): Promise<void> {
  ok(res, { python: detectPython(), odoBundle: odoBundleOk() })
}

// ─────────────── 工程 ───────────────

async function apiListProjects(_req: IncomingMessage, res: ServerResponse): Promise<void> {
  ok(res, await listProjects())
}

async function apiCreateProject(req: IncomingMessage, res: ServerResponse): Promise<void> {
  let body: {
    name?: unknown; path?: unknown; suiteId?: unknown; domain?: unknown
    modules?: unknown; l1?: unknown; l2?: unknown; force?: unknown
  } = {}
  try { body = await readJsonBody(req) as typeof body } catch { fail(res, 400, 'invalid JSON'); return }
  const name = typeof body.name === 'string' ? body.name.trim() : ''
  const path = typeof body.path === 'string' ? body.path.trim() : ''
  if (!name || !path) { fail(res, 400, 'name 与 path 必填'); return }

  try {
    const project = await upsertProject({
      name,
      path: resolve(path),
      suiteId: typeof body.suiteId === 'string' ? body.suiteId : undefined,
      domain: typeof body.domain === 'string' ? body.domain : undefined,
      modules: Array.isArray(body.modules) ? body.modules.map(String) : [name],
    })
    await mkdir(project.path, { recursive: true })
    const py = detectPython()
    if (!py.available) {
      ok(res, { project, init: null, message: py.message })
      return
    }
    const l1 = typeof body.l1 === 'string' && body.l1 ? body.l1 : 'app'
    const l2 = typeof body.l2 === 'string' && body.l2 ? body.l2 : name.toLowerCase().replace(/[^a-z0-9]+/g, '') || 'biz'
    const args = ['init', project.path, '--l1', l1, '--l2', l2]
    if (body.force === true) args.push('--force')
    const init = runOdo(project.path, args, 120000)

    let imported: unknown = null
    if (project.suiteId) {
      imported = await importOntology({
        project, suiteId: project.suiteId, domain: project.domain, l1, l2, force: body.force === true,
      })
      await touchProject(project.id, { domain: (imported as { domain: string }).domain })
    }
    ok(res, { project, init, imported })
  } catch (e) {
    fail(res, 400, errText(e))
  }
}

async function apiDeleteProject(_req: IncomingMessage, res: ServerResponse, params: Params): Promise<void> {
  const done = await removeProject(params.p1)
  if (!done) { fail(res, 404, `project ${params.p1} not found`); return }
  ok(res, { deleted: params.p1 })
}

async function apiProjectStatus(_req: IncomingMessage, res: ServerResponse, params: Params): Promise<void> {
  try {
    const project = await getProject(params.p1)
    if (!project) { fail(res, 404, `project ${params.p1} not found`); return }
    ok(res, await buildStatus(project))
  } catch (e) {
    fail(res, 400, errText(e))
  }
}

// ─────────────── 动作 ───────────────

async function apiProjectAction(req: IncomingMessage, res: ServerResponse, params: Params): Promise<void> {
  let body: {
    action?: unknown; domain?: unknown; cq?: unknown; what?: unknown; force?: unknown; strict?: unknown
  } = {}
  try { body = await readJsonBody(req) as typeof body } catch { fail(res, 400, 'invalid JSON'); return }
  const action = typeof body.action === 'string' ? body.action : ''
  if (!action) { fail(res, 400, 'action required'); return }
  try {
    const result = await runProjectAction(params.p1, action, {
      domain: typeof body.domain === 'string' ? body.domain : undefined,
      cq: body.cq === true,
      what: typeof body.what === 'string' ? body.what : undefined,
      force: body.force === true,
      strict: body.strict === true,
    })
    ok(res, result)
  } catch (e) {
    fail(res, 400, errText(e))
  }
}

async function apiProjectImport(req: IncomingMessage, res: ServerResponse, params: Params): Promise<void> {
  let body: { suiteId?: unknown; domain?: unknown; force?: unknown } = {}
  try { body = await readJsonBody(req) as typeof body } catch { fail(res, 400, 'invalid JSON'); return }
  try {
    const project = await getProject(params.p1)
    if (!project) { fail(res, 404, `project ${params.p1} not found`); return }
    const suiteId = typeof body.suiteId === 'string' && body.suiteId ? body.suiteId : project.suiteId
    if (!suiteId) { fail(res, 400, '未指定 suiteId，且工程未绑定套件'); return }
    const result = await importOntology({
      project, suiteId,
      domain: typeof body.domain === 'string' ? body.domain : project.domain,
      force: body.force === true,
    })
    await touchProject(project.id, { suiteId, domain: result.domain })
    ok(res, result)
  } catch (e) {
    fail(res, 400, errText(e))
  }
}

// ─────────────── 套件（面板选择用） ───────────────

async function apiSuites(_req: IncomingMessage, res: ServerResponse, _p: Params, query: Query): Promise<void> {
  const all = await listImportedSuites(query.appId || undefined)
  ok(res, all.map(s => ({
    suiteId: s.suiteId, domain: s.domain, project: s.project,
    entityCount: s.entityCount, relationCount: s.relationCount,
  })))
}

const routes: RouteDef[] = [
  { method: 'GET', pattern: /^\/api\/jeesite\/env$/, handler: apiEnv },
  { method: 'GET', pattern: /^\/api\/jeesite\/suites$/, handler: apiSuites },
  { method: 'GET', pattern: /^\/api\/jeesite\/projects$/, handler: apiListProjects },
  { method: 'POST', pattern: /^\/api\/jeesite\/projects$/, handler: apiCreateProject },
  { method: 'DELETE', pattern: /^\/api\/jeesite\/projects\/([^/]+)$/, handler: apiDeleteProject },
  { method: 'GET', pattern: /^\/api\/jeesite\/projects\/([^/]+)\/status$/, handler: apiProjectStatus },
  { method: 'POST', pattern: /^\/api\/jeesite\/projects\/([^/]+)\/action$/, handler: apiProjectAction },
  { method: 'POST', pattern: /^\/api\/jeesite\/projects\/([^/]+)\/import$/, handler: apiProjectImport },
]

let dshCtx: Record<string, unknown> | null = null
export function setDshCtx(ctx: Record<string, unknown>): void { dshCtx = ctx }
export function getDshCtx(): Record<string, unknown> | null { return dshCtx }

export function startServer(port = 17360): Promise<{ url: string; close: () => Promise<void> }> {
  return createPluginServer({
    id: 'dsh-ontology-jeesite-dev',
    port,
    htmlPath: resolve(__dirname, 'ui.html'),
    routes,
  })
}
