# Sets up tempo-conductor for MuseScore 3 on Windows: python and packages, FluidSynth, and the plugin. Safe to rerun.
param([string]$MuseScore)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # windows powershell's progress bar slows downloads a lot
[Net.ServicePointManager]::SecurityProtocol = "Tls12"
$here = $PSScriptRoot
$env:UV_PYTHON_INSTALL_DIR = "$here\.uv\python"  # everything stays in this folder: delete it to uninstall
$env:UV_CACHE_DIR = "$here\.uv\cache"

# download a zip and unpack it into $dir
function Get-Zip($url, $dir) {
    $zip = "$env:TEMP\tempo-conductor-download.zip"
    Invoke-WebRequest $url -OutFile $zip
    Expand-Archive $zip $dir -Force
    Remove-Item $zip
}

# 1. the MuseScore 3 folder
$default = "$env:ProgramFiles\MuseScore 3"
while (-not ($MuseScore -and (Test-Path "$MuseScore\bin\MuseScore3.exe"))) {
    if ($MuseScore) { Write-Host "There is no bin\MuseScore3.exe in $MuseScore" }
    $MuseScore = (Read-Host "MuseScore 3 folder (press Enter for $default)").Trim('" ')
    if (-not $MuseScore) { $MuseScore = $default }
}

# 2. python 3.11 and the packages, through uv
$uv = "$here\.uv\uv.exe"
if (-not (Test-Path $uv)) {
    Write-Host "Downloading uv..."
    Get-Zip "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" "$here\.uv"
}
if (-not (Test-Path "$here\.venv")) {
    & $uv venv --managed-python --python 3.11 "$here\.venv"
    if ($LASTEXITCODE) { throw "Could not create the python environment" }
}
& $uv pip install --python "$here\.venv\Scripts\python.exe" kivy mido numpy pyfluidsynth
if ($LASTEXITCODE) { throw "Could not install the python packages" }

# 3. FluidSynth, the synth library pyfluidsynth drives
$fs = "$here\fluidsynth"
if (-not (Get-ChildItem $fs -Recurse -Filter "libfluidsynth*.dll" -ErrorAction SilentlyContinue)) {
    Write-Host "Downloading FluidSynth..."
    Get-Zip "https://github.com/FluidSynth/fluidsynth/releases/download/v2.6.3/fluidsynth-v2.6.3-win10-x64-cpp11.zip" $fs
}

# 4. config.json for sound.py: the FluidSynth folder, and MuseScore's own soundfont (else sound.py downloads one)
$config = @{ fluidsynth = (Get-ChildItem $fs -Recurse -Filter "libfluidsynth*.dll")[0].DirectoryName }
$soundfont = "$MuseScore\sound\MuseScore_General.sf3"
if (Test-Path $soundfont) { $config.soundfont = $soundfont }
[IO.File]::WriteAllText("$here\config.json", ($config | ConvertTo-Json))

# 5. the plugin into MuseScore's plugins folder, with this folder's python and scripts filled in
$qml = [IO.File]::ReadAllText("$here\musescore\ConductTempo.qml")
$qml = $qml.Replace('text: "python"', "text: `"$("$here\.venv\Scripts\pythonw.exe" -replace '\\', '/')`"")
$qml = $qml.Replace('text: filePath + "/.."', "text: `"$($here -replace '\\', '/')`"")
$plugin = "$MuseScore\plugins\ConductTempo.qml"
$tmp = "$env:TEMP\ConductTempo.qml"
[IO.File]::WriteAllText($tmp, $qml)
try { Copy-Item $tmp $plugin -Force }
catch {  # Program Files needs admin rights
    Write-Host "Copying the plugin into $MuseScore\plugins needs admin rights: please allow it in the window that opens."
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile -Command Copy-Item '$tmp' '$plugin' -Force"
}
if (-not (Test-Path $plugin) -or [IO.File]::ReadAllText($plugin) -ne $qml) { throw "Could not copy the plugin to $plugin" }

# 6. MuseScore's settings: enable the plugin, and don't expand repeats in exported MIDI (so beats match the score)
if (Get-Process MuseScore3 -ErrorAction SilentlyContinue) {
    Write-Host "`nMuseScore is open, so its settings were left alone. In MuseScore:"
    Write-Host "  Plugins > Plugin Manager: tick ConductTempo"
    Write-Host "  Edit > Preferences > Export > MIDI: untick Expand repeats"
} else {
    $xmlPath = "$env:LOCALAPPDATA\MuseScore\MuseScore3\plugins.xml"
    New-Item -ItemType Directory -Force (Split-Path $xmlPath) | Out-Null
    $xml = if (Test-Path $xmlPath) { [xml][IO.File]::ReadAllText($xmlPath) } else { [xml]'<museScore version="3.02"/>' }
    $pluginPath = $plugin -replace '\\', '/'
    $entry = @($xml.SelectNodes("/museScore/Plugin")) | Where-Object { $_.path -eq $pluginPath } | Select-Object -First 1
    if (-not $entry) {
        $entry = $xml.DocumentElement.AppendChild($xml.CreateElement("Plugin"))
        $fields = [ordered]@{ path = $pluginPath; load = "1"
            version = [regex]::Match($qml, 'version: "(.*?)"').Groups[1].Value
            description = [regex]::Match($qml, 'description: "(.*?)"').Groups[1].Value }
        foreach ($k in $fields.Keys) { $entry.AppendChild($xml.CreateElement($k)).InnerText = $fields[$k] }
    }
    $entry.SelectSingleNode("load").InnerText = "1"
    $xml.Save($xmlPath)

    $ini = "$env:APPDATA\MuseScore\MuseScore3.ini"  # qt keeps io/midi/expandRepeats as [io] midi\expandRepeats
    New-Item -ItemType Directory -Force (Split-Path $ini) | Out-Null
    $text = if (Test-Path $ini) { [IO.File]::ReadAllText($ini) } else { "" }
    $text = $text -replace '(?m)^midi\\expandRepeats=.*\n?', ''
    if ($text -match '(?m)^\[io\]') { $text = $text -replace '(?m)^\[io\](?=\r?$)', "`$0`r`nmidi\expandRepeats=false" }
    else { $text += "`r`n[io]`r`nmidi\expandRepeats=false`r`n" }
    [IO.File]::WriteAllText($ini, $text)
}
Write-Host "`nDone. In MuseScore, open a score, then Plugins > Conduct Tempo."
