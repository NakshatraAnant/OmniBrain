# Stop every locally running OMNIBRAIN service process (launcher, API, worker, sandbox, bridge gateway, web server).
# Matches only this repository's processes (never other apps on the machine).
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'omnibrain_worker|omnibrain_api|sandbox_service|omnibrain_bridge|scripts.dev\.py|Omnibrain\\apps\\web' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "stopped $($_.ProcessId)" }
