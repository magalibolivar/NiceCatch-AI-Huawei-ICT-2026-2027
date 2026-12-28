$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
try {
  $payload=[Console]::In.ReadToEnd()
  if([Text.Encoding]::UTF8.GetByteCount($payload) -gt 12288){throw 'Invalid batch'}
  $b=$payload|ConvertFrom-Json
  if($b.device_id -ne 'nicecatch-sim-001' -or $b.batch_id -notmatch '^[a-f0-9]{32}$'){throw 'Invalid virtual device'}
  $p=Join-Path $env:LOCALAPPDATA 'NiceCatchDevice\device.dpapi'
  $secure=(Get-Content -LiteralPath $p -Raw).Trim()|ConvertTo-SecureString
  $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
  try {
    $key=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    if($key -notmatch '^[a-f0-9]{64}$'){throw 'Invalid device credential'}
    $r=Invoke-WebRequest -Uri 'https://nicecatch.com.ar/panel/device/v1/simulation' -Method Post -Headers @{Authorization="Bearer $key"} -ContentType 'application/json' -Body $payload -MaximumRedirection 0 -TimeoutSec 30 -SkipHttpErrorCheck
    if($r.StatusCode -ne 200){@{ok=$false;http=[int]$r.StatusCode}|ConvertTo-Json -Compress;exit 1}
    $j=$r.Content|ConvertFrom-Json
    if($j.ok -ne $true -or $j.stored -ne $true -or $j.virtual -ne $true -or $j.external_notifications -ne 0 -or $j.device_id -ne $b.device_id -or $j.batch_id -ne $b.batch_id -or $j.scenario -ne $b.scenario){throw 'Invalid receipt'}
    $j | ConvertTo-Json -Depth 8 -Compress
  } finally {[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr);$key=$null}
} catch {@{ok=$false;error='No se pudo confirmar el lote virtual'}|ConvertTo-Json -Compress;exit 1}
