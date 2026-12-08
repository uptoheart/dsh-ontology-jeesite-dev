<#
  一键安装脚本（双击 install.cmd 即可）
  1. 编译插件（必要时先安装依赖）
  2. 将插件安装到指定 dsh profile（默认 web）
  3. 写入 profile 的 dsh.profile.bundles，使 dsh 启动时自动加载
  依赖 dsh-ontology 的插件会先安装并启用底座。
#>
[CmdletBinding()]
param(
  [string]$Profile = 'web',
  [switch]$SkipBuild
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
$baseDir = Join-Path (Split-Path -Parent $pluginDir) 'dsh-ontology'

$dshHome = if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE '.dsh' }
$profileDir = Join-Path $dshHome "profiles\$Profile"
$profilePkgPath = Join-Path $profileDir 'package.json'

$dshCmd = Get-Command dsh -ErrorAction SilentlyContinue
if (-not $dshCmd) { Fail "未找到 dsh 命令，请先安装 DeepSeek Harness 并将 dsh 加入 PATH" }
$dsh = $dshCmd.Source
$pnpmCmd = Get-Command pnpm -ErrorAction SilentlyContinue
if (-not $pnpmCmd) { Fail "未找到 pnpm 命令，请先安装 pnpm（或 corepack enable）" }

function Invoke-Pnpm([string]$dir, [string[]]$pkgArgs) {
  Push-Location $dir
  try {
    & pnpm @pkgArgs
    if ($LASTEXITCODE -ne 0) { throw "pnpm $($pkgArgs -join ' ') 失败（退出码 $LASTEXITCODE）" }
  }
  finally { Pop-Location }
}

function Build-Plugin([string]$dir, [string]$title) {
  Write-Step "编译 $title"
  if (-not (Test-Path (Join-Path $dir 'node_modules'))) { Invoke-Pnpm $dir @('install') }
  Invoke-Pnpm $dir @('run', 'build')
}

function Get-ProfileJson {
  if (-not (Test-Path $profilePkgPath)) { Fail "profile 不存在：$profileDir。请先执行一次 dsh --profile $Profile 初始化" }
  return (Get-Content $profilePkgPath -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Save-ProfileJson($json) {
  $text = $json | ConvertTo-Json -Depth 40
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [System.IO.File]::WriteAllText($profilePkgPath, $text, $utf8)
}

function Test-Installed([string]$pkgName) {
  if (-not (Test-Path $profilePkgPath)) { return $false }
  $j = Get-ProfileJson
  $hasDep = $false
  if ($j.dependencies) { $hasDep = ($j.dependencies.PSObject.Properties.Name -contains $pkgName) }
  $hasDir = Test-Path (Join-Path $profileDir "node_modules\$pkgName")
  return ($hasDep -and $hasDir)
}

function Install-Package([string]$targetDir, [string]$pkgName) {
  if (Test-Installed $pkgName) { Write-Step "$pkgName 已安装，跳过"; return }
  Write-Step "安装 $pkgName 到 profile '$Profile'"
  & $dsh plugin --profile $Profile add $targetDir
  if ($LASTEXITCODE -ne 0) { Fail "dsh plugin add 失败：$pkgName" }
}

function Ensure-Bundle([string]$pkgName, [bool]$dependent) {
  $j = Get-ProfileJson
  if (-not $j.dsh) { $j | Add-Member -NotePropertyName dsh -NotePropertyValue (New-Object psobject) -Force }
  if (-not $j.dsh.profile) { $j.dsh | Add-Member -NotePropertyName profile -NotePropertyValue (New-Object psobject) -Force }
  $existing = @()
  if ($j.dsh.profile.bundles) { $existing = @($j.dsh.profile.bundles) }
  $list = New-Object System.Collections.ArrayList
  foreach ($e in $existing) { [void]$list.Add([string]$e) }
  if ($list.Contains($pkgName)) { Write-Step "$pkgName 已在 bundles 中"; return }
  if ($dependent) {
    $idx = $list.IndexOf('dsh-ontology')
    if ($idx -lt 0) {
      [void]$list.Add('dsh-ontology')
      [void]$list.Add($pkgName)
    } else {
      $list.Insert($idx + 1, $pkgName)
    }
  } else {
    [void]$list.Add($pkgName)
  }
  $j.dsh.profile.bundles = @($list)
  Save-ProfileJson $j
  Write-Step "已写入 profile bundles：$pkgName"
}

Write-Host ""
Write-Host "插件：$name" -ForegroundColor White
Write-Host "Profile：$Profile（$profileDir）" -ForegroundColor DarkGray
Write-Host ""

if (-not $isBase) {
  if (-not (Test-Path (Join-Path $baseDir 'package.json'))) {
    Fail "未找到底座插件目录：$baseDir。请将 dsh-ontology 与本插件放在同一父目录下"
  }
  if (-not $SkipBuild) { Build-Plugin $baseDir 'dsh-ontology（底座）' }
  Install-Package $baseDir 'dsh-ontology'
  Ensure-Bundle 'dsh-ontology' $false
}

if (-not $SkipBuild) { Build-Plugin $pluginDir $name }
Install-Package $pluginDir $name
Ensure-Bundle $name (-not $isBase)

Write-Host ""
Write-Host "安装完成，重启 dsh 后自动加载：" -ForegroundColor Green
if ($Profile -eq 'web') { Write-Host "  dsh web" -ForegroundColor Yellow }
else { Write-Host "  dsh --profile $Profile" -ForegroundColor Yellow }
Write-Host ""
