/**
 * 开发热构建：监听 src/ + python/ 下源码，改动后串行执行完整构建。
 * 构建产物更新后：
 *   - UI（dist/ui.html）改动 → 浏览器刷新即可，无需重启插件
 *   - 后端（dist/*.js）改动 → 需要重载插件（Ctrl+C 后重新 dsh web/desktop）
 *   - client.ts 改动          → 需要重载插件（同上）
 *   - python 改动             → 重载插件（opython 代码随插件一起被宿主加载）
 *
 * 用法：在本插件目录执行  pnpm dev
 */
import { spawn } from 'node:child_process'
import { watch } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = dirname(dirname(fileURLToPath(import.meta.url)))
let timer = null
let building = false
let pending = false

function build(reason) {
  if (building) { pending = true; return }
  building = true
  const started = Date.now()
  const child = spawn('pnpm', ['run', 'build'], { cwd: root, shell: true, stdio: 'inherit' })
  child.on('exit', (code) => {
    building = false
    const ms = Date.now() - started
    console.log(`[dev] build ${code === 0 ? 'ok' : 'failed(' + code + ')'} in ${ms}ms  ← ${reason}`)
    if (pending) { pending = false; build('queued change') }
  })
}

function schedule(reason) {
  clearTimeout(timer)
  timer = setTimeout(() => build(reason), 250)
}

build('initial')

watch(join(root, 'src'), { recursive: true }, (_event, filename) => {
  if (!filename) return
  const f = String(filename).replace(/\\/g, '/')
  if (f.includes('/datastorage/') || f.includes('/datasource/')) return
  if (!/\.(ts|js|css|html|json)$/.test(f)) return
  schedule(f)
})

watch(join(root, 'python'), { recursive: true }, (_event, filename) => {
  if (!filename) return
  const f = String(filename).replace(/\\/g, '/')
  if (f.includes('__pycache__')) return
  schedule('python/' + f)
})

console.log('[dev] watching src/ python/ — UI 改动刷新浏览器即可；后端/client/python 改动需重载 dsh')
