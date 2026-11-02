param([switch]$Tunnel)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if (-not (Test-Path -LiteralPath '.env')) { throw 'Execute python scripts/setup.py primeiro.' }
    docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE -ne 0) { throw 'Inicie Docker Desktop e confirme que o engine está funcionando.' }
    docker compose --env-file .env -f infra/compose.yaml up --build -d
    if ($LASTEXITCODE -ne 0) { throw 'Falha na inicialização. Consulte logs de migrate/api.' }
    if ($Tunnel) {
        docker compose --env-file .env -f infra/compose.yaml --profile tunnel up -d tunnel
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao iniciar túnel.' }
    }
    Write-Output 'API em http://localhost:8000. Configure login VTEX conforme docs/operations.md.'
} finally { Pop-Location }
