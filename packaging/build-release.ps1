param(
    [Parameter(Mandatory=$true)][string]$FfmpegDirectory,
    [string]$Python = "",
    [string]$InnoCompiler = "",
    [switch]$SkipQualityGates,
    [switch]$LocalUseOnly
)
$ErrorActionPreference = "Stop"
# The pinned FFmpeg build is GPLv3 and this repository does not carry the license text and
# corresponding source needed to pass it on. See THIRD-PARTY-NOTICES.md.
if (-not $LocalUseOnly) {
    throw 'The installer is for local use only and must not be distributed. Read THIRD-PARTY-NOTICES.md, then pass -LocalUseOnly.'
}
$repoRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $Python) { $Python = Join-Path $repoRoot '.venv\Scripts\python.exe' }
if (-not $InnoCompiler) { $InnoCompiler = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Python build environment missing' }
if (-not (Test-Path -LiteralPath $InnoCompiler -PathType Leaf)) { throw 'Inno Setup compiler missing: pass -InnoCompiler' }
$mediaSource = (Resolve-Path -LiteralPath $FfmpegDirectory).Path
$mediaPins = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-checksums.json') | ConvertFrom-Json
foreach ($binary in @('ffmpeg.exe','ffprobe.exe')) {
    $mediaPath = Join-Path $mediaSource $binary
    if (-not (Test-Path -LiteralPath $mediaPath -PathType Leaf)) { throw "Missing $binary" }
    $pin = $mediaPins.$binary
    if ((Get-Item -LiteralPath $mediaPath).Length -ne $pin.bytes -or
        (Get-FileHash -LiteralPath $mediaPath -Algorithm SHA256).Hash -ne $pin.sha256) {
        throw "$binary does not match packaging/ffmpeg-checksums.json"
    }
}
function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Build step failed: $Executable ($LASTEXITCODE)" }
}
$appVersion = (Get-Content -Raw -LiteralPath (Join-Path $repoRoot 'version.txt')).Trim()
# Each build owns a fresh directory; no recursive deletion of existing work.
$buildId = Get-Date -Format 'yyyyMMdd-HHmmss'
$releaseRoot = Join-Path $PSScriptRoot "releases\$appVersion\$buildId"
$bundle = Join-Path $releaseRoot 'app'
if (Test-Path -LiteralPath $releaseRoot) { throw 'Build directory already exists' }
New-Item -ItemType Directory -Path $releaseRoot | Out-Null
Push-Location $repoRoot
try {
    if (-not $SkipQualityGates) {
        Invoke-Checked $Python @('-m','ruff','check','engine','src','tests')
        Invoke-Checked $Python @('-m','compileall','-q','engine','src')
        Invoke-Checked $Python @('-m','mypy')
        Invoke-Checked $Python @('-m','pytest','tests','-o','addopts=','-q')
        Invoke-Checked $Python @('-m','pip','check')
        Invoke-Checked $Python @('-m','pip_audit','-r','requirements.lock','--progress-spinner','off')
        Invoke-Checked 'dotnet' @('test','tests-dotnet/TextAudioVideo.Desktop.Tests.csproj','--nologo')
    }
    Invoke-Checked $Python @('-m','PyInstaller','--noconfirm','--onedir','--name','Synavelo.Engine',
        '--distpath',(Join-Path $releaseRoot 'engine-dist'),'--workpath',(Join-Path $releaseRoot 'engine-build'),
        '--specpath',$releaseRoot,'--paths',(Join-Path $repoRoot 'src'),'--add-data',"$(Join-Path $repoRoot 'version.txt');.",
        '--collect-all','numexpr','--exclude-module','tkinter','--exclude-module','psutil',
        '--exclude-module','pytest','--exclude-module','mypy','--exclude-module','pip_audit','engine_entry.py')
    Invoke-Checked 'dotnet' @('publish','desktop/TextAudioVideo.Desktop/TextAudioVideo.Desktop.csproj',
        '-c','Release','-r','win-x64','--self-contained','true','-p:PublishSingleFile=false',
        '-p:PublishTrimmed=false','-o',$bundle)
    Copy-Item -LiteralPath (Join-Path $releaseRoot 'engine-dist\Synavelo.Engine') -Destination (Join-Path $bundle 'engine') -Recurse
    New-Item -ItemType Directory -Path (Join-Path $bundle 'ffmpeg'),(Join-Path $bundle 'assets') | Out-Null
    foreach ($binary in @('ffmpeg.exe','ffprobe.exe')) {
        Copy-Item -LiteralPath (Join-Path $mediaSource $binary) -Destination (Join-Path $bundle "ffmpeg\$binary")
    }
    Copy-Item -LiteralPath (Join-Path $repoRoot 'font') -Destination (Join-Path $bundle 'assets\font') -Recurse
    Copy-Item -LiteralPath (Join-Path $repoRoot 'version.txt') -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $repoRoot 'THIRD-PARTY-NOTICES.md') -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $repoRoot 'LICENSE') -Destination $bundle

    Invoke-Checked $InnoCompiler @("/DAppVersion=$appVersion", "/DPublishDir=$bundle", "/O$releaseRoot", 'packaging/Synavelo.iss')
    $setupPath = Join-Path $releaseRoot 'Synavelo-Setup.exe'

    $stableInstallerDirectory = Join-Path $PSScriptRoot 'installer-output'
    New-Item -ItemType Directory -Force -Path $stableInstallerDirectory | Out-Null
    Copy-Item -LiteralPath $setupPath -Destination (Join-Path $stableInstallerDirectory 'Synavelo-Setup.exe') -Force

    Write-Host "BUILT: $setupPath"
} finally { Pop-Location }
