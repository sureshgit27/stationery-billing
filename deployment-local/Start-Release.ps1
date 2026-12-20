$ErrorActionPreference = "Stop"
$releaseDir = $PSScriptRoot
$backend = Join-Path (Split-Path $releaseDir -Parent) "backend"
$python = Join-Path $backend "venv\Scripts\python.exe"
$configPath = Join-Path $releaseDir "release-config.json"
$secretPath = Join-Path $env:LOCALAPPDATA "StationeryBilling\auth-secret.dpapi"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Backend virtual environment not found." }
if (!(Test-Path -LiteralPath $configPath -PathType Leaf)) { throw "Run Prepare-Release.ps1 first." }
if (!(Test-Path -LiteralPath $secretPath -PathType Leaf)) { throw "Protected signing key missing; do not replace it blindly." }
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
if ($config.build -notmatch '^build-[a-f0-9]{32}$') { throw "Invalid release build directory." }
$build = Join-Path $releaseDir $config.build
# Launch this script in its own PowerShell process; settings belong to this process and its Python child.
$env:STATIONERY_GST_PRICE_MODE = $config.price_mode
$env:STATIONERY_SHOP_STATE_CODE = $config.state_code
$secure = ConvertTo-SecureString -String (Get-Content -LiteralPath $secretPath -Raw)
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $env:STATIONERY_AUTH_SECRET = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
try {
    & $python -B (Join-Path $releaseDir "release_runtime.py") serve --backend "$backend" --dist "$build"
    $exitCode = $LASTEXITCODE
} finally {
    Remove-Item Env:STATIONERY_AUTH_SECRET -ErrorAction SilentlyContinue
}
exit $exitCode
