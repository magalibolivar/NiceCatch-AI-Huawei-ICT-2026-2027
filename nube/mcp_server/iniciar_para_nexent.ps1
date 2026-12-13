# Servidor MCP de NiceCatch para ModelEngine Nexent, en modo solo lectura (guía: docs/NEXENT.md).
# Uso, desde PowerShell en la carpeta del repo:   powershell -ExecutionPolicy Bypass -File nube\mcp_server\iniciar_para_nexent.ps1
# Modo prueba (datos inventados, sin claves) o modo real (lee las alertas de OBS con el usuario IAM de solo lectura).
# Las claves se escriben acá, quedan solo en esta ventana y se borran al cerrarla. Nunca van al repo.
$ErrorActionPreference = "Stop"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $repo
Write-Host "Instalando lo que necesita el servidor (mcp y OBS)..."
python -m pip install --quiet numpy "mcp>=1.9" "esdk-obs-python>=3.26.6"
$env:NICECATCH_TZ = "America/Argentina/Buenos_Aires"
$modo = Read-Host "Modo: 1 = prueba (datos inventados)   2 = real (alertas de OBS)"
if ($modo -eq "2") {
    $env:OBS_BUCKET = "nicecatch-uai-2026"
    $env:OBS_SERVER = "https://obs.sa-brazil-1.myhuaweicloud.com"
    $env:OBS_AK = Read-Host "AK del usuario nicecatch-nexent"
    $s = Read-Host "SK del usuario nicecatch-nexent" -AsSecureString
    $env:OBS_SK = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
} else {
    $dir = Join-Path $env:TEMP "nicecatch_prueba"
    python nube\mcp_server\datos_de_prueba.py $dir
    $env:NICECATCH_HISTORY = Join-Path $dir "nicecatch_historial.jsonl"
    $env:NICECATCH_STATE = Join-Path $dir "nicecatch_incidentes.json"
    Write-Host "OJO: datos inventados, solo para probar la conexión. No van al video." -ForegroundColor Yellow
}
Write-Host ""
Write-Host "En Nexent -> MCP Config:  nombre  nicecatch   URL  http://host.docker.internal:8765/mcp" -ForegroundColor Cyan
Write-Host "Si Windows pregunta por el firewall: permitir solo redes privadas. Para cortar: Ctrl+C." -ForegroundColor Cyan
python nube\mcp_server\server.py --http --host 0.0.0.0 --port 8765 --solo-lectura
