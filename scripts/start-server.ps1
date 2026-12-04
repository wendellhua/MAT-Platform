$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
uv run --package mat-server uvicorn mat_server.main:app --host 127.0.0.1 --port 8000 --workers 1
