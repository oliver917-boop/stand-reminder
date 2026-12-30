$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "==> 准备打包用的 Python 环境"
    & py -3 -m venv (Join-Path $Root ".venv")
    if ($LASTEXITCODE -ne 0) { throw "没能准备打包环境。请先确认这台电脑能运行 py -3。" }
}

$release = Join-Path $Root "release"
$dist = Join-Path $release "pyi-dist"
$work = Join-Path $release "pyi-work"
$spec = Join-Path $Root "stand_reminder.spec"
$folderName = "站一下"
$zipName = "站一下-win.zip"
$builtDir = Join-Path $dist $folderName
$builtExe = Join-Path $builtDir "$folderName.exe"

function Test-BundleStale {
    if (-not (Test-Path $builtExe)) { return $true }
    $exeTime = (Get-Item $builtExe).LastWriteTimeUtc
    $watch = @(
        (Join-Path $Root "main.pyw"),
        (Join-Path $Root "tray.ico"),
        $spec
    )
    foreach ($p in $watch) {
        if (-not (Test-Path $p)) { continue }
        $item = Get-Item $p
        if ($item.LastWriteTimeUtc -gt $exeTime) { return $true }
    }
    return $false
}

function Copy-Tree([string]$From, [string]$To) {
    New-Item -ItemType Directory -Force -Path $To | Out-Null
    & robocopy $From $To /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "复制失败 ($LASTEXITCODE): $From -> $To" }
    $global:LASTEXITCODE = 0
}

function Find-Bundled([string]$Filter) {
    return Get-ChildItem $builtDir -Recurse -Filter $Filter -File -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

if (Test-BundleStale) {
    Write-Host "==> 安装 PyInstaller"
    & $venvPython -m pip install --disable-pip-version-check pyinstaller
    if ($LASTEXITCODE -ne 0) {
        & $venvPython -m pip install --disable-pip-version-check -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller 没有安装成功。" }
    }
    Write-Host "==> 正在打包，第一次大约需要几分钟"
    New-Item -ItemType Directory -Force -Path $release | Out-Null
    & $venvPython -m PyInstaller --noconfirm --clean --distpath $dist --workpath $work $spec
    if ($LASTEXITCODE -ne 0) { throw "打包失败。" }
} else {
    Write-Host "==> 程序没有新改动，沿用上次的打包结果"
}

if (-not (Test-Path $builtExe)) {
    throw "没有生成 $folderName.exe。"
}
if (-not (Find-Bundled "_tkinter*.pyd")) {
    throw "打包结果里没有 tkinter。"
}
if (-not (Test-Path (Join-Path $builtDir "_internal"))) {
    throw "打包结果里没有 _internal。"
}

$unpacked = Join-Path $release $folderName
if (Test-Path $unpacked) {
    Remove-Item $unpacked -Recurse -Force
}
Write-Host "==> 整理发布文件夹"
Copy-Tree $builtDir $unpacked

$readmeSrc = Join-Path $Root "scripts\pack-readme.txt"
if (-not (Test-Path $readmeSrc)) { throw "缺少 scripts\pack-readme.txt。" }
$readmeText = [System.IO.File]::ReadAllText($readmeSrc, [System.Text.UTF8Encoding]::new($false))
[System.IO.File]::WriteAllText(
    (Join-Path $unpacked "使用说明.txt"),
    $readmeText,
    [System.Text.UTF8Encoding]::new($true)
)

$zip = Join-Path $release $zipName
if (Test-Path $zip) { Remove-Item $zip -Force }
Write-Host "==> 正在压缩"
& $venvPython (Join-Path $Root "scripts\make_zip.py") $unpacked $zip
if ($LASTEXITCODE -ne 0) { throw "压缩失败。" }

& $venvPython (Join-Path $Root "scripts\check_zip.py") $zip
if ($LASTEXITCODE -ne 0) { throw "压缩包内容不对。" }

Write-Host "完成。"
Write-Host "文件夹: $unpacked"
Write-Host "压缩包: $zip"
Write-Host "把压缩包发给对方。对方解压整个文件夹后，双击 $folderName.exe。"

try {
    Start-Process explorer.exe -ArgumentList "/select,`"$zip`""
} catch {
}
