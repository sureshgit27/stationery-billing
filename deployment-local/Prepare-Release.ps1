$ErrorActionPreference = "Stop"
$releaseDir = $PSScriptRoot
$projectRoot = Split-Path $releaseDir -Parent
$backend = Join-Path $projectRoot "backend"
$frontend = Join-Path $projectRoot "frontend-v1"
$python = Join-Path $backend "venv\Scripts\python.exe"
$configPath = Join-Path $releaseDir "release-config.json"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Backend virtual environment not found." }
if (!(Test-Path -LiteralPath (Join-Path $frontend "package.json") -PathType Leaf)) { throw "Frontend installation not found." }
if (Test-Path -LiteralPath $configPath) { throw "Release already configured. Use Start-Release.ps1; no existing config overwritten." }
$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$mode = (Read-Host "Existing GST price mode (inclusive or exclusive)").Trim().ToLowerInvariant()
if ($mode -notin @("inclusive", "exclusive")) { throw "Enter your actual existing price mode." }
$state = (Read-Host "Existing two-digit shop state code").Trim()
if ($state -notmatch '^(?!00)[0-9]{2}$') { throw "Enter your actual existing shop state code." }

$buildName = "build-" + [guid]::NewGuid().ToString("N")
$build = Join-Path $releaseDir $buildName
Push-Location $frontend
try {
    & $npm run test
    if ($LASTEXITCODE -ne 0) { throw "Frontend tests failed." }
    & $npm run build -- --base=/shop/ --outDir "$build"
    if ($LASTEXITCODE -ne 0) { throw "Production build failed." }
} finally { Pop-Location }
& $python -B (Join-Path $releaseDir "release_runtime.py") check-build --dist "$build"
if ($LASTEXITCODE -ne 0) { throw "Release build validation failed." }

# Only this Windows user on this computer can decrypt the stored credential.
# Never print or write the raw secret; keep it outside the project folder.
$privateDir = Join-Path $env:LOCALAPPDATA "StationeryBilling"
$secretPath = Join-Path $privateDir "auth-secret.dpapi"
New-Item -ItemType Directory -Path $privateDir -Force | Out-Null
if (!(Test-Path -LiteralPath $secretPath)) {
    $secret = & $python -c "import secrets; print(secrets.token_hex(32))"
    if ($LASTEXITCODE -ne 0 -or $secret -notmatch '^[0-9a-fA-F]{64}$') { throw "Failed to generate authentication key." }
    $encrypted = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString $secret -AsPlainText -Force)
    # CreateNew prevents replacing a concurrently generated persistent key.
    $stream = [System.IO.File]::Open($secretPath, [System.IO.FileMode]::CreateNew)
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($encrypted)
        $stream.Write($bytes, 0, $bytes.Length)
    } finally {
        $stream.Dispose()
        Remove-Variable secret -ErrorAction SilentlyContinue
    }
    Write-Host "PASS: New Windows-user protected authentication key created; old sessions must log in again."
} else {
    Write-Host "PASS: Existing protected authentication key retained."
}
[ordered]@{ price_mode = $mode; state_code = $state; build = $buildName } |
    ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
Write-Host "LOCAL RELEASE PREPARED"
Write-Host "No database records changed. Run Start-Release.ps1 after backing up and stopping old billing servers."
