param([switch]$Offline)
$ErrorActionPreference = 'Stop'
$sharedGradle = [Environment]::GetEnvironmentVariable('GRADLE_USER_HOME', 'User')
if ($sharedGradle) { $env:GRADLE_USER_HOME = $sharedGradle }
if (!$env:GRADLE_USER_HOME) { $env:GRADLE_USER_HOME = Join-Path $env:USERPROFILE '.gradle' }
if (!$env:ANDROID_HOME) { $env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
if (!$env:JAVA_HOME) {
    $jdk = Get-ChildItem (Join-Path $env:ProgramFiles 'Eclipse Adoptium') -Directory | Where-Object { $_.Name -match '^jdk-17' } | Sort-Object Name -Descending | Select-Object -First 1
    if (!$jdk) { throw 'Install JDK 17 first.' }
    $env:JAVA_HOME = $jdk.FullName
}
Push-Location $PSScriptRoot
try {
    $gradle = Get-Command gradle -ErrorAction SilentlyContinue
    if ($gradle) { $exe = $gradle.Source }
    else {
        $exe = Get-ChildItem "$env:GRADLE_USER_HOME\wrapper\dists\gradle-9.4.1-bin" -Recurse -Filter gradle.bat -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
    }
    if (!$exe) { throw 'Install Gradle 9.4.1 or populate its wrapper cache.' }
    $arguments = @(':app:assembleDebug', '--console=plain', '--max-workers=2')
    if ($Offline) { $arguments += '--offline' }
    & $exe @arguments
    if ($LASTEXITCODE) { throw "Gradle exited $LASTEXITCODE" }
    $apk = Get-Item app/build/outputs/apk/debug/app-debug.apk
    $signer = Join-Path $env:ANDROID_HOME 'build-tools\36.0.0\apksigner.bat'
    & $signer verify --verbose --print-certs $apk.FullName
    if ($LASTEXITCODE) { throw 'APK signature verification failed.' }
    $apk
    Get-FileHash -LiteralPath $apk.FullName -Algorithm SHA256
} finally { Pop-Location }
