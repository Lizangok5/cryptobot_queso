<#
.SYNOPSIS
    Ejecuta CryptoBot en dry-run con reinicio automático (watchdog).

.DESCRIPTION
    Mantiene el bot vivo el mayor tiempo posible. Si el proceso de Freqtrade
    termina (por error, actualización de datos o cierre inesperado), espera y
    lo vuelve a arrancar con retroceso exponencial acotado.

    Seguridad: sólo arranca si config/config.json tiene dry_run=true. No usa
    claves privadas ni permite trading real.

    Este script NO se instala ni se ejecuta solo. Para arranque automático al
    iniciar sesión usá scripts/install_startup_task.ps1.

.PARAMETER MaxRestarts
    Número máximo de reinicios antes de detenerse. 0 = sin límite.

.PARAMETER MinBackoffSeconds
    Espera inicial entre reinicios.

.PARAMETER MaxBackoffSeconds
    Espera máxima entre reinicios.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\run_bot.ps1
#>
param(
    [int]$MaxRestarts = 0,
    [int]$MinBackoffSeconds = 30,
    [int]$MaxBackoffSeconds = 900
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Config = Join-Path $RepoRoot "config\config.json"
$UserDir = Join-Path $RepoRoot "user_data"
$LogDir = Join-Path $UserDir "logs"
$WatchdogLog = Join-Path $LogDir "watchdog.log"
$LockFile = Join-Path $LogDir "watchdog.lock"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-WatchdogLog {
    param([string]$Message)
    $line = "{0:yyyy-MM-dd HH:mm:ss} | {1}" -f (Get-Date), $Message
    Add-Content -Path $WatchdogLog -Value $line -Encoding utf8
    Write-Host $line
}

if (-not (Test-Path $Python)) {
    Write-WatchdogLog "ERROR: no se encontró el Python del proyecto en $Python"
    exit 2
}
if (-not (Test-Path $Config)) {
    Write-WatchdogLog "ERROR: no se encontró la configuración en $Config"
    exit 2
}

# Evita dos watchdogs simultáneos sobre la misma base de datos.
if (Test-Path $LockFile) {
    $existing = Get-Content $LockFile -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($existing -and (Get-Process -Id ([int]$existing) -ErrorAction SilentlyContinue)) {
        Write-WatchdogLog "Ya hay un watchdog activo (PID $existing). Se aborta el nuevo."
        exit 0
    }
}
$PID | Set-Content -Path $LockFile -Encoding utf8

# Comprobación de seguridad: dry_run debe ser true.
$dryRun = & $Python -c "import json,sys; c=json.load(open(sys.argv[1],encoding='utf-8')); print(str(c.get('dry_run')).lower())" $Config
if ($dryRun.Trim() -ne "true") {
    Write-WatchdogLog "BLOQUEO DE SEGURIDAD: dry_run no es true en $Config. No se arranca."
    Remove-Item $LockFile -ErrorAction SilentlyContinue
    exit 3
}

$arguments = @(
    "-m", "freqtrade", "trade",
    "--config", $Config,
    "--userdir", $UserDir,
    "--strategy", "TrendFollowingStrategy",
    "--logfile", (Join-Path $LogDir "cryptobot.log")
)

$restarts = 0
$backoff = $MinBackoffSeconds

try {
    while ($true) {
        Write-WatchdogLog "Arrancando bot (intento $($restarts + 1), dry-run)..."
        $started = Get-Date
        try {
            & $Python @arguments
            $code = $LASTEXITCODE
        }
        catch {
            Write-WatchdogLog "El proceso lanzó una excepción: $($_.Exception.Message)"
            $code = -1
        }
        $ranFor = (Get-Date) - $started

        if ($ranFor.TotalMinutes -ge 30) {
            # Si estuvo sano mucho tiempo, reiniciar el retroceso.
            $backoff = $MinBackoffSeconds
        }

        $restarts++
        if ($MaxRestarts -gt 0 -and $restarts -ge $MaxRestarts) {
            Write-WatchdogLog "Alcanzado el máximo de reinicios ($MaxRestarts). Se detiene."
            break
        }

        Write-WatchdogLog (("El bot terminó con código {0} tras {1:N0} s. " +
            "Reinicio en {2} s...") -f $code, $ranFor.TotalSeconds, $backoff)
        Start-Sleep -Seconds $backoff
        $backoff = [Math]::Min($backoff * 2, $MaxBackoffSeconds)
    }
}
finally {
    Remove-Item $LockFile -ErrorAction SilentlyContinue
    Write-WatchdogLog "Watchdog detenido."
}
