import type { Context } from '@deepseek-ai/cordis'

/**
 * JeeSite 开发面板：侧边栏入口 + 主区 iframe（默认 17360，占用时顺延）。
 */

const PLUGIN_ID = 'dsh-ontology-jeesite-dev'
const PANEL_ID = 'dsh-ontology-jeesite-dev'
const LABEL = 'JeeSite 开发'
const ACTIVE = 'data-dsh-jeesite-active'
const EVENT = 'dsh-panel-activate'
const PORT = 17360
const TRIES = 10

const CSS = `
[data-dsh-jeesite-entry] { display:flex!important; align-items:center!important; gap:8px!important;
  width:calc(100% - 8px)!important; margin:2px 4px!important; padding:6px 10px!important;
  border:none!important; border-radius:8px!important; background:transparent!important;
  color:var(--dsw-text-secondary,inherit)!important; font:inherit!important; font-size:13px!important;
  text-align:left!important; cursor:pointer!important; }
[data-dsh-jeesite-entry]:hover { background:var(--dsw-hover,rgba(128,128,128,.12))!important; }
[data-dsh-jeesite-entry][data-active="true"] { background:var(--dsw-active,rgba(128,128,128,.18))!important; font-weight:500!important; }
[data-dsh-jeesite-entry] svg { flex:none!important; display:block!important; }
[data-sidebar-collapsed] [data-dsh-jeesite-entry], [class*="_collapsed"] [data-dsh-jeesite-entry] {
  width:36px!important; height:36px!important; justify-content:center!important; padding:0!important; margin:0 0 12px!important; }
[data-sidebar-collapsed] [data-dsh-jeesite-entry] .js-label, [class*="_collapsed"] [data-dsh-jeesite-entry] .js-label { display:none!important; }
[data-dsh-jeesite-view] { display:none; }
html[data-dsh-jeesite-active] [data-dsh-jeesite-view] { display:flex; flex-direction:column; height:100%; overflow:hidden; }
html[data-dsh-jeesite-active] [data-pane="conversation"] > *:not([data-dsh-jeesite-view]),
html[data-dsh-jeesite-active] [class*="centerCol"] > *:not([data-dsh-jeesite-view]),
html[data-dsh-jeesite-active] .dshDesktopConversationSurface > *:not([data-dsh-jeesite-view]) { display:none!important; }
`

const ICON = '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.5 4.5L2 8l3.5 3.5"/><path d="M10.5 4.5L14 8l-3.5 3.5"/><path d="M9 3l-2 10"/></svg>'

async function discover(): Promise<string> {
  for (let i = 0; i < TRIES; i++) {
    const base = `http://127.0.0.1:${PORT + i}`
    try {
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), 1200)
      const res = await fetch(`${base}/api/identity`, { signal: ctrl.signal })
      clearTimeout(timer)
      if (!res.ok) continue
      const json = await res.json() as { data?: { name?: string } }
      if (json?.data?.name === PLUGIN_ID) return base
    } catch { /* 下一个端口 */ }
  }
  return ''
}

let url = ''
let wrap: HTMLDivElement | undefined
let iframe: HTMLIFrameElement | undefined
let opened = false

function host(): HTMLElement | undefined {
  return document.querySelector<HTMLElement>('[data-pane="conversation"], [class*="centerCol"], .dshDesktopConversationSurface') ?? undefined
}

function mount(): void {
  if (wrap?.isConnected) return
  const h = host()
  if (!h) return
  wrap = document.createElement('div')
  wrap.setAttribute('data-dsh-jeesite-view', '')
  wrap.style.cssText = 'display:flex;flex-direction:column;height:100%;flex:1;overflow:hidden'
  iframe = document.createElement('iframe')
  iframe.style.cssText = 'width:100%;height:100%;border:0;flex:1;display:block'
  iframe.title = LABEL
  if (url) iframe.src = url
  wrap.appendChild(iframe)
  h.appendChild(wrap)
}

function close(): void {
  document.documentElement.removeAttribute(ACTIVE)
  opened = false
  document.dispatchEvent(new CustomEvent(EVENT, { detail: '' }))
}

function open(): void {
  mount()
  document.documentElement.setAttribute(ACTIVE, '')
  opened = true
  if (iframe && url && iframe.src !== url) iframe.src = url
  document.dispatchEvent(new CustomEvent(EVENT, { detail: PLUGIN_ID }))
}

function entry(): HTMLButtonElement {
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.setAttribute('data-dsh-jeesite-entry', '')
  btn.innerHTML = `<span>${ICON}</span><span class="js-label">${LABEL}</span>`
  btn.title = LABEL
  btn.addEventListener('click', () => {
    if (opened) { close(); delete btn.dataset.active }
    else { open(); btn.dataset.active = 'true' }
  })
  return btn
}

function mountEntry(): () => void {
  const btn = entry()
  let placed = false

  const findColumn = (): HTMLElement | undefined => {
    const selectors = [
      '[data-pane="sidebar"] [class*="sidebarCol"] .dshDesktopUpstreamSidebar .dshDesktopSidebarSurface',
      '[data-pane="sidebar"]', '[class*="sidebarCol"]', '[class*="SidebarCol"]',
      '[class*="sideBar"]', '[class*="SideBar"]', '[class*="leftCol"]',
    ]
    for (const sel of selectors) {
      const el = document.querySelector<HTMLElement>(sel)
      if (el) return el
    }
    return undefined
  }

  const place = (): void => {
    if (document.body.contains(btn)) { placed = true; return }
    const col = findColumn()
    if (!col) return
    const row = col.querySelector('[class*="logoRow"], [class*="headerRow"], [class*="topRow"], [class*="actionBar"]')
    const root = row?.parentElement ?? col.firstElementChild ?? col
    if (!root) return
    const first = root.querySelector('button, [data-dsh-plugin]')
    if (first?.nextElementSibling) root.insertBefore(btn, first.nextElementSibling)
    else root.appendChild(btn)
    placed = true
  }

  place()
  const obs = new MutationObserver(() => { if (!placed || !document.body.contains(btn)) place() })
  obs.observe(document.body, { childList: true, subtree: true })
  const retry = setInterval(() => { if (!placed || !document.body.contains(btn)) place() }, 2000)
  return () => { clearInterval(retry); obs.disconnect(); btn.remove() }
}

function mountOfficial(ctx: Record<string, unknown>): (() => void) | undefined {
  const slots = (ctx['slots'] ?? (typeof ctx.get === 'function' ? (ctx.get as (n: string) => unknown)('slots') : undefined)) as
    | { inject: (k: string, cb: () => unknown) => () => void; register: (o: Record<string, unknown>, c: unknown) => () => void; spec: (k: string) => unknown }
    | undefined
  if (!slots || typeof slots.register !== 'function') return undefined
  const w = window as unknown as Record<string, unknown>
  const ce = ((w.__dshReact ?? w.React) as { createElement?: (...a: unknown[]) => unknown } | undefined)?.createElement
  if (!ce) return undefined
  try {
    if (slots.spec('main') === undefined || slots.spec('sidebar.panellist') === undefined) return undefined
  } catch { return undefined }

  const disposers: Array<() => void> = []
  try {
    disposers.push(slots.inject('main', () => slots.register(
      { name: 'main', key: PANEL_ID },
      () => ce('div', { 'data-dsh-jeesite-view': '', style: { display: 'flex', flexDirection: 'column', height: '100%' } },
        ce('iframe', { src: url, style: { width: '100%', height: '100%', border: 0, flex: 1 }, title: LABEL })),
    )))
    disposers.push(slots.inject('sidebar.panellist', () => slots.register(
      { name: 'sidebar.panellist', id: PANEL_ID, order: 50, label: () => LABEL },
      () => ce('span', { dangerouslySetInnerHTML: { __html: ICON } }),
    )))
  } catch {
    for (const d of disposers.splice(0)) d()
    return undefined
  }
  return () => { for (const d of disposers.splice(0)) d() }
}

let mounted = false

const PROBE_ROUNDS = 3
const PROBE_INTERVAL_MS = 350

export function apply(ctx: Context): void {
  if (typeof document === 'undefined' || mounted) return
  mounted = true

  void (async () => {
    url = await discover()
    if (!url) console.warn('[dsh-ontology-jeesite-dev] 未发现插件服务')

    const style = document.createElement('style')
    style.id = 'dsh-ontology-jeesite-dev-styles'
    style.textContent = CSS
    document.head.appendChild(style)

    const ctxRec = ctx as unknown as Record<string, unknown>

    // 先挂载 legacy 条目作为兜底
    let legacyDisposer: (() => void) | undefined = mountEntry()

    // 官方路径注册 + 升级探测
    let officialDisposer: (() => void) | undefined
    let officialActive = false

    const tryOfficial = (): boolean => {
      const d = mountOfficial(ctxRec)
      if (!d) return false
      officialDisposer = d
      officialActive = true
      if (legacyDisposer) { legacyDisposer(); legacyDisposer = undefined }
      console.info('[dsh-ontology-jeesite-dev] → legacy removed (official path active)')
      return true
    }

    if (tryOfficial()) console.info('[dsh-ontology-jeesite-dev] → using OFFICIAL path')
    else console.info('[dsh-ontology-jeesite-dev] → using LEGACY path (probing official...)')

    let round = 0
    const probe = setInterval(() => {
      if (officialActive) { clearInterval(probe); return }
      round++
      if (tryOfficial()) { clearInterval(probe); return }
      if (round >= PROBE_ROUNDS) clearInterval(probe)
    }, PROBE_INTERVAL_MS)

    const onOther = (ev: Event): void => {
      const detail = (ev as CustomEvent).detail
      if (detail === PLUGIN_ID || detail === '') return
      if (opened) close()
    }
    document.addEventListener(EVENT, onOther)

    const cleanup = (): void => {
      clearInterval(probe)
      officialDisposer?.()
      legacyDisposer?.()
      document.removeEventListener(EVENT, onOther)
      document.documentElement.removeAttribute(ACTIVE)
      mounted = false
    }
    const on = (ctx as unknown as { on?: (e: string, fn: () => void) => void }).on
    if (typeof on === 'function') on('dispose', cleanup)
  })().catch(err => {
    console.error('[dsh-ontology-jeesite-dev] init failed:', err)
    mounted = false
  })
}
