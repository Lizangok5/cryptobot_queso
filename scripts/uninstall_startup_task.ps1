<#
.SYNOPSIS
    Quita la tarea programada de arranque automático de CryptoBot.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\uninstall_startup_task.ps1
#>
param(
    [string]$TaskName = "CryptoBot-DryRun"
)

$ErrorActionPreference = "Stop"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "La tarea '$TaskName' no existe; nada que quitar."
    exit 0
}

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Tarea '$TaskName' eliminada."
