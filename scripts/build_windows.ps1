# Build the Windows app and installer.
#
#   .\scripts\build_windows.ps1                       # unsigned unless a certificate is set
#   .\scripts\build_windows.ps1 -Pfx C:\cert.pfx -PfxPassword ...   # trusted Authenticode
#   .\scripts\build_windows.ps1 -AllowSelfSigned      # local signing test only; not publishable
#   .\scripts\build_windows.ps1 -SkipSign             # unsigned
#
# Requires Inno Setup 6+ (ISCC on PATH) and osslsigncode for signing.

[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$Python = "python",
    [string]$Pfx = "",
    [string]$PfxPassword = "",
    [switch]$SkipFrontend,
    [switch]$SkipSign,
    [switch]$AllowSelfSigned
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Pfx) { $Pfx = $env:GRIDFINANCE_SIGN_PFX }
if (-not $PfxPassword) { $PfxPassword = $env:GRIDFINANCE_SIGN_PFX_PASSWORD }

if (-not $Version) {
    $match = Select-String -Path "pyproject.toml" -Pattern '^version = "([^"]+)"$' | Select-Object -First 1
    $Version = $match.Matches[0].Groups[1].Value
}
Write-Host "Building GridFinance $Version"

$build = Join-Path $root "build\win"
$venv = Join-Path $build "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    & $Python -m venv $venv
}
& $py -m pip install -q -e ".[all]" pyinstaller pillow
if ($LASTEXITCODE -ne 0) { throw "Could not prepare the build environment." }
& $py -c "import anthropic, openai, pdfplumber, mcp, webview"
if ($LASTEXITCODE -ne 0) { throw "The [all] extras did not install; refusing to build an app without them." }

& $py scripts/make_icon.py
& $py scripts/version_info.py $Version

if (-not $SkipFrontend) {
    Push-Location frontend
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed." }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed." }
    } finally {
        Pop-Location
    }
}

Remove-Item -Recurse -Force (Join-Path $root "dist\GridFinance") -ErrorAction SilentlyContinue
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath (Join-Path $build "pyinstaller") windows\GridFinance.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$signFiles = @((Join-Path $root "dist\GridFinance\GridFinance.exe"))
# A self-signed certificate is not trusted on other machines, and Windows and browsers
# treat its signature as invalid rather than merely unknown, so releases stay unsigned
# until a CA-issued certificate is supplied. -AllowSelfSigned is only for testing this path.
$signEnabled = (-not $SkipSign) -and ($Pfx -or $AllowSelfSigned)
if ($SkipSign) {
    Write-Host "Signing skipped (-SkipSign)."
} elseif (-not $signEnabled) {
    Write-Warning "No signing certificate: building an unsigned installer. Pass -Pfx or set GRIDFINANCE_SIGN_PFX to sign with a trusted certificate."
}

if ($signEnabled) {
    $sign = @{ Files = $signFiles }
    if ($Pfx) { $sign.Pfx = $Pfx }
    if ($PfxPassword) { $sign.PfxPassword = $PfxPassword }
    if ($AllowSelfSigned) { $sign.AllowSelfSigned = $true }
    & (Join-Path $PSScriptRoot "sign_windows.ps1") @sign
    if ($LASTEXITCODE -ne 0) { throw "Signing the app failed." }
}

$iscc = (Get-Command iscc.exe -ErrorAction Stop).Source
& $iscc "/DAppVersion=$Version" "windows\GridFinance.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }

$installer = Get-ChildItem "dist\GridFinance-$Version-setup.exe" | Select-Object -First 1
if (-not $installer) { throw "The installer was not produced." }

if ($signEnabled) {
    $sign = @{ Files = @($installer.FullName) }
    if ($Pfx) { $sign.Pfx = $Pfx }
    if ($PfxPassword) { $sign.PfxPassword = $PfxPassword }
    if ($AllowSelfSigned) { $sign.AllowSelfSigned = $true }
    & (Join-Path $PSScriptRoot "sign_windows.ps1") @sign
    if ($LASTEXITCODE -ne 0) { throw "Signing the installer failed." }
}

# Stable name, so releases/latest/download/GridFinance-setup.exe always resolves to the
# newest release and the site never has to be told a version.
$stable = Join-Path $root "dist\GridFinance-setup.exe"
Copy-Item -LiteralPath $installer.FullName -Destination $stable -Force

# Only the downloadable installer is listed, matching the other release assets. The macOS
# workflow appends the DMG's line when the tag is pushed.
$hashTargets = @($stable)
$lines = foreach ($file in $hashTargets) {
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    "{0}  {1}" -f $hash.ToLower(), (Split-Path $file -Leaf)
}
Set-Content -Path (Join-Path $root "dist\SHA256SUMS.txt") -Value $lines

$appSize = (Get-ChildItem (Split-Path $signFiles[0]) -Recurse -File |
    Measure-Object Length -Sum).Sum / 1MB
Write-Host ""
Write-Host ("App:       {0}" -f $signFiles[0])
Write-Host ("Installer: {0}" -f $installer.FullName)
Write-Host ("Sizes:     {0:N0} MB app / {1:N0} MB installer" -f $appSize, ($installer.Length / 1MB))
