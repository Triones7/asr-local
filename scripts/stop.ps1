param([switch]$RemoveVolumes)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot\..

$docker = (Get-Command docker.exe -ErrorAction SilentlyContinue).Source
if (-not $docker) {
    $candidate = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'
    if (Test-Path -LiteralPath $candidate) { $docker = $candidate }
}
if (-not $docker) { throw 'Docker CLI not found.' }

$args = @('compose', 'down')
if ($RemoveVolumes) { $args += '--volumes' }
& $docker @args
