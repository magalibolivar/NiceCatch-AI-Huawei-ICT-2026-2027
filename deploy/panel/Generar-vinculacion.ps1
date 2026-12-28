$ErrorActionPreference = 'Stop'
$credential = Join-Path $env:LOCALAPPDATA 'NiceCatchDevice\device.dpapi'
if (-not (Test-Path -LiteralPath $credential)) { throw 'No se encontro la credencial local del collar.' }
$secure=(Get-Content -LiteralPath $credential -Raw).Trim() | ConvertTo-SecureString
$ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
  $key=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
  if ($key -notmatch '^[a-f0-9]{64}$') { throw 'Credencial invalida.' }
  $r=Invoke-RestMethod -Uri 'https://nicecatch.com.ar/panel/device/v1/claim' -Method Post -Headers @{Authorization="Bearer $key"} -MaximumRedirection 0 -TimeoutSec 15
  if ($r.ok -ne $true -or $r.code -notmatch '^nc1_[A-Za-z0-9_-]{22}$') { throw 'La vinculacion no esta disponible.' }
  Write-Host 'Envia este comando al bot @nicecatch_alertas_bot en un chat privado. Vence en 10 minutos.'
  Write-Host ('/vincular '+$r.code)
} finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr); $key=$null }
