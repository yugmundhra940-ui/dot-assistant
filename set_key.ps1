param(
    [switch]$NoPause,
    [string]$EnvPath = ""
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($EnvPath -eq "") { $EnvPath = Join-Path $Here ".env" }

Write-Host ""
Write-Host "Dot assistant - save your free Groq key"
Write-Host "======================================="
Write-Host "Get a free key at https://console.groq.com/keys (no card needed)."

function Test-Key([string]$Key) {
    try {
        $headers = @{ Authorization = "Bearer $Key" }
        $null = Invoke-RestMethod -Uri "https://api.groq.com/openai/v1/models" -Headers $headers -TimeoutSec 15
        return $true
    } catch {
        return $false
    }
}

function Read-Key {
    $secure = Read-Host "Paste your Groq key" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

$oldKey = ""
if (Test-Path $EnvPath) {
    foreach ($line in Get-Content $EnvPath) {
        if ($line -match "^\s*GROQ_API_KEY\s*=\s*(.+)\s*$") {
            $oldKey = $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
}

$key = ""
if ($oldKey -ne "") {
    if (Test-Key $oldKey) {
        Write-Host "A good key is already saved. Press Enter to keep it, or paste a new key."
        $secure = Read-Host "Groq key (Enter to keep the old one)" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $key = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        if ($key -eq "") { $key = $oldKey }
    } else {
        Write-Host "The saved key did not work. Please paste a good key."
    }
}

$tries = 0
while (-not (Test-Key $key)) {
    if ($key -ne "") {
        Write-Host "That key did not work. Check it and try again."
        $tries++
        if ($tries -ge 3) {
            Write-Host "Too many bad keys. Setup stopped."
            if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
            exit 1
        }
    }
    $key = (Read-Key).Trim()
    if ($key -eq "" -and $oldKey -ne "" -and (Test-Key $oldKey)) { $key = $oldKey }
}

$lines = @()
$lines += "GROQ_API_KEY=$key"
$lines += "GROQ_STT_MODEL=whisper-large-v3"
$lines += "GROQ_AGENT_MODEL=openai/gpt-oss-20b"
Set-Content -Path $EnvPath -Value $lines -Encoding ASCII

Write-Host "Key saved in .env"
if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null }
exit 0
