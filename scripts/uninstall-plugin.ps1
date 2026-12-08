<#
  一键卸载脚本（双击 uninstall.cmd 即可）
  默认从本机所有已安装该插件的 profile 卸载；
  也可指定：uninstall.cmd -Profile web
  卸载只移除 profile 引用，插件源码与业务数据保留。
#>
[CmdletBinding()]
param(
  [string[]]$Profile = @(),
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
$profilesRoot = Join-Path $dshHome 'profiles'

$dshCmd = Get-Command dsh -ErrorAction SilentlyContinue
if (-not $dshCmd) { Fail "未找到 dsh 命令，请先安装 DeepSeek Harness 并将 dsh 加入 PATH" }
$dsh = $dshCmd.Source

function Get-TargetProfiles {
  if ($Profile.Count -gt 0) { return @($Profile) }
  if (-not (Test-Path $profilesRoot)) { return @() }
  return @(Get-ChildItem $profilesRoot -Directory |
    Where-Object { $_.Name -ne 'node_modules' -and (Test-Path (Join-Path $_.FullName 'package.json')) } |
    Select-Object -ExpandProperty Name)
}

function Get-ProfilePkgPath([string]$prof) { Join-Path $profilesRoot "$prof\package.json" }

function Get-ProfileJson([string]$prof) {
  $p = Get-ProfilePkgPath $prof
  if (-not (Test-Path $p)) { Fail "profile 不存在：$prof" }
  return (Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Save-ProfileJson([string]$prof, $json) {
  $p = Get-ProfilePkgPath $prof
  $text = $json | ConvertTo-Json -Depth 40
  [System.IO.File]::WriteAllText($p, $text, (New-Object System.Text.UTF8Encoding($false)))
}

$targets = Get-TargetProfiles
if (-not $targets -or $targets.Count -eq 0) {
  Write-Host "没有找到可卸载的 profile。" -ForegroundColor Yellow
  exit 0
}

Write-Host ""
Write-Host "插件：$name" -ForegroundColor White
Write-Host "目标 profile：$($targets -join '、')" -ForegroundColor DarkGray

foreach ($prof in $targets) {
  Write-Host ""
  Write-Host "---- profile: $prof ----" -ForegroundColor Magenta
  $j = Get-ProfileJson $prof
  $bundles = @()
  if ($j.dsh -and $j.dsh.profile -and $j.dsh.profile.bundles) { $bundles = @($j.dsh.profile.bundles) }

  if ($isBase -and -not $Force) {
    $dependents = @('dsh-ontology-fde', 'dsh-ontology-safety', 'dsh-ontology-jeesite-dev') |
      Where-Object { $bundles -contains $_ }
    if ($dependents.Count -gt 0) {
      Fail ("[$prof] 仍启用的依赖插件：" + ($dependents -join '、') + "。请先卸载它们，或加 -Force 强制卸载底座")
    }
  }

  if ($bundles -contains $name) {
    $j.dsh.profile.bundles = @($bundles | Where-Object { $_ -ne $name })
    Save-ProfileJson $prof $j
    Write-Step "[$prof] 已从 bundles 移除：$name"
  } else {
    Write-Step "[$prof] $name 不在 bundles 中，跳过移除"
  }

  $depExists = $false
  if ($j.dependencies) { $depExists = ($j.dependencies.PSObject.Properties.Name -contains $name) }
  if ($depExists) {
    Write-Step "[$prof] 卸载 $name"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $out = (& $dsh plugin --profile $prof remove $name 2>&1 | Out-String)
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($code -ne 0) {
      if ($out -match 'managed exclusively') {
        Write-Step "[$prof] 该 profile 由桌面端独占管理，改用 pnpm 直接卸载"
        Push-Location (Join-Path $profilesRoot $prof)
        try { & pnpm remove $name; if ($LASTEXITCODE -ne 0) { Write-Host "[$prof][警告] pnpm remove 失败" -ForegroundColor Yellow } }
        finally { Pop-Location }
      } else {
        Write-Host "[$prof][警告] dsh plugin remove 返回非零退出码" -ForegroundColor Yellow
      }
    }
  } else {
    Write-Step "[$prof] $name 未在依赖中，跳过包卸载"
  }

  $linkDir = Join-Path $profilesRoot "$prof\node_modules\$name"
  if (Test-Path $linkDir) {
    $item = Get-Item $linkDir -Force
    if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
      try {
        [System.IO.Directory]::Delete($linkDir, $false)
        Write-Step "[$prof] 已清理残留链接"
      } catch {
        Write-Host "[$prof][提示] 残留链接未能自动清理：$linkDir" -ForegroundColor Yellow
      }
    }
  }
}

Write-Host ""
Write-Host "卸载完成。重启 dsh 后不再加载该插件；源码与业务数据未删除。" -ForegroundColor Green
Write-Host ""
