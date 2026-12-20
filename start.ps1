# 一键启动。Linux 服务器请用 start.sh。
# 依赖：Python 3.11+、Node.js 22+（已有 dist 时可缺 Node）
param(
  [switch]$SkipBuild,
  [switch]$CheckOnly,
  [switch]$StrictDb,
  [string]$HostAddress = "127.0.0.1",
  [int]$Port = 8011
)

# 本文件以 UTF-8 BOM 保存。Windows PowerShell 5.1 没有 BOM 时会按系统 ANSI 读脚本，中文会乱码。
try {
  $utf8 = New-Object System.Text.UTF8Encoding $false
  [Console]::InputEncoding = $utf8
  [Console]::OutputEncoding = $utf8
  $OutputEncoding = $utf8
} catch {}
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Write-Step($message) {
  Write-Host ""
  Write-Host "==> $message" -ForegroundColor Cyan
}

function Fail($message) {
  Write-Host ""
  Write-Host "启动失败：$message" -ForegroundColor Red
  Write-Host "诊断文件：$(Join-Path $Root '.data\diagnostics\latest.txt')" -ForegroundColor Yellow
  throw $message
}

function Clear-ListenPort {
  param(
    [string]$Address,
    [int]$ListenPort
  )
  # 再次双击 start.bat 时，上次残留的 uvicorn 常占着 8011；先回收本机监听进程再跑检测。
  $listeners = @()
  try {
    $listeners = @(Get-NetTCPConnection -LocalPort $ListenPort -State Listen -ErrorAction SilentlyContinue |
      Where-Object {
        -not $Address -or $_.LocalAddress -eq $Address -or $_.LocalAddress -eq "0.0.0.0" -or $_.LocalAddress -eq "::"
      })
  } catch {
    $listeners = @()
  }
  if ($listeners.Count -eq 0) { return }

  $pids = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
  foreach ($procId in $pids) {
    if ($procId -le 0) { continue }
    $proc = $null
    try { $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue } catch {}
    $cmd = if ($proc) { [string]$proc.CommandLine } else { "" }
    $name = if ($proc) { [string]$proc.Name } else { "" }
    $looksLikeOurs = ($cmd -match 'uvicorn') -or ($cmd -match 'app\.main:app') -or ($cmd -match 'IntelliDiff') -or ($cmd -match 'Print-Platform') -or ($name -match '^(python|pythonw|uvicorn)(\.exe)?$')
    if (-not $looksLikeOurs) {
      Fail "端口 ${Address}:${ListenPort} 被其他进程占用（PID $procId：$name）。请先结束该进程，或换端口：powershell -File .\start.ps1 -Port 8002"
    }
    Write-Host "端口 ${ListenPort} 已被本项目旧进程占用（PID $procId），正在结束并回收…" -ForegroundColor Yellow
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
  }

  $deadline = (Get-Date).AddSeconds(8)
  do {
    Start-Sleep -Milliseconds 400
    $still = @()
    try {
      $still = @(Get-NetTCPConnection -LocalPort $ListenPort -State Listen -ErrorAction SilentlyContinue |
        Where-Object {
          -not $Address -or $_.LocalAddress -eq $Address -or $_.LocalAddress -eq "0.0.0.0" -or $_.LocalAddress -eq "::"
        })
    } catch { $still = @() }
    if ($still.Count -eq 0) { return }
  } while ((Get-Date) -lt $deadline)

  Fail "无法回收端口 ${Address}:${ListenPort}。请手动结束占用进程后重试。"
}

function Import-EnvFile([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  Get-Content -LiteralPath $Path -Encoding UTF8 | ForEach-Object {
    $line = $_.Trim()
    if ($line -eq "" -or $line.StartsWith("#")) { return }
    if ($line.StartsWith("export ")) { $line = $line.Substring(7).Trim() }
    $eq = $line.IndexOf("=")
    if ($eq -lt 1) { return }
    $key = $line.Substring(0, $eq).Trim()
    if ($key -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { return }
    $val = $line.Substring($eq + 1).Trim()
    if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
      $val = $val.Substring(1, $val.Length - 2)
    }
    if (-not (Test-Path -LiteralPath "Env:$key")) {
      Set-Item -Path "Env:$key" -Value $val
    }
  }
}

function Resolve-Python {
  $candidates = @(
    @{ Cmd = "py"; Args = @("-3.12") },
    @{ Cmd = "py"; Args = @("-3.11") },
    @{ Cmd = "py"; Args = @("-3") },
    @{ Cmd = "python"; Args = @() },
    @{ Cmd = "python3"; Args = @() }
  )
  foreach ($item in $candidates) {
    $cmd = Get-Command $item.Cmd -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    try {
      $versionText = & $item.Cmd @($item.Args + @("-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')")) 2>$null
      if (-not $versionText) { continue }
      $versionText = ($versionText | Select-Object -Last 1).ToString().Trim()
      if ([version]$versionText -lt [version]"3.11") { continue }
      $probe = & $item.Cmd @($item.Args + @("-c", "import ensurepip, venv; print('ok')")) 2>$null
      if (($probe | Out-String) -notmatch "ok") { continue }
      return @{ Cmd = $item.Cmd; Args = $item.Args; Version = $versionText }
    } catch {
      continue
    }
  }
  return $null
}

function Invoke-Doctor {
  param([string[]]$DoctorArgs)
  & $script:Python.Cmd @($script:Python.Args + @($script:Doctor) + $DoctorArgs) | Out-Host
  return $LASTEXITCODE
}

function Invoke-Logged {
  param(
    [string]$Title,
    [ValidateSet("blocker", "warning")][string]$Severity,
    [scriptblock]$Action
  )
  $log = Join-Path $env:TEMP ("intellidiff-" + [guid]::NewGuid().ToString("n") + ".log")
  # Windows PowerShell 5.1：原生命令写到 stderr 会变成 NativeCommandError。
  # 在 ErrorActionPreference=Stop 时，npm/vite/pip 的警告会直接终止脚本，
  # 即使进程本身已经成功（例如 Vite configLoader 提示）。
  $prevErrorAction = $ErrorActionPreference
  try {
    $ErrorActionPreference = "Continue"
    & $Action 2>&1 | Out-File -FilePath $log -Encoding utf8 -Width 4096
    $code = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevErrorAction
  }
  if ($null -eq $code) { $code = 0 }
  $recorded = Invoke-Doctor @(
    "append", "--root", $Root, "--title", $Title,
    "--exit-code", "$code", "--severity", $Severity, "--log-file", $log
  )
  Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
  if ($Severity -eq "blocker" -and $code -ne 0) {
    Fail "$Title 失败。请把诊断文件带回来。"
  }
  if ($recorded -ne 0 -and $Severity -eq "blocker") {
    Fail "$Title 失败。请把诊断文件带回来。"
  }
}

$python = Resolve-Python
if (-not $python) {
  Fail "需要可用的 Python 3.11+（建议从 python.org 安装，并勾选 Add to PATH）。"
}
$script:Python = $python
$script:Doctor = Join-Path $Root "scripts\doctor.py"

Import-EnvFile (Join-Path $Root ".env")
Import-EnvFile (Join-Path $Root "backend\.env")
if (-not $PSBoundParameters.ContainsKey('Port') -and $env:PORT) { $Port = [int]$env:PORT }
if (-not $PSBoundParameters.ContainsKey('HostAddress') -and $env:HOST_ADDRESS) { $HostAddress = $env:HOST_ADDRESS }

Write-Step "回收占用端口（如有）"
Clear-ListenPort -Address $HostAddress -ListenPort $Port

Write-Step "检查运行环境"
$preArgs = @(
  "pre", "--root", $Root, "--port", "$Port", "--host", $HostAddress, "--profile", "standalone"
)
if ($SkipBuild) { $preArgs += "--skip-build" }
$preCode = Invoke-Doctor $preArgs
if ($preCode -ne 0) {
  Fail "环境检测未通过。请把诊断文件带回来。"
}

$actions = @{}
Get-Content -LiteralPath (Join-Path $Root ".data\diagnostics\actions.env") | ForEach-Object {
  if ($_ -match '^(REBUILD_VENV|NEED_NODE)=([01])$') {
    $actions[$Matches[1]] = $Matches[2]
  }
}

$venvDir = Join-Path $Root "backend\.venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
if ($actions["REBUILD_VENV"] -eq "1" -and (Test-Path $venvDir)) {
  Write-Host "虚拟环境不可用，正在重建 backend\.venv"
  Remove-Item -Recurse -Force $venvDir
}
if (-not (Test-Path $venvPython)) {
  Write-Step "创建 Python 虚拟环境"
  Push-Location (Join-Path $Root "backend")
  & $python.Cmd @($python.Args + @("-m", "venv", ".venv"))
  if ($LASTEXITCODE -ne 0) { Pop-Location; Fail "创建虚拟环境失败" }
  Pop-Location
}

function Test-BackendReady([string]$PythonExe) {
  & $PythonExe -c "import fastapi, uvicorn, sqlalchemy, pymysql, pydantic_settings, pymupdf, cv2, numpy, rapidfuzz" 2>$null
  return ($LASTEXITCODE -eq 0)
}

function Test-TcpEndpoint([string]$TargetHost, [int]$TargetPort, [int]$TimeoutMs = 2500) {
  $client = $null
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $wait = $client.BeginConnect($TargetHost, $TargetPort, $null, $null)
    if (-not $wait.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
      return $false
    }
    $client.EndConnect($wait)
    return $true
  } catch {
    return $false
  } finally {
    if ($client) { $client.Close() }
  }
}

function Test-PypiReachable {
  return (Test-TcpEndpoint -TargetHost "pypi.org" -TargetPort 443 -TimeoutMs 2500)
}

$wheelDir = Join-Path $Root "backend\vendor\wheels"
$hasWheels = (Test-Path $wheelDir) -and @(Get-ChildItem -LiteralPath $wheelDir -Filter *.whl -ErrorAction SilentlyContinue).Count -gt 0

function Test-OcrReady([string]$PythonExe) {
  & $PythonExe -c "import paddleocr, paddle" 2>$null
  return ($LASTEXITCODE -eq 0)
}

function Install-OfflinePackages([string]$Title) {
  Write-Step $Title
  $log = Join-Path $env:TEMP ("intellidiff-offline-" + [guid]::NewGuid().ToString("n") + ".log")
  Push-Location (Join-Path $Root "backend")
  $prevErrorAction = $ErrorActionPreference
  try {
    $ErrorActionPreference = "Continue"
    & $venvPython -m pip install --no-index --find-links $wheelDir -e ".[dev,mysql,s3,batch,pdf,ocr]" 2>&1 | Out-File -FilePath $log -Encoding utf8 -Width 4096
    $code = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevErrorAction
    Pop-Location
  }
  if ($code -ne 0) {
    Invoke-Doctor @(
      "append", "--root", $Root, "--title", $Title,
      "--exit-code", "$code", "--severity", "blocker", "--log-file", $log
    ) | Out-Null
    Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
    Fail "$Title 失败。本地安装包在 backend\vendor\wheels。"
  }
  Invoke-Doctor @(
    "append", "--root", $Root, "--title", $Title,
    "--exit-code", "0", "--severity", "blocker", "--log-file", $log
  ) | Out-Null
  Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
}

if ((Test-BackendReady $venvPython) -and (Test-OcrReady $venvPython)) {
  Write-Step "后端依赖和 PaddleOCR 已在虚拟环境里，跳过安装"
} elseif ($hasWheels) {
  Install-OfflinePackages "从本地安装包安装后端依赖和 PaddleOCR"
} elseif (-not (Test-PypiReachable)) {
  Fail "本机访问不了 PyPI，且 backend\vendor\wheels 里没有安装包。请把已下载的 vendor 目录一起拷过来。"
} else {
  Write-Step "安装后端依赖和 PaddleOCR"
  Invoke-Logged "升级 pip" warning { & $venvPython -m pip install -U pip }
  $coreLog = Join-Path $env:TEMP ("intellidiff-core-" + [guid]::NewGuid().ToString("n") + ".log")
  Push-Location (Join-Path $Root "backend")
  $prevErrorAction = $ErrorActionPreference
  try {
    $ErrorActionPreference = "Continue"
    & $venvPython -m pip install -e ".[dev,mysql,s3,batch,pdf,ocr]" 2>&1 | Out-File -FilePath $coreLog -Encoding utf8 -Width 4096
    $coreCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevErrorAction
    Pop-Location
  }
  if ($coreCode -ne 0) {
    Invoke-Doctor @(
      "append", "--root", $Root, "--title", "安装后端依赖和 PaddleOCR",
      "--exit-code", "$coreCode", "--severity", "blocker", "--log-file", $coreLog
    ) | Out-Null
    Remove-Item -LiteralPath $coreLog -ErrorAction SilentlyContinue
    Fail "安装后端依赖和 PaddleOCR 失败。"
  }
  Invoke-Doctor @(
    "append", "--root", $Root, "--title", "安装后端依赖和 PaddleOCR",
    "--exit-code", "0", "--severity", "blocker", "--log-file", $coreLog
  ) | Out-Null
  Remove-Item -LiteralPath $coreLog -ErrorAction SilentlyContinue
}
$paddleHit = Get-ChildItem -LiteralPath (Join-Path $Root "backend\vendor\paddleocr") -Filter inference.pdmodel -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if ($paddleHit) {
  Write-Host "PaddleOCR 模型：$($paddleHit.FullName)"
} else {
  Write-Host "未找到 backend\vendor\paddleocr 模型，扫描页不补文字。" -ForegroundColor Yellow
}

if ($actions["NEED_NODE"] -eq "1") {
  if (-not (Test-Path (Join-Path $Root "node_modules"))) {
    Write-Step "安装前端依赖"
    Invoke-Logged "安装前端依赖" blocker { npm ci }
  }
  $distIndex = Join-Path $Root "dist\index.html"
  if ((-not $SkipBuild) -or (-not (Test-Path $distIndex))) {
    Write-Step "构建前端"
    Invoke-Logged "构建前端" blocker { npm run build }
  }
}

if (-not $env:DATABASE_URL) {
  $env:DATABASE_URL = "mysql+pymysql://root:root@127.0.0.1:3306/print_platform?charset=utf8mb4"
}
if ((-not $StrictDb) -and ($env:DATABASE_URL -match '^mysql[^:]*://')) {
  $probeScript = @'
import os, sys, pymysql
from sqlalchemy.engine import make_url
u = make_url(os.environ['DATABASE_URL'])
host = u.host or '127.0.0.1'
port = int(u.port or 3306)
try:
    conn = pymysql.connect(
        host=host,
        port=port,
        user=u.username or '',
        password=u.password or '',
        connect_timeout=3,
        read_timeout=3,
        write_timeout=3,
    )
    with conn.cursor() as cur:
        cur.execute('SELECT 1')
    conn.close()
    sys.exit(0)
except pymysql.err.OperationalError as exc:
    code = exc.args[0] if exc.args else 0
    if code in (2003, 2006, 2013):
        print(f'{host}:{port} ({code})')
        sys.exit(2)
    sys.exit(0)
except OSError:
    print(f'{host}:{port} (oserror)')
    sys.exit(2)
'@
  $prevEA = $ErrorActionPreference
  try {
    $ErrorActionPreference = "Continue"
    $probeOut = & $venvPython -c $probeScript 2>$null
    $probeCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevEA
  }
  if ($probeCode -eq 2) {
    $sqlitePath = (Join-Path $Root ".data\print_platform.db") -replace '\\', '/'
    $targetDesc = if ($probeOut) { ($probeOut | Select-Object -Last 1).ToString().Trim() } else { "MySQL" }
    Write-Host ""
    Write-Host "[提示] 无法完成内网/远端 MySQL 协议握手：$targetDesc（可能未接入内网，或代理/隧道仅完成了本地 TCP 伪连接）。" -ForegroundColor Yellow
    Write-Host "       本次自动回退至本地 SQLite 数据库：$sqlitePath（接入内网后双击 start.bat 将自动恢复连接 MySQL）" -ForegroundColor Yellow
    $env:DATABASE_URL = "sqlite+pysqlite:///$sqlitePath"
  }
}
if (-not $env:STATIC_DIR) {
  $env:STATIC_DIR = Join-Path $Root "dist"
}
if (-not $env:BOOTSTRAP_ADMIN_USERNAME) { $env:BOOTSTRAP_ADMIN_USERNAME = "reviewer" }
if (-not $env:BOOTSTRAP_ADMIN_PASSWORD) { $env:BOOTSTRAP_ADMIN_PASSWORD = "reviewer-local" }

Write-Step "复核依赖导入"
$postCode = Invoke-Doctor @("post", "--root", $Root, "--python", $venvPython, "--profile", "standalone")
if ($postCode -ne 0) {
  Fail "依赖导入未通过。请把诊断文件带回来。"
}

$oldDir = if ($env:OLD_CONTRACT_DIR) { $env:OLD_CONTRACT_DIR } else { Join-Path $Root "oldContracts" }
New-Item -ItemType Directory -Force -Path $oldDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $oldDir "done") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $oldDir "failed") | Out-Null

if ($CheckOnly) {
  Write-Host "检测完成，未启动服务。"
  Write-Host "旧合同目录：$oldDir"
  exit 0
}

Write-Host ""
Write-Host "准备启动：" -ForegroundColor Green
Write-Host "  打开 http://${HostAddress}:${Port}"
Write-Host "  旧合同放到 $oldDir （只放 PDF，文件名含合同号）"
Write-Host "  新合同仍从青云对象存储读取；批量不核对 XML"
if ($env:DATABASE_URL -like "sqlite*") {
  Write-Host "  数据文件 $($env:DATABASE_URL)"
} else {
  Write-Host "  数据库：使用已配置的 DATABASE_URL"
}
Write-Host "  诊断 .data\diagnostics\latest.txt"
Write-Host "  Ctrl+C 停止"
Write-Host ""

$serverLog = Join-Path $Root ".data\diagnostics\server.log"
New-Item -ItemType Directory -Force -Path (Split-Path $serverLog) | Out-Null
Set-Content -LiteralPath $serverLog -Value "" -Encoding utf8
Push-Location (Join-Path $Root "backend")
$prevErrorAction = $ErrorActionPreference
try {
  # uvicorn 将 INFO 日志输出到 stderr；在 PowerShell 5.1 + 2>&1 下需临时切为 Continue，避免把 stderr 当作终止异常
  $utf8NoBom = New-Object System.Text.UTF8Encoding $false
  $ErrorActionPreference = "Continue"
  & $venvPython -m uvicorn app.main:app --host $HostAddress --port $Port --workers 1 2>&1 | ForEach-Object {
    $line = "$_"
    Write-Host $line
    [System.IO.File]::AppendAllText($serverLog, $line + [Environment]::NewLine, $utf8NoBom)
  }
  $serverCode = $LASTEXITCODE
  if ($serverCode -ne 0) {
    $ErrorActionPreference = $prevErrorAction
    Invoke-Doctor @(
      "append", "--root", $Root, "--title", "API 进程退出",
      "--exit-code", "$serverCode", "--severity", "blocker", "--log-file", $serverLog
    ) | Out-Null
    Fail "uvicorn 退出码 $serverCode"
  }
} finally {
  $ErrorActionPreference = $prevErrorAction
  Pop-Location
}
