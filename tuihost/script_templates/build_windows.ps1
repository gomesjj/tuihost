<#
TEMPLATE: build a TUI application as a Windows app with TUI Host.

Copy this script into the repository of the TUI application (the "build
application") and edit the "Application" block below. Run it there, in
PowerShell on Windows:

    .\build_windows.ps1                              # online: tuihost from PyPI
    $env:WHEELHOUSE = "C:\wheelhouse"; .\build_windows.ps1   # offline

The result is a standalone folder, <OutputDir>\<slug>.dist\<slug>.exe, ready to
be packaged (an MSIX/installer is not made here).

Settings (environment variables):
    PYTHON            interpreter for the build venv (default: python)
    GHOSTTY_ZIP       libghostty-vt release zip (default: from WHEELHOUSE, else download)
    TUIHOST_VERSION   tuihost requirement, e.g. "tuihost==0.2.0" (default: latest)

Signing (default: unsigned; Windows SmartScreen warns about unsigned apps):
    SIGN_PFX          Authenticode certificate (.pfx)
    SIGN_PASSWORD     its password
    SIGN_THUMBPRINT   alternatively, a certificate in the Windows store / on a token
    SIGNTOOL          path to signtool.exe (Windows SDK), if not on PATH

A wheelhouse is made, on a machine with internet and the same Windows/Python, with:
    python -m tuihost.wheelhouse C:\wheelhouse --app <this checkout>
#>
$ErrorActionPreference = "Stop"

# ---- Application: edit these -------------------------------------------------
$AppName    = "My TUI"                 # window title / product name
$Package    = "my_tui"                 # the application's Python package
$Entry      = "my_tui\gui.py"          # GUI entry script (calls tuihost.bundle.run)
$AppVersion = if ($env:APP_VERSION) { $env:APP_VERSION } else { "1.0" }
$Icon       = "assets\my-tui.ico"      # optional: skipped when the file is missing
$OutputDir  = "dist-windows"
# ------------------------------------------------------------------------------

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $ScriptDir ".venv-windows"
$Py = Join-Path $VenvDir "Scripts\python.exe"
$TuihostReq = if ($env:TUIHOST_VERSION) { $env:TUIHOST_VERSION } else { "tuihost" }

function Invoke-Checked {
    # Each element is passed to the program as one argument, spaces included
    # (the quotes in the error message below are only for display).
    $Exe = $args[0]
    $Rest = @($args | Select-Object -Skip 1)
    & $Exe @Rest
    if ($LASTEXITCODE -ne 0) {
        $Shown = ($args | ForEach-Object { if ("$_" -match '\s') { "`"$_`"" } else { "$_" } }) -join ' '
        throw "failed (exit code $LASTEXITCODE; the reason is in the output above): $Shown"
    }
}

if (-not (Test-Path $Py)) {
    $Base = if ($env:PYTHON) { $env:PYTHON } else { "python" }
    Invoke-Checked $Base -m venv $VenvDir
}

if ($env:WHEELHOUSE) {
    Write-Host "Installing from wheelhouse $($env:WHEELHOUSE) (offline)..."
    $Offline = @("--no-index", "--find-links", $env:WHEELHOUSE)
    Invoke-Checked $Py -m pip install --quiet --prefer-binary @Offline --upgrade pip setuptools wheel
    Invoke-Checked $Py -m pip install --quiet --prefer-binary @Offline --no-build-isolation -e $ScriptDir
    Invoke-Checked $Py -m pip install --quiet --prefer-binary @Offline --upgrade "$TuihostReq[build]"
    if (-not $env:GHOSTTY_ZIP) {
        $Zip = Get-ChildItem (Join-Path $env:WHEELHOUSE "ghostty") -Filter "ghostty-vt-*.zip" |
            Select-Object -Last 1
        if (-not $Zip) { throw "no ghostty\ghostty-vt-*.zip in $($env:WHEELHOUSE)" }
        $env:GHOSTTY_ZIP = $Zip.FullName
    }
} else {
    Write-Host "Installing dependencies and tuihost..."
    Invoke-Checked $Py -m pip install --quiet --upgrade pip
    Invoke-Checked $Py -m pip install --quiet --prefer-binary -e $ScriptDir
    Invoke-Checked $Py -m pip install --quiet --prefer-binary --upgrade "$TuihostReq[build]"
}

if ($env:GHOSTTY_ZIP) {
    Invoke-Checked $Py -m tuihost.fetch_libghostty --zip $env:GHOSTTY_ZIP
} else {
    Invoke-Checked $Py -m tuihost.fetch_libghostty
}

$BuildArgs = @()
if (Test-Path (Join-Path $ScriptDir $Icon)) { $BuildArgs += @("--icon", (Join-Path $ScriptDir $Icon)) }
if ($env:SIGNTOOL) { $BuildArgs += @("--signtool", $env:SIGNTOOL) }
if ($env:SIGN_PFX) {
    $BuildArgs += @("--windows-sign-pfx", $env:SIGN_PFX)
    # tuihost.build reads the certificate password from this variable.
    if ($env:SIGN_PASSWORD) { $env:TUIHOST_WINDOWS_SIGN_PASSWORD = $env:SIGN_PASSWORD }
} elseif ($env:SIGN_THUMBPRINT) {
    $BuildArgs += @("--windows-sign-thumbprint", $env:SIGN_THUMBPRINT)
}

Set-Location $ScriptDir
# Compile the package from this source tree (not via the editable-install hook).
$env:PYTHONPATH = $ScriptDir
Invoke-Checked $Py -m tuihost.build $Entry `
    --name $AppName `
    --package $Package `
    --version $AppVersion `
    --output-dir $OutputDir `
    @BuildArgs

Write-Host "Done: $ScriptDir\$OutputDir"
