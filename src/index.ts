import type { Context } from '@deepseek-ai/cordis'
import { startServer, setDshCtx } from './server.js'
import { JEESITE_TOOLS } from './tools/defs.js'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { appendFileSync } from 'node:fs'

const LOG_FILE = join(homedir(), '.dsh', 'dsh-ontology-jeesite-dev.log')

function debugLog(...parts: unknown[]): void {
  const msg = parts.map(p => typeof p === 'string' ? p : String(p)).join(' ')
  try { appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${msg}\n`) } catch { console.log(msg) }
}

export const name = 'dsh-ontology-jeesite-dev'
/** 依赖底座本体服务与 DSH 工具运行时 */
export const inject: string[] = ['dshOntology', 'tools']

export async function apply(ctx: Context) {
  setDshCtx(ctx as unknown as Record<string, unknown>)
  const svc = (ctx as unknown as { dshOntology?: { apiVersion?: number } }).dshOntology
  debugLog('dshOntology service:', svc ? `apiVersion=${svc.apiVersion}` : 'missing')

  const tools = (ctx as unknown as { tools?: { register: (t: unknown) => void } }).tools
  if (tools && typeof tools.register === 'function') {
    for (const tool of JEESITE_TOOLS) tools.register(tool)
    debugLog(`registered ${JEESITE_TOOLS.length} tools: ${JEESITE_TOOLS.map(t => t.name).join(', ')}`)
  } else {
    debugLog('WARN: ctx.tools unavailable; tools not registered')
  }

  try {
    const { url } = await startServer()
    debugLog(`JeeSite Dev UI server started: ${url}`)
  } catch (err) {
    debugLog('ERROR starting UI server:', err)
  }
}
