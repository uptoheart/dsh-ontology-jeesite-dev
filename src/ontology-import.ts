import { mkdir, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { loadSuite, listFlowchartsForSuite, type SuiteData, type OntologyEntity, type FlowchartData } from 'dsh-ontology/engine'
import type { JeeSiteProject } from './types.js'

/**
 * 本体 → 七模型：把 dsh-ontology 的套件实体/流程落成 odo 可校验的
 * M1 对象 / M2 行为 / M3 规则 / M5 主体 / M6 流程 / M7 报表 / MU UI 七份 YAML。
 *
 * 生成策略保守：只产出能通过 JSON Schema 结构校验的最小骨架，
 * 业务细节由 FDE 在 M1/M3 上继续补全。
 */

type Json = string | number | boolean | null | Json[] | { [key: string]: Json }

const INDENT = '  '

function yamlScalar(v: string | number | boolean | null): string {
  if (v === null) return 'null'
  if (typeof v === 'boolean' || typeof v === 'number') return String(v)
  if (v === '') return '""'
  if (/^[\w./-]+$/.test(v) && !/^(true|false|null|yes|no|on|off|\d)/i.test(v)) return v
  return `"${v.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`
}

/** 极简 YAML 序列化：仅覆盖模型文件用到的对象/数组/标量 */
export function toYaml(value: Json, depth = 0): string {
  const pad = INDENT.repeat(depth)
  if (Array.isArray(value)) {
    if (value.length === 0) return '[]'
    return value.map(item => {
      if (item !== null && typeof item === 'object' && !Array.isArray(item)) {
        const body = toYaml(item as Json, depth + 1)
        return `${pad}- ${body.trimStart()}`
      }
      return `${pad}- ${yamlScalar(item as string | number | boolean | null)}`
    }).join('\n')
  }
  if (value !== null && typeof value === 'object') {
    const entries = Object.entries(value)
    if (entries.length === 0) return '{}'
    return entries.map(([k, v]) => {
      if (Array.isArray(v)) {
        if (v.length === 0) return `${pad}${k}: []`
        return `${pad}${k}:\n${toYaml(v as Json, depth + 1)}`
      }
      if (v !== null && typeof v === 'object') {
        return `${pad}${k}:\n${toYaml(v as Json, depth + 1)}`
      }
      return `${pad}${k}: ${yamlScalar(v as string | number | boolean | null)}`
    }).join('\n')
  }
  return `${pad}${yamlScalar(value as string | number | boolean | null)}`
}

function pascal(raw: string): string {
  const parts = String(raw).replace(/[^A-Za-z0-9\u4e00-\u9fa5]+/g, ' ').trim().split(/\s+/).filter(Boolean)
  const ascii = parts.map(p => /^[A-Za-z0-9]+$/.test(p) ? p : '').filter(Boolean)
  const base = (ascii.length ? ascii : ['Biz']).map(p => p[0].toUpperCase() + p.slice(1)).join('')
  return /^[A-Z]/.test(base) ? base : `Biz${base}`
}

function camel(raw: string, fallback: string): string {
  const p = pascal(raw)
  const v = p[0].toLowerCase() + p.slice(1)
  return /^[a-z][A-Za-z0-9]*$/.test(v) ? v : fallback
}

function snake(raw: string): string {
  return pascal(raw)
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .toLowerCase()
    .replace(/[^a-z0-9_]/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_|_$/g, '') || 'biz'
}

function safeDomain(raw: string): string {
  const d = String(raw).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
  return d || 'domain'
}

interface AggregateSeed {
  alias: string
  table: string
  label: string
  attributeNames: Array<{ name: string; label: string }>
}

function pickAggregates(suite: SuiteData, domain: string): AggregateSeed[] {
  const entities: OntologyEntity[] = (suite.entities ?? []).filter(e => {
    const kind = String(e.kind ?? '').toUpperCase()
    return !['RELATION', 'ROLE', 'ACTOR', 'METRIC'].includes(kind)
  })
  const seen = new Set<string>()
  const seeds: AggregateSeed[] = []
  for (const e of entities) {
    const alias = pascal(e.name || e.rawId || 'Entity')
    if (seen.has(alias)) continue
    seen.add(alias)
    const attrs = Object.keys(e.properties ?? {})
      .filter(k => /^[a-z][A-Za-z0-9]*$/.test(k))
      .slice(0, 6)
      .map(k => ({ name: k, label: k }))
    seeds.push({
      alias,
      table: `${domain}_${snake(alias)}`,
      label: e.name || alias,
      attributeNames: attrs,
    })
    if (seeds.length >= 12) break
  }
  if (seeds.length === 0) {
    seeds.push({ alias: 'BizMain', table: `${domain}_main`, label: '业务主表', attributeNames: [] })
  }
  return seeds
}

export interface ImportOntologyInput {
  project: JeeSiteProject
  suiteId: string
  domain?: string
  l1?: string
  l2?: string
  force?: boolean
}

export interface ImportOntologyResult {
  written: string[]
  skipped: string[]
  domain: string
  prefix: string
  aggregates: number
}

export async function importOntology(input: ImportOntologyInput): Promise<ImportOntologyResult> {
  const suite = await loadSuite(input.suiteId)
  if (!suite) throw new Error(`本体套件 ${input.suiteId} 不存在`)

  const metaDomain = String(suite.meta?.domain ?? '')
  const rawDomain = input.domain || (/[a-z0-9]/i.test(metaDomain) ? metaDomain : '')
  const domain = safeDomain(rawDomain || suite.meta?.appId || suite.meta?.suiteId || 'domain').replace(/-/g, '')
  const l1 = safeDomain(input.l1 || 'app').split('-')[0] || 'app'
  const l2 = safeDomain(input.l2 || domain).split('-')[0] || 'biz'
  const prefix = `${l1}_${l2}`

  const suiteDomain = suite.meta?.domain || domain
  const seeds = pickAggregates(suite, domain)
  const flows = await listFlowchartsForSuite(input.suiteId).catch(() => [] as FlowchartData[])
  const ontDir = join(input.project.path, 'docs', 'ontology')
  await mkdir(ontDir, { recursive: true })

  const files: Record<string, unknown> = {}

  files[`m1-${domain}-object-model.yaml`] = {
    model_type: 'OBJECT',
    version: '2.1',
    domain: suiteDomain,
    domain_prefix: prefix,
    dictionaries: [],
    aggregates: seeds.map((s, i) => ({
      id: `AGG-${s.alias.toUpperCase()}-${String(i + 1).padStart(3, '0')}`,
      name: s.label,
      alias: s.alias,
      tableName: s.table,
      aggregateType: 'AGGREGATE_ROOT',
      lifecycle: ['启用', '停用'],
      attributes: [
        { name: 'code', label: '编码', type: 'String', required: true, unique: true, maxLength: 64 },
        { name: 'name', label: '名称', type: 'String', required: true, maxLength: 128 },
        ...s.attributeNames
          .filter(a => a.name !== 'code' && a.name !== 'name')
          .map(a => ({ name: a.name, label: a.label, type: 'String', maxLength: 255 })),
        { name: 'status', label: '状态', type: 'Enum', required: true },
      ],
      entities: [],
    })),
  }

  files[`m2-${domain}-behavior-model.yaml`] = {
    model_type: 'BEHAVIOR',
    version: '1.0',
    domain: suiteDomain,
    behaviors: seeds.flatMap(s => [
      {
        id: `${s.alias}_Save`,
        name: `保存${s.label}`,
        ownerEntity: `AGG-${s.alias.toUpperCase()}-001`,
        behaviorType: 'COMMAND',
        triggerType: 'USER_ACTION',
        preconditions: [],
        postconditions: [],
        appliedRules: [`RULE-${s.alias.toUpperCase()}-NAME-REQUIRED`],
        requiredPermissions: [`${l2}:${s.alias}:edit`],
        syncTriggers: [],
      },
      {
        id: `${s.alias}_Query`,
        name: `查询${s.label}`,
        ownerEntity: `AGG-${s.alias.toUpperCase()}-001`,
        behaviorType: 'QUERY',
        triggerType: 'USER_ACTION',
        queryReportRef: `REP-${s.alias.toUpperCase()}-LIST`,
        preconditions: [],
        postconditions: [],
        appliedRules: [],
        requiredPermissions: [`${l2}:${s.alias}:view`],
        syncTriggers: [],
      },
    ]),
  }

  files[`m3-${domain}-rule-model.yaml`] = {
    model_type: 'RULE',
    version: '1.0',
    domain: suiteDomain,
    rules: seeds.map(s => ({
      id: `RULE-${s.alias.toUpperCase()}-NAME-REQUIRED`,
      name: `${s.label}名称必填`,
      ruleType: 'VALIDATION',
      description: `${s.label}的 name 不得为空`,
      inputParams: [{ name: 'name', type: 'String' }],
      outputType: 'Boolean',
      expression: 'name != null && name.length() > 0',
      reusedBy: [`${s.alias}_Save`],
      version: '1.0',
    })),
  }

  files[`m5-${domain}-actor-model.yaml`] = {
    model_type: 'ACTOR',
    version: '1.0',
    domain: suiteDomain,
    roles: [
      {
        roleId: 'ROLE-ADMIN',
        name: '业务管理员',
        roleType: 'INTERNAL',
        permissions: seeds.flatMap(s => [
          `${l2}:${s.alias}:view`,
          `${l2}:${s.alias}:edit`,
        ]),
      },
      {
        roleId: 'ROLE-OPERATOR',
        name: '业务操作员',
        roleType: 'INTERNAL',
        permissions: seeds.map(s => `${l2}:${s.alias}:view`),
      },
    ],
  }

  const flowDefs = flows.slice(0, 8).map((f, i) => ({
    id: f.id || `FLOW-${i + 1}`,
    name: f.name || `流程${i + 1}`,
    flowType: 'APPROVAL',
    description: `来源：DSH-Ontology 流程画板（${f.nodes?.length ?? 0} 节点 / ${f.edges?.length ?? 0} 连线）`,
    businessObjectRefs: seeds.slice(0, 3).map(s => `AGG-${s.alias.toUpperCase()}-001`),
    roleRefs: ['ROLE-ADMIN', 'ROLE-OPERATOR'],
    preconditions: [],
    postconditions: [],
    activities: (f.nodes ?? []).slice(0, 20).map((n, j) => ({
      id: `ACT-${i + 1}-${j + 1}`,
      name: n.label || n.id,
      activityType: 'TASK',
    })),
  }))

  files[`m6-${domain}-flow-model.yaml`] = {
    model_type: 'FLOW',
    version: '1.0',
    domain: suiteDomain,
    flows: flowDefs.length ? flowDefs : [{
      id: 'FLOW-MAIN-APPROVAL',
      name: `${suiteDomain}主流程审批`,
      flowType: 'APPROVAL',
      description: '由本体套件自动生成的主流程骨架',
      businessObjectRefs: [`AGG-${seeds[0].alias.toUpperCase()}-001`],
      roleRefs: ['ROLE-ADMIN'],
      preconditions: [],
      postconditions: [],
      activities: [],
    }],
  }

  files[`m7-${domain}-report-model.yaml`] = {
    model_type: 'REPORT',
    version: '1.0',
    domain: suiteDomain,
    query_reports: seeds.map(s => ({
      id: `REP-${s.alias.toUpperCase()}-LIST`,
      name: `${s.label}列表`,
      alias: `${s.alias}List`,
      objectType: 'LIST_QUERY',
      description: `${s.label}分页查询`,
      behaviorRef: `${s.alias}_Query`,
      sourceObjects: [`AGG-${s.alias.toUpperCase()}-001`],
      parameters: [],
      resultColumns: [],
      filters: [],
    })),
  }

  files[`mu-${domain}-ui-model.yaml`] = {
    model_type: 'UI',
    version: '1.0',
    domain: suiteDomain,
    application: {
      menuRoot: {
        menuCode: `${l2}_root`,
        menuName: `${suiteDomain}管理`,
        parentCode: '0',
        menuHref: `/${domain}`,
        menuIcon: 'list',
        treeSort: 1,
        isShow: '1',
      },
      menus: seeds.map((s, i) => ({
        menuCode: `${prefix}_${s.table}`,
        menuName: s.label,
        parentCode: '0',
        menuType: '1',
        menuHref: `/${domain}/${s.table}`,
        component: `${domain}/${s.alias}`,
        permission: `${l2}:${s.alias}:view`,
        treeSort: (i + 1) * 10,
        isShow: '1',
        status: '0',
      })),
    },
    screens: seeds.map(s => ({
      screenId: `${domain}-${s.table}-list`,
      name: `${s.label}管理`,
      screenType: 'LIST',
      layout: 'standard',
      menuBinding: 'MENU',
      boundMenuRef: `${prefix}_${s.table}`,
      elements: [],
      actionPoints: [
        { id: `${s.alias}-save`, label: '保存', behaviorRef: `${s.alias}_Save` },
        { id: `${s.alias}-query`, label: '查询', behaviorRef: `${s.alias}_Query` },
      ],
    })),
  }

  const written: string[] = []
  const skipped: string[] = []
  for (const [name, data] of Object.entries(files)) {
    const dest = join(ontDir, name)
    if (existsSync(dest) && !input.force) { skipped.push(name); continue }
    await writeFile(dest, toYaml(data as Json) + '\n', 'utf-8')
    written.push(name)
  }

  return { written, skipped, domain, prefix, aggregates: seeds.length }
}
