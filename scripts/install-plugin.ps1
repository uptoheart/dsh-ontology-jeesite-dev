<#
  一键安装脚本（双击 install.cmd 即可）
  默认安装到本机所有已存在的 dsh profile（web、desktop 等）；
  也可指定单个或多个 profile：install.cmd -Profile web
  流程：编译插件 → 安装到底座依赖 → 写入 dsh.profile.bundles → 重启 dsh 自动加载
#>
[CmdletBinding()]
param(
  [string[]]$Profile = @(),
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
$profilesRoot = Join-Path $dshHome 'profiles'

$dshCmd = Get-Command dsh -ErrorAction SilentlyContinue
if (-not $dshCmd) { Fail "未找到 dsh 命令，请先安装 DeepSeek Harness 并将 dsh 加入 PATH" }
$dsh = $dshCmd.Source
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) { Fail "未找到 pnpm 命令，请先安装 pnpm（或 corepack enable）" }

function Get-TargetProfiles {
  if ($Profile.Count -gt 0) { return @($Profile) }
  if (-not (Test-Path $profilesRoot)) { Fail "未找到 profile 目录：$profilesRoot。请先执行一次 dsh web 初始化" }
  $found = Get-ChildItem $profilesRoot -Directory |
    Where-Object { $_.Name -ne 'node_modules' -and (Test-Path (Join-Path $_.FullName 'package.json')) } |
    Select-Object -ExpandProperty Name
  if (-not $found) { Fail "没有可用的 profile，请先执行一次 dsh web" }
  return @($found)
}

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

function Get-ProfilePkgPath([string]$prof) { Join-Path $profilesRoot "$prof\package.json" }

function Get-ProfileJson([string]$prof) {
  $p = Get-ProfilePkgPath $prof
  if (-not (Test-Path $p)) { Fail "profile 不存在：$prof（$p）" }
  return (Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Save-ProfileJson([string]$prof, $json) {
  $p = Get-ProfilePkgPath $prof
  $text = $json | ConvertTo-Json -Depth 40
  [System.IO.File]::WriteAllText($p, $text, (New-Object System.Text.UTF8Encoding($false)))
}

function Test-Installed([string]$prof, [string]$pkgName) {
  $j = Get-ProfileJson $prof
  $hasDep = $false
  if ($j.dependencies) { $hasDep = ($j.dependencies.PSObject.Properties.Name -contains $pkgName) }
  $hasDir = Test-Path (Join-Path $profilesRoot "$prof\node_modules\$pkgName")
  return ($hasDep -and $hasDir)
}

function Install-Package([string]$prof, [string]$targetDir, [string]$pkgName) {
  if (Test-Installed $prof $pkgName) { Write-Step "[$prof] $pkgName 已安装，跳过"; return }
  Write-Step "[$prof] 安装 $pkgName"
  $prevEap = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $out = (& $dsh plugin --profile $prof add $targetDir 2>&1 | Out-String)
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prevEap
  if ($code -ne 0) {
    if ($out -match 'managed exclusively') {
      Write-Step "[$prof] 该 profile 由桌面端独占管理，改用 pnpm 直接安装"
      Invoke-Pnpm (Join-Path $profilesRoot $prof) @('add', $targetDir)
    } else {
      Write-Host $out -ForegroundColor DarkGray
      Fail "[$prof] dsh plugin add 失败：$pkgName"
    }
  }
}

function Ensure-Bundle([string]$prof, [string]$pkgName, [bool]$dependent) {
  $j = Get-ProfileJson $prof
  if (-not $j.dsh) { $j | Add-Member -NotePropertyName dsh -NotePropertyValue (New-Object psobject) -Force }
  if (-not $j.dsh.profile) { $j.dsh | Add-Member -NotePropertyName profile -NotePropertyValue (New-Object psobject) -Force }
  $existing = @()
  if ($j.dsh.profile.bundles) { $existing = @($j.dsh.profile.bundles) }
  $list = New-Object System.Collections.ArrayList
  foreach ($e in $existing) { [void]$list.Add([string]$e) }
  if ($list.Contains($pkgName)) { Write-Step "[$prof] $pkgName 已在 bundles 中"; return }
  if ($dependent) {
    $idx = $list.IndexOf('dsh-ontology')
    if ($idx -lt 0) { [void]$list.Add('dsh-ontology'); [void]$list.Add($pkgName) }
    else { $list.Insert($idx + 1, $pkgName) }
  } else {
    [void]$list.Add($pkgName)
  }
  $j.dsh.profile.bundles = @($list)
  Save-ProfileJson $prof $j
  Write-Step "[$prof] 已写入 bundles：$pkgName"
}

$targets = Get-TargetProfiles
Write-Host ""
Write-Host "插件：$name" -ForegroundColor White
Write-Host "目标 profile：$($targets -join '、')" -ForegroundColor DarkGray
Write-Host ""

if (-not $isBase -and -not (Test-Path (Join-Path $baseDir 'package.json'))) {
  Fail "未找到底座插件目录：$baseDir。请将 dsh-ontology 与本插件放在同一父目录下"
}

if (-not $SkipBuild) {
  if (-not $isBase) { Build-Plugin $baseDir 'dsh-ontology（底座）' }
  Build-Plugin $pluginDir $name
}

foreach ($prof in $targets) {
  Write-Host ""
  Write-Host "---- profile: $prof ----" -ForegroundColor Magenta
  if (-not $isBase) {
    Install-Package $prof $baseDir 'dsh-ontology'
    Ensure-Bundle $prof 'dsh-ontology' $false
  }
  Install-Package $prof $pluginDir $name
  Ensure-Bundle $prof $name (-not $isBase)
}

Write-Host ""
Write-Host "安装完成，重启 dsh 后自动加载。" -ForegroundColor Green
Write-Host "  dsh web        # web profile" -ForegroundColor Yellow
Write-Host "  dsh desktop    # desktop profile" -ForegroundColor Yellow
Write-Host ""
