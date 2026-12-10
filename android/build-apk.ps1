param([switch]$Offline)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $gradle = Get-Command gradle -ErrorAction SilentlyContinue
    if ($gradle) { $exe = $gradle.Source }
    else {
        $exe = Get-ChildItem "$env:USERPROFILE\.gradle\wrapper\dists\gradle-9.4.1-bin" -Recurse -Filter gradle.bat -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
    }
    if (!$exe) { throw 'Install Gradle 9.4.1 or populate its wrapper cache.' }
    $arguments = @('assembleDebug')
    if ($Offline) { $arguments += '--offline' }
    & $exe @arguments
    if ($LASTEXITCODE) { throw "Gradle exited $LASTEXITCODE" }
    Get-Item app/build/outputs/apk/debug/app-debug.apk
} finally { Pop-Location }
