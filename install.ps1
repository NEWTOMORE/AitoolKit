<#
.SYNOPSIS
    AI Toolkit v0.1.0 - Portable Windows Installer (No AI Models Bundled)
#>

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  AI Toolkit v0.1.0 - Portable Windows Installer" -ForegroundColor Cyan
Write-Host "  (No AI Models Bundled - Download models on demand)" -ForegroundColor DarkCyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

$SourceDir = $PSScriptRoot.TrimEnd('\')
$inputPath = Read-Host "Install directory [Press Enter for: $SourceDir]"
if ([string]::IsNullOrWhiteSpace($inputPath)) {
    $InstallDir = $SourceDir
} else {
    $InstallDir = [System.IO.Path]::GetFullPath($inputPath.Trim().Trim('"')).TrimEnd('\')
}

Write-Host ""
Write-Host "[1/8] Target install directory: $InstallDir" -ForegroundColor Yellow

if ($InstallDir.ToLowerInvariant() -ne $SourceDir.ToLowerInvariant()) {
    Write-Host "      Copying toolkit files to $InstallDir (excluding models & venvs)..." -ForegroundColor Gray
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    $xd = @(
        "$SourceDir\.git",
        "$SourceDir\dist",
        "$SourceDir\tools\shared_env",
        "$SourceDir\tools\story_voice_env",
        "$SourceDir\tools\python",
        "$SourceDir\tools\uv_tools",
        "$SourceDir\tools\uv_cache",
        "$SourceDir\tools\realesrgan\models",
        "__pycache__"
    )
    $xf = @("*.gguf", "*.safetensors", "*.onnx", "*.ckpt", "*.pt", "*.pth", "*.bin", "*.param", "*.db", "*.pyc", "projects.json")
    $rcArgs = @($SourceDir, $InstallDir, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/XD") + $xd + @("/XF") + $xf
    & robocopy @rcArgs | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed with exit code $LASTEXITCODE"
    }
}

Write-Host "[2/8] Ensuring models & config directory layout..." -ForegroundColor Yellow
foreach ($rel in @("models\ollama", "models\sd", "models\3d", "models\voice", "models\staging", "config")) {
    New-Item -ItemType Directory -Path (Join-Path $InstallDir $rel) -Force | Out-Null
}

Write-Host "[3/8] Writing portable config\mcp_config.json..." -ForegroundColor Yellow
$mcpCfg = [ordered]@{
    mcpServers = [ordered]@{
        blender = [ordered]@{
            command = (Join-Path $InstallDir "bin\ai-blender-mcp.bat")
            args    = @()
        }
        "ai-toolkit" = [ordered]@{
            command = (Join-Path $InstallDir "bin\ai-toolkit-mcp.bat")
            args    = @()
        }
    }
}
$mcpJson = $mcpCfg | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText((Join-Path $InstallDir "config\mcp_config.json"), $mcpJson + "`r`n", [System.Text.UTF8Encoding]::new($false))

Write-Host "[4/8] Checking uv package manager..." -ForegroundColor Yellow
function Find-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $localUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $localUv) { return $localUv }
    $cargoUv = Join-Path $env:USERPROFILE ".cargo\bin\uv.exe"
    if (Test-Path $cargoUv) { return $cargoUv }
    return $null
}

$uvExe = Find-Uv
if (-not $uvExe) {
    Write-Host "      uv not found — installing uv from astral.sh..." -ForegroundColor Gray
    Invoke-RestMethod "https://astral.sh/uv/install.ps1" | Invoke-Expression
    $env:Path = "$(Join-Path $env:USERPROFILE '.local\bin');$(Join-Path $env:USERPROFILE '.cargo\bin');$env:Path"
    $uvExe = Find-Uv
    if (-not $uvExe) {
        throw "Failed to locate uv.exe after installation."
    }
}
Write-Host "      Using uv: $uvExe" -ForegroundColor Gray

Write-Host "[5/8] Installing portable Python 3.12 via uv..." -ForegroundColor Yellow
$env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir "tools\python"
New-Item -ItemType Directory -Path $env:UV_PYTHON_INSTALL_DIR -Force | Out-Null
& $uvExe python install 3.12
if ($LASTEXITCODE -ne 0) { throw "uv python install 3.12 failed (exit $LASTEXITCODE)" }

Write-Host "[6/8] Creating shared_env & installing Python dependencies..." -ForegroundColor Yellow
$sharedEnv = Join-Path $InstallDir "tools\shared_env"
$envPython = Join-Path $sharedEnv "Scripts\python.exe"
if (-not (Test-Path $envPython)) {
    & $uvExe venv $sharedEnv --python 3.12 --seed
    if ($LASTEXITCODE -ne 0) { throw "uv venv creation failed (exit $LASTEXITCODE)" }
}
$reqFile = Join-Path $InstallDir "requirements.txt"
& $uvExe pip install --python $envPython -r $reqFile
if ($LASTEXITCODE -ne 0) { throw "uv pip install failed (exit $LASTEXITCODE)" }

Write-Host "[7/8] Adding bin folder to User PATH & creating Desktop shortcut..." -ForegroundColor Yellow
$binDir = Join-Path $InstallDir "bin"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$pathParts = @()
if ($userPath) {
    $pathParts = $userPath -split ';' | Where-Object { $_ -and $_.Trim() -ne '' }
}
$alreadyInPath = $pathParts | Where-Object { $_.TrimEnd('\').ToLowerInvariant() -eq $binDir.ToLowerInvariant() }
if (-not $alreadyInPath) {
    $newUserPath = (@($pathParts) + $binDir) -join ';'
    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    $env:Path = "$binDir;$env:Path"
    Write-Host "      Added to User PATH: $binDir" -ForegroundColor Gray
} else {
    Write-Host "      Already on User PATH: $binDir" -ForegroundColor Gray
}

try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    if ($desktop -and (Test-Path $desktop)) {
        $lnkPath = Join-Path $desktop "AI Toolkit Hub.lnk"
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($lnkPath)
        $sc.TargetPath = Join-Path $InstallDir "AI_Toolkit_Hub.bat"
        $sc.WorkingDirectory = $InstallDir
        $ico = Join-Path $InstallDir "config\ai_toolkit.ico"
        if (Test-Path $ico) { $sc.IconLocation = $ico }
        $sc.Description = "Launch AI Toolkit Hub"
        $sc.Save()
        Write-Host "      Desktop shortcut created: $lnkPath" -ForegroundColor Gray
    }
} catch {
    Write-Warning "Could not create Desktop shortcut: $($_.Exception.Message)"
}

Write-Host "[8/8] Verifying installation (ai-status.bat)..." -ForegroundColor Yellow
Write-Host ""
& cmd /c "`"$(Join-Path $binDir 'ai-status.bat')`""

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  Installation Complete!" -ForegroundColor Green
Write-Host "  - Open AI Toolkit Hub from your Desktop or AI_Toolkit_Hub.bat" -ForegroundColor Green
Write-Host "  - Download models on demand via Model Library inside the Hub" -ForegroundColor Green
Write-Host "    (or run bin\install-models-after-game.bat)" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""

$launch = Read-Host "Launch AI Toolkit Hub now? [Y/n]"
if ([string]::IsNullOrWhiteSpace($launch) -or $launch.Trim().ToLowerInvariant() -in @("y", "yes")) {
    Start-Process -FilePath (Join-Path $InstallDir "AI_Toolkit_Hub.bat") -WorkingDirectory $InstallDir
}
