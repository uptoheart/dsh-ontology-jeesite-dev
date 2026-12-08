<#
  一键卸载脚本（双击 uninstall.cmd 即可）
  1. 从 profile 的 dsh.profile.bundles 移除，使 dsh 启动时不再加载
  2. 从 profile 中卸载插件包（保留插件源码与业务数据）
  卸载底座前会检查是否仍有依赖它的插件，可用 -Force 强制卸载。
#>
[CmdletBinding()]
param(
  [string]$Profile = 'web',
  [switch]$Force
)

$ErrorActionPreference = 'Stop'

function Write-Step([string]$m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Fail([string]$m) { Write-Host "[错误] $m" -ForegroundColor Red; exit 1 }

$pluginDir = Split-Path -Parent $PSScriptRoot
$pkgPath = Join-Path $pluginDir 'package.json'
if (-not (Test-Path $pkgPath)) { Fail "未找到 package.json：$pluginDir" }
$pkg = Get-Content $pkgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$name = $pkg.name
$isBase = ($name -eq 'dsh-ontology')

$dshHome = if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE '.dsh' }
$profileDir = Join-Path $dshHome "profiles\$Profile"
$profilePkgPath = Join-Path $profileDir 'package.json'

$dshCmd = Get-Command dsh -ErrorAction SilentlyContinue
if (-not $dshCmd) { Fail "未找到 dsh 命令，请先安装 DeepSeek Harness 并将 dsh 加入 PATH" }
$dsh = $dshCmd.Source

function Get-ProfileJson {
  if (-not (Test-Path $profilePkgPath)) { Fail "profile 不存在：$profileDir" }
  return (Get-Content $profilePkgPath -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Save-ProfileJson($json) {
  $text = $json | ConvertTo-Json -Depth 40
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [System.IO.File]::WriteAllText($profilePkgPath, $text, $utf8)
}

$j = Get-ProfileJson
$bundles = @()
if ($j.dsh -and $j.dsh.profile -and $j.dsh.profile.bundles) { $bundles = @($j.dsh.profile.bundles) }

if ($isBase -and -not $Force) {
  $dependents = @('dsh-ontology-fde', 'dsh-ontology-safety', 'dsh-ontology-jeesite-dev') |
    Where-Object { $bundles -contains $_ }
  if ($dependents.Count -gt 0) {
    Fail ("仍启用的依赖插件：" + ($dependents -join '、') + "。请先卸载它们，或加 -Force 强制卸载底座")
  }
}

if ($bundles -contains $name) {
  $j.dsh.profile.bundles = @($bundles | Where-Object { $_ -ne $name })
  Save-ProfileJson $j
  Write-Step "已从 profile bundles 移除：$name"
} else {
  Write-Step "$name 不在 bundles 中，跳过移除"
}

$depExists = $false
if ($j.dependencies) { $depExists = ($j.dependencies.PSObject.Properties.Name -contains $name) }
if ($depExists) {
  Write-Step "从 profile '$Profile' 卸载 $name"
  & $dsh plugin --profile $Profile remove $name
  if ($LASTEXITCODE -ne 0) { Write-Host "[警告] dsh plugin remove 返回非零退出码，请检查 profile 依赖" -ForegroundColor Yellow }
} else {
  Write-Step "$name 未在 profile 依赖中，跳过包卸载"
}

# pnpm 有时会留下指向插件的 junction/symlink，这里只删除链接本身，不触碰插件源码
$linkDir = Join-Path $profileDir "node_modules\$name"
if (Test-Path $linkDir) {
  $item = Get-Item $linkDir -Force
  if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
    try {
      [System.IO.Directory]::Delete($linkDir, $false)
      Write-Step "已清理残留链接：node_modules\$name"
    } catch {
      Write-Host "[提示] 残留链接未能自动清理：$linkDir" -ForegroundColor Yellow
    }
  }
}

Write-Host ""
Write-Host "卸载完成。重启 dsh 后不再加载该插件；源码与业务数据未删除。" -ForegroundColor Green
Write-Host ""
