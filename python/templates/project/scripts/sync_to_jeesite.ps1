#requires -Version 5.1
<#
.SYNOPSIS
    工作区（开发分支）→ JeeSite 真实工程（主分支）同步 + 编译验证。

.DESCRIPTION
    规范见《工程同步规范》：
      1. 备份目标模块（排除 target）
      2. 单向同步 Java 源码与 MyBatis XML
      3. mvn -o -DskipTests compile，退出码 0 且产出 class 才算成功
      4. 核对 Java 文件集差集：主分支不得存在工作区没有的文件

.PARAMETER SrcRoot
    工作区根目录，默认脚本上溯两级（scripts → 项目根）。

.PARAMETER DestProject
    JeeSite 真实工程根目录（含 modules/）。

.PARAMETER Module
    目标模块名，对应 modules/{Module}。

.PARAMETER Package
    Java 包路径，缺省 com.jeesite.modules.{Module}。

.PARAMETER Mvn
    mvn 可执行文件路径（缺省从 PATH 查找）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\sync_to_jeesite.ps1 -DestProject "G:\jeesite5-boot" -Module budget
#>
[CmdletBinding()]
param(
    [string]$SrcRoot = '',
    [string]$DestProject = '',
    [string]$Module = 'budget',
    [string]$Package = '',
    [string]$Mvn = 'mvn',
    [switch]$NoBackup,
    [switch]$NoBuild
)

$ErrorActionPreference = 'Stop'

if (-not $DestProject) { throw '必须提供 -DestProject（JeeSite 工程根目录）' }
if (-not $Package) { $Package = "com.jeesite.modules.$Module" }
if (-not $SrcRoot) { $SrcRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }

$pkgPath = $Package.Replace('.', '\')
$srcJava = Join-Path $SrcRoot ("code\backend\src\main\java\$pkgPath")
$srcXml  = Join-Path $SrcRoot ("code\backend\src\main\resources\mappings\modules\$Module")
$destModule = Join-Path $DestProject "modules\$Module"
$destJava = Join-Path $destModule "src\main\java\$pkgPath"
$destXml  = Join-Path $destModule "src\main\resources\mappings\modules\$Module"
$destClasses = Join-Path $destModule "target\classes\$pkgPath"

function Assert-Dir([string]$path, [string]$label) {
    if (-not (Test-Path -LiteralPath $path)) { throw "[$label] 目录不存在：$path" }
}

function Invoke-Robocopy([string]$src, [string]$dst, [string]$label) {
    # robocopy 退出码 0-7 均为成功；>=8 表示有失败
    robocopy $src $dst /E /XD target /NFL /NDL /NJH /NJS /NP /R:2 /W:2 | Out-Null
    $code = $LASTEXITCODE
    if ($code -ge 8) { throw "[$label] robocopy 失败，退出码 $code" }
    Write-Host ("  {0,-10} OK (robocopy={1})" -f $label, $code)
}

Write-Host '== 1/4 校验路径 ==' -ForegroundColor Cyan
Assert-Dir $srcJava '工作区 Java'
Assert-Dir $srcXml  '工作区 XML'
Assert-Dir $destModule '目标模块'
Assert-Dir (Join-Path $destModule 'src\main\java') '目标 Java 根'
Assert-Dir (Join-Path $destModule 'src\main\resources') '目标 resources 根'

Write-Host '== 2/4 备份主分支模块 ==' -ForegroundColor Cyan
if ($NoBackup) {
    Write-Host '  已跳过（-NoBackup）' -ForegroundColor Yellow
} else {
    $backup = Join-Path (Split-Path $DestProject -Parent) ('_' + $Module + '_backup_' + (Get-Date -Format 'yyyyMMdd-HHmm'))
    if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    robocopy $destModule $backup /E /XD target /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "备份失败，退出码 $LASTEXITCODE" }
    Write-Host "  备份到：$backup"
}

Write-Host '== 3/4 同步（单向：工作区 → 主分支）==' -ForegroundColor Cyan
Invoke-Robocopy $srcJava $destJava 'Java 源码'
Invoke-Robocopy $srcXml  $destXml  'MyBatis XML'

$srcCount = (Get-ChildItem -LiteralPath $srcJava -Recurse -File -Filter *.java).Count
$dstCount = (Get-ChildItem -LiteralPath $destJava -Recurse -File -Filter *.java).Count
Write-Host ("  文件数：工作区 {0} / 主分支 {1}" -f $srcCount, $dstCount)

$srcSet = Get-ChildItem -LiteralPath $srcJava -Recurse -File -Filter *.java |
    ForEach-Object { $_.FullName.Substring($srcJava.Length).TrimStart('\') }
$dstSet = Get-ChildItem -LiteralPath $destJava -Recurse -File -Filter *.java |
    ForEach-Object { $_.FullName.Substring($destJava.Length).TrimStart('\') }
$extra = Compare-Object $srcSet $dstSet | Where-Object SideIndicator -eq '=>'
if ($extra) {
    Write-Host '  警告：主分支存在工作区没有的 Java 文件，必须补回开发分支后再同步：' -ForegroundColor Yellow
    $extra | ForEach-Object { Write-Host ("    + " + $_.InputObject) -ForegroundColor Yellow }
}

if ($NoBuild) {
    Write-Host '== 4/4 已跳过编译（-NoBuild）==' -ForegroundColor Yellow
    exit 0
}

Write-Host '== 4/4 编译验证 ==' -ForegroundColor Cyan
Push-Location $destModule
try {
    & $Mvn -o -q -DskipTests compile
    $buildCode = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($buildCode -ne 0) { throw "编译失败，mvn 退出码 $buildCode" }

$classCount = 0
if (Test-Path -LiteralPath $destClasses) {
    $classCount = (Get-ChildItem -LiteralPath $destClasses -Recurse -File -Filter *.class).Count
}
if ($classCount -eq 0) { throw '编译成功但未产出 class，视为失败' }

Write-Host ''
Write-Host ("同步完成：{0} 个 Java 文件，编译产出 {1} 个 class。" -f $srcCount, $classCount) -ForegroundColor Green
Write-Host '工作区 code/ 仍是唯一源码真相；主分支仅用于验证。' -ForegroundColor DarkGray
exit 0
