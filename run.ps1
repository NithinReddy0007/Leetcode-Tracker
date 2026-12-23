$ErrorActionPreference = 'Stop'

python -c "import fastapi, ortools, sqlalchemy, uvicorn" *> $null
if ($LASTEXITCODE -ne 0) {
    python -m pip install -r backend\requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if (-not (Test-Path frontend\node_modules)) {
    npm --prefix frontend install
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

python -m uvicorn backend.app.api:app --host 127.0.0.1 --port 8000
