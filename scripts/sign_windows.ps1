# Sign Windows executables with Authenticode.
#
# A trusted signature needs a code-signing certificate from a public CA (OV/EV) in a PFX:
#   .\scripts\build_windows.ps1 -Pfx C:\certs\gridfinance.pfx -PfxPassword $env:SIGN_PASSWORD
# With no certificate there is nothing to sign with. -AllowSelfSigned creates a development
# certificate under build\win\signing for local testing only; Windows on another machine
# treats an untrusted signature as invalid, so signing with one fails unless that switch is
# passed.

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string[]]$Files,
    [string]$Pfx,
    [string]$PfxPassword,
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [switch]$AllowSelfSigned
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

if (-not $Pfx) { $Pfx = $env:GRIDFINANCE_SIGN_PFX }
if (-not $PfxPassword) { $PfxPassword = $env:GRIDFINANCE_SIGN_PFX_PASSWORD }

if (-not $Pfx) {
    if (-not $AllowSelfSigned) {
        throw "No signing certificate. Pass -Pfx/-PfxPassword, or -AllowSelfSigned for an untrusted development signature."
    }
    $signDir = Join-Path $root "build\win\signing"
    New-Item -ItemType Directory -Force -Path $signDir | Out-Null
    $Pfx = Join-Path $signDir "GridFinance-dev.pfx"
    $pwFile = Join-Path $signDir "password.txt"
    if (-not (Test-Path $Pfx)) {
        if (-not $PfxPassword) {
            $bytes = New-Object byte[] 24
            [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
            $PfxPassword = [Convert]::ToBase64String($bytes)
            Set-Content -Path $pwFile -Value $PfxPassword -NoNewline
        }
        Write-Host "Creating a development code-signing certificate (untrusted outside this machine)."
        $cert = New-SelfSignedCertificate -Type CodeSigningCert `
            -Subject "CN=Yong Zhao, O=GridFinance" `
            -CertStoreLocation Cert:\CurrentUser\My `
            -KeyExportPolicy Exportable -KeyUsage DigitalSignature `
            -NotAfter (Get-Date).AddYears(3)
        $secure = ConvertTo-SecureString -String $PfxPassword -Force -AsPlainText
        Export-PfxCertificate -Cert $cert -FilePath $Pfx -Password $secure | Out-Null
        Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)" -Force
    } elseif (-not $PfxPassword) {
        if (-not (Test-Path $pwFile)) { throw "A password is required for $Pfx." }
        $PfxPassword = Get-Content -Path $pwFile -Raw
    }
    Write-Warning "This is a self-signed development signature: Windows will not trust it on other machines and SmartScreen will still warn."
}

$ossl = (Get-Command osslsigncode.exe -ErrorAction Stop).Source

foreach ($file in $Files) {
    if (-not (Test-Path -LiteralPath $file)) { throw "Not found: $file" }
    $signed = "$file.signed"
    $base = @("sign", "-pkcs12", $Pfx, "-pass", $PfxPassword,
              "-n", "GridFinance", "-i", "https://github.com/YZhao196/GridFinance",
              "-h", "sha256")
    $withTs = $base + @("-t", $TimestampUrl, "-in", $file, "-out", $signed)
    & $ossl @withTs
    if ($LASTEXITCODE -ne 0 -and $TimestampUrl) {
        Write-Warning "Timestamping failed; signing without a timestamp."
        $noTs = $base + @("-in", $file, "-out", $signed)
        & $ossl @noTs
    }
    if ($LASTEXITCODE -ne 0) { throw "Signing failed for $file." }
    Move-Item -LiteralPath $signed -Destination $file -Force
    $sig = Get-AuthenticodeSignature -LiteralPath $file
    Write-Host ("Signed {0}: {1}" -f $file, $sig.Status)
    if ($sig.Status -ne "Valid") {
        if ($AllowSelfSigned) {
            Write-Warning ("Self-signed development signature ({0}): {1} Do not publish this build." -f $sig.Status, $sig.StatusMessage)
        } else {
            throw ("The signature on {0} is not trusted ({1}): {2}" -f $file, $sig.Status, $sig.StatusMessage)
        }
    }
}
