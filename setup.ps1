param(
    [switch]$NoPause,
    [string]$DesktopDir = ""
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Here

Write-Host ""
Write-Host "Dot assistant - setup for this PC"
Write-Host "================================="
Write-Host "This helper does 3 things:"
Write-Host "  1. Makes the Python environment and installs the needed packages."
Write-Host "  2. Asks for your free Groq key and saves it."
Write-Host "  3. Makes a 'Dot Assistant' shortcut on your Desktop."
Write-Host ""

function Find-Python {
    $candidates = @()
    foreach ($name in @("py", "python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { $candidates += $cmd.Source }
    }
    foreach ($path in @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles\Python*", "${env:ProgramFiles(x86)}\Python*")) {
        foreach ($dir in (Get-ChildItem -Path $path -Directory -ErrorAction SilentlyContinue)) {
            $exe = Join-Path $dir.FullName "python.exe"
            if (Test-Path $exe) { $candidates += $exe }
        }
    }
    foreach ($exe in ($candidates | Select-Object -Unique)) {
        try {
            $version = & $exe -c "import sys; print(sys.version_info.major, sys.version_info.minor)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $version) {
                $parts = $version.Trim().Split(" ")
                if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 9) {
                    return $exe
                }
            }
        } catch { }
    }
    return $null
}

# 1. Python environment
$python = Find-Python
if (-not $python) {
    Write-Host "Python was not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/"
    Write-Host "During install, tick 'Add python.exe to PATH'. Then run setup.cmd again."
    if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}
$pyVersion = (& $python --version) 2>&1
Write-Host "Found $pyVersion."

$venvPython = Join-Path $Here ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "Making the Python environment (.venv)..."
    & $python -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        Write-Host "Could not make the Python environment."
        if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
        exit 1
    }
} else {
    Write-Host "The Python environment (.venv) already exists. Skipping this step."
}

$packages = @("pystray", "sounddevice", "pillow", "numpy")
$ok = $false
for ($try = 1; $try -le 3; $try++) {
    Write-Host "Installing packages (try $try of 3). This can take a few minutes..."
    & $venvPython -m pip install --disable-pip-version-check --timeout 30 --retries 2 --upgrade @packages
    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ok) {
    Write-Host "Package install failed. Check your internet and run setup.cmd again."
    if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}
$check = & $venvPython -c "import pystray, sounddevice, PIL, numpy; print('ok')" 2>&1
if ($check -notmatch "ok") {
    Write-Host "Some packages are missing: $check"
    if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}
Write-Host "Packages are ready."

# 2. Groq key
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here "set_key.ps1") -NoPause
if ($LASTEXITCODE -ne 0) {
    if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}

# 3. Desktop shortcut
$desktop = $DesktopDir
if ($desktop -eq "") { $desktop = [Environment]::GetFolderPath("Desktop") }
try {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $desktop "Dot Assistant.lnk"))
    $shortcut.TargetPath = Join-Path $Here "run.cmd"
    $shortcut.WorkingDirectory = $Here
    $shortcut.WindowStyle = 7
    $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
    $shortcut.Description = "Dot Assistant"
    $shortcut.Save()
    Write-Host "Desktop shortcut 'Dot Assistant' made."
} catch {
    Write-Host "Could not make the Desktop shortcut: $($_.Exception.Message)"
    Write-Host "You can start the app by double-clicking run.cmd in this folder."
}

Write-Host ""
Write-Host "Setup is done. Double-click 'Dot Assistant' on your Desktop to start."
if (-not $NoPause) {
    $answer = Read-Host "Start Dot Assistant now? (y/n)"
    if ($answer -match "^[Yy]") {
        Start-Process -FilePath (Join-Path $Here "run.cmd") -WorkingDirectory $Here
    }
}
exit 0
