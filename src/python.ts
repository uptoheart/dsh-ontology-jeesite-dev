import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { OdoResult, PythonInfo } from './types.js'

const __dirname = dirname(fileURLToPath(import.meta.url))

/** 插件自带的 odo 引擎目录（dist/../python） */
export function pythonHome(): string {
  return resolve(__dirname, '..', 'python')
}

interface Candidate { cmd: string; args: string[] }

function candidates(): Candidate[] {
  const list: Candidate[] = []
  const env = process.env.DSH_PYTHON?.trim()
  if (env) list.push({ cmd: env, args: [] })
  if (process.platform === 'win32') {
    list.push({ cmd: 'python', args: [] }, { cmd: 'py', args: ['-3'] }, { cmd: 'python3', args: [] })
  } else {
    list.push({ cmd: 'python3', args: [] }, { cmd: 'python', args: [] })
  }
  return list
}

let cached: PythonInfo | null = null

function runVersion(c: Candidate): string | null {
  const r = spawnSync(c.cmd, [...c.args, '--version'], { encoding: 'utf-8', timeout: 8000 })
  if (r.error || r.status !== 0) return null
  const text = `${r.stdout ?? ''}${r.stderr ?? ''}`.trim()
  const m = text.match(/(\d+)\.(\d+)\.(\d+)/)
  return m ? m[0] : null
}

function runDeps(c: Candidate): string[] {
  const code = 'import importlib.util as u;print("|".join(k for k in ("yaml","jsonschema") if u.find_spec(k) is None))'
  const r = spawnSync(c.cmd, [...c.args, '-c', code], { encoding: 'utf-8', timeout: 10000 })
  if (r.error || r.status !== 0) return ['yaml', 'jsonschema']
  const missing = (r.stdout ?? '').trim()
  return missing ? missing.split('|').filter(Boolean) : []
}

/** 探测 Python 3.8+ 与 PyYAML / jsonschema；结果缓存，force 可重新探测 */
export function detectPython(force = false): PythonInfo {
  if (cached && !force) return cached

  for (const c of candidates()) {
    const version = runVersion(c)
    if (!version) continue
    const major = Number(version.split('.')[0])
    const minor = Number(version.split('.')[1] ?? 0)
    const missing = runDeps(c)
    const versionOk = major > 3 || (major === 3 && minor >= 8)
    const ready = versionOk && missing.length === 0
    const command = [c.cmd, ...c.args].join(' ')
    cached = {
      available: true,
      command,
      version,
      ready,
      missing,
      message: !versionOk
        ? `Python ${version} 过低，需要 3.8+`
        : missing.length
          ? `缺少依赖：${missing.join(', ')}，请执行 ${command} -m pip install ${missing.join(' ')}`
          : `Python ${version} 就绪（${command}）`,
    }
    return cached
  }

  cached = {
    available: false,
    command: '',
    version: '',
    ready: false,
    missing: ['python'],
    message: '未找到可用的 Python 3.8+；请安装 Python 或设置环境变量 DSH_PYTHON 指向解释器',
  }
  return cached
}

export function pythonEnv(): NodeJS.ProcessEnv {
  const home = pythonHome()
  const prev = process.env.PYTHONPATH
  return {
    ...process.env,
    PYTHONPATH: prev ? `${home}${process.platform === 'win32' ? ';' : ':'}${prev}` : home,
    PYTHONIOENCODING: 'utf-8',
    PYTHONUTF8: '1',
  }
}

function tail(text: string, maxLines = 200): string {
  const lines = text.split(/\r?\n/)
  return lines.slice(Math.max(0, lines.length - maxLines)).join('\n')
}

/** 在工程目录执行 `python -m odo.cli <args>`；不阻塞事件循环之外的 IO */
export function runOdo(cwd: string, args: string[], timeoutMs = 180000): OdoResult {
  const info = detectPython()
  const startedAt = Date.now()
  if (!info.available) {
    return {
      ok: false, exitCode: -1, command: `odo ${args.join(' ')}`, cwd,
      durationMs: 0, stdout: '', stderr: info.message,
    }
  }
  const c = info.command.split(' ')
  const cmd = c[0]
  const prefix = c.slice(1)
  const r = spawnSync(cmd, [...prefix, '-m', 'odo.cli', ...args], {
    cwd,
    env: pythonEnv(),
    encoding: 'utf-8',
    timeout: timeoutMs,
    maxBuffer: 16 * 1024 * 1024,
  })
  const durationMs = Date.now() - startedAt
  if (r.error && (r.error as NodeJS.ErrnoException).code === 'ETIMEDOUT') {
    return {
      ok: false, exitCode: -1, command: `odo ${args.join(' ')}`, cwd, durationMs,
      stdout: tail(r.stdout ?? ''), stderr: `执行超时（>${Math.round(timeoutMs / 1000)}s）`,
    }
  }
  const exitCode = r.status ?? -1
  return {
    ok: exitCode === 0,
    exitCode,
    command: `odo ${args.join(' ')}`,
    cwd,
    durationMs,
    stdout: tail(r.stdout ?? ''),
    stderr: tail(r.stderr ?? ''),
  }
}

/** 校验插件内置 odo 是否完整（升级/打包后自检） */
export function odoBundleOk(): boolean {
  return existsSync(resolve(pythonHome(), 'odo', 'cli.py'))
}
