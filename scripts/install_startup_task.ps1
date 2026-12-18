<#
.SYNOPSIS
    Instala una tarea programada para arrancar CryptoBot al iniciar sesión.

.DESCRIPTION
    Registra el watchdog scripts/run_bot.ps1 en el Programador de tareas de
    Windows, en el contexto del usuario actual y al iniciar sesión. La tarea
    ejecuta sólo dry-run (el watchdog verifica dry_run=true).

    Este script NO se ejecuta automáticamente. Hay que lanzarlo a mano una vez:
        powershell -ExecutionPolicy Bypass -File scripts\install_startup_task.ps1

    Para quitarla:
        powershell -ExecutionPolicy Bypass -File scripts\uninstall_startup_task.ps1
#>
param(
    [string]$TaskName = "CryptoBot-DryRun"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Watchdog = Join-Path $RepoRoot "scripts\run_bot.ps1"

if (-not (Test-Path $Watchdog)) {
    Write-Error "No se encontró el watchdog en $Watchdog"
    exit 2
}

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Watchdog`"" `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5)

$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "CryptoBot v0.1 en dry-run con watchdog (sin dinero real)." `
    -Force | Out-Null

Write-Host "Tarea '$TaskName' instalada. Se ejecutará al iniciar sesión."
Write-Host "Comprobación:  Get-ScheduledTask -TaskName '$TaskName'"
Write-Host "Quitar:        powershell -ExecutionPolicy Bypass -File scripts\uninstall_startup_task.ps1"
