param([switch]$Build, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot\..

function Resolve-Docker {
    $cmd = Get-Command docker.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'),
        (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    throw 'Docker CLI not found. Install Docker Desktop with the WSL2 backend first.'
}

$docker = Resolve-Docker
$env:PATH = "$(Split-Path $docker);$env:PATH"

function Test-Engine {
    try {
        $os = & $docker version --format '{{.Server.Os}}' 2>$null
        return ($LASTEXITCODE -eq 0 -and $os -eq 'linux')
    } catch { return $false }
}

if (-not (Test-Engine)) {
    if (-not (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        $launcher = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'),
            (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if ($launcher) { Start-Process -FilePath $launcher -WindowStyle Hidden }
    }
    Write-Host 'Waiting for the Docker Linux engine (up to 3 minutes)...'
    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    while (-not (Test-Engine) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Seconds 2 }
    if (-not (Test-Engine)) { throw 'Docker engine is not ready. Open Docker Desktop and check its startup messages.' }
}

$args = @('compose', '--env-file', '.env', 'up', '-d')
if ($Build) { $args += '--build' }
& $docker @args
if ($LASTEXITCODE -ne 0) { throw 'docker compose failed. See the output above.' }

Write-Host 'Waiting for services to become healthy...'
$port = if ($env:STUDIO_PORT) { $env:STUDIO_PORT } else { '8081' }
$deadline = [DateTime]::UtcNow.AddMinutes(5)
$ready = $false
do {
    Start-Sleep -Seconds 3
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$port/healthz" -UseBasicParsing -TimeoutSec 4
        $ready = ($response.StatusCode -eq 200)
    } catch { $ready = $false }
} until ($ready -or [DateTime]::UtcNow -ge $deadline)

if (-not $ready) {
    & $docker compose ps -a
    & $docker compose logs --tail 20
    throw 'Services did not become ready in time.'
}

Write-Host "Ready: http://127.0.0.1:$port"
Write-Host 'Remote access is opt-in. Read docs/EXPOSURE.md before exposing this service.'
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$port" }
