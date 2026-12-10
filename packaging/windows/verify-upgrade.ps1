param([string]$Previous, [string]$Setup, [string]$Version)
$ErrorActionPreference = "Stop"
$env:QT_QPA_PLATFORM = "offscreen"
$env:SUMO_HOME = "$env:RUNNER_TEMP\sumo-inexistente"
$reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\VanLinux.HCNetTransport"
$root = Join-Path $env:LOCALAPPDATA "Programs\HCNet Transport"
if ($Previous -eq "3.6.0") {
    $root = Join-Path $env:RUNNER_TEMP "HCNet ruta personalizada"
}
$shortcut = Join-Path ([Environment]::GetFolderPath("Programs")) "HCNet Transport.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "HCNet Transport.lnk"
$shell = New-Object -ComObject WScript.Shell
function Install($File, $Arguments = "/S", $Expected = 0) {
    $process = Start-Process $File -ArgumentList $Arguments -Wait -PassThru
    if ($process.ExitCode -ne $Expected) {
        throw "Instalador: resultado $($process.ExitCode), esperado $Expected."
    }
}
function Assert-Registration($ExpectedVersion) {
    $registered = Get-ItemProperty $reg
    if ($registered.DisplayVersion -ne $ExpectedVersion -or $registered.InstallLocation -ne $root) {
        throw "Versión o ubicación registrada incorrecta: $($registered | Out-String)"
    }
    foreach ($link in @($shortcut, $desktop)) {
        if (!(Test-Path $link)) { throw "Falta el acceso directo: $link" }
        if ($shell.CreateShortcut($link).TargetPath -ne "$root\HCNet Transport.exe") {
            throw "Acceso directo incorrecto: $link"
        }
        if ($shell.CreateShortcut($link).IconLocation -notlike "*HCNet.ico*") {
            throw "Falta el icono: $link"
        }
    }
}
function App-Processes {
    @(Get-Process pythonw -ErrorAction SilentlyContinue |
        Where-Object Path -eq "$root\runtime\pythonw.exe")
}
function Open-App {
    $process = Start-Process "$root\HCNet Transport.exe" -PassThru
    if (!$process.WaitForExit(10000) -or $process.ExitCode) { throw "Falló el lanzador." }
    for ($i=0; $i -lt 15; $i++) {
        if (App-Processes) { return }
        Start-Sleep -Seconds 1
    }
    throw "El lanzador no inició HCNet."
}
if ($Previous -ne "clean") {
    $name = "HCNet_Transport_${Previous}_Windows11_x64.exe"
    $old = Join-Path $env:RUNNER_TEMP $name
    curl.exe --fail --silent --show-error --location --retry 3 "https://github.com/VanLinux/hcnet-transport/releases/download/v$Previous/$name" -o $old
    if ($LASTEXITCODE) { throw "No se pudo descargar el instalador histórico." }
    $history = Get-Content packaging/windows/legacy-files.json -Raw | ConvertFrom-Json
    if ((Get-FileHash $old).Hash.ToLowerInvariant() -ne $history.sha256.PSObject.Properties[$Previous].Value) {
        throw "El instalador histórico no coincide con su inventario."
    }
    Install $old "/S /D=$root"
    Assert-Registration $Previous
    $env:HCNET_TEST_PROJECT = Join-Path $env:RUNNER_TEMP "estudio anterior.hcnet"
    & "$root\runtime\python.exe" -B -c "import os; from pathlib import Path; from PySide6.QtCore import QSettings; from hcnet.domain.sample import demonstration_project; from hcnet.io.project import save_project; save_project(demonstration_project(), Path(os.environ['HCNET_TEST_PROJECT'])); s=QSettings('VanLinux','HCNet Transport'); s.setValue('dark', True); s.setValue('upgrade-test','preservar'); s.sync()"
    if ($LASTEXITCODE) { throw "No se pudo guardar el proyecto anterior." }
    $personal = @("$root\mi proyecto.hcnet", "$root\runtime\personal.csv", "$root\sumo\resultados.tex")
    Copy-Item $env:HCNET_TEST_PROJECT $personal[0]
    Set-Content $personal[1] "aforo,10"
    Set-Content $personal[2] "informe previo"
    $hashes = @($personal | ForEach-Object { (Get-FileHash $_).Hash })
    $before = (Get-FileHash "$root\HCNet Transport.exe").Hash
    Open-App
    try {
        Install $Setup "/S" 2
        Assert-Registration $Previous
        if ((Get-FileHash "$root\HCNet Transport.exe").Hash -ne $before) {
            throw "La cancelación modificó el ejecutable."
        }
        if (!(App-Processes)) { throw "El instalador terminó HCNet sin autorización." }
    } finally {
        App-Processes | Stop-Process
    }
    if ($Previous -eq "3.7.1") {
        $txn = "$root\.hcnet-update"
        New-Item "$txn\backup" -ItemType Directory -Force | Out-Null
        Move-Item "$root\HCNet Transport.exe" "$txn\backup\HCNet Transport.exe"
        '{"old":["HCNet Transport.exe"],"new":["HCNet Transport.exe"],"committed":false}' |
            Set-Content "$txn\journal.json" -Encoding utf8NoBOM
    }
}
Install $Setup
Assert-Registration $Version
if (Test-Path "$root\.hcnet-update") { throw "No se retiró el diario de actualización." }
if ($Previous -ne "clean") {
    for ($i=0; $i -lt $personal.Length; $i++) {
        if ((Get-FileHash $personal[$i]).Hash -ne $hashes[$i]) {
            throw "Se modificó un archivo personal: $($personal[$i])"
        }
    }
    & "$root\runtime\python.exe" -B -c "import os; from pathlib import Path; from PySide6.QtCore import QSettings; from hcnet.io.project import load_project; from hcnet.domain.calculations import calculate_intersection; p=load_project(Path(os.environ['HCNET_TEST_PROJECT'])); assert calculate_intersection(p).lane_groups; s=QSettings('VanLinux','HCNet Transport'); assert s.value('upgrade-test')=='preservar'; assert s.value('dark',type=bool)"
    if ($LASTEXITCODE) { throw "Fallaron las preferencias o la apertura de proyectos anteriores." }
}
Open-App
try {
    & "$root\runtime\python.exe" -B packaging/windows/smoke.py
    if ($LASTEXITCODE) { throw "Falló la prueba integral del programa." }
} finally {
    App-Processes | Stop-Process
}
Set-ItemProperty $reg DisplayVersion "99.0.0"
$before = (Get-FileHash "$root\HCNet Transport.exe").Hash
try {
    Install $Setup "/S" 1
    if ((Get-FileHash "$root\HCNet Transport.exe").Hash -ne $before) {
        throw "La protección de versión no conservó la instalación."
    }
} finally {
    Set-ItemProperty $reg DisplayVersion $Version
}
Install $Setup
Assert-Registration $Version
if (Test-Path "$root\.hcnet-update") { throw "Diario pendiente tras reinstalar." }
$process = Start-Process "$root\Desinstalar.exe" -ArgumentList "/S" -Wait -PassThru
if ($process.ExitCode -or (Test-Path "$root\HCNet Transport.exe") -or (Test-Path $shortcut)) {
    throw "La desinstalación no eliminó el programa y su acceso directo."
}
if ($Previous -ne "clean") {
    for ($i=0; $i -lt $personal.Length; $i++) {
        if ((Get-FileHash $personal[$i]).Hash -ne $hashes[$i]) {
            throw "La desinstalación modificó un archivo personal."
        }
    }
}
Write-Host "Instalación/actualización desde $Previous a $Version verificada."
