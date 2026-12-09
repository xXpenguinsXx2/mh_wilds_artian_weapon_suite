param(
    [Parameter(Mandatory = $true)]
    [string]$Compiler
)

$ErrorActionPreference = 'Stop'
$repository = Split-Path $PSScriptRoot -Parent
$work = Join-Path $repository ('build\installer-tests\' + [guid]::NewGuid().ToString('N'))
$payload = Join-Path $work 'payload'
$output = Join-Path $work 'output'
New-Item -ItemType Directory -Force "$payload\maintenance\_internal", $output | Out-Null
Set-Content "$payload\Artian-Weapon-Suite.exe" 'Not executable: installer fixture'
Set-Content "$payload\maintenance\Artian-Maintenance.exe" 'Not executable: helper fixture'
Set-Content "$payload\maintenance\_internal\runtime.dat" 'new runtime'
Set-Content "$payload\maintenance\_internal\new.dat" 'new helper file'

# Execute the production file-copy and Pascal logic without OS registration or activation.
$script = Get-Content (Join-Path $PSScriptRoot 'windows.iss') -Raw
$script = [regex]::Replace($script, '(?ms)^\[Icons\]\r?\n.*?(?=^\[Code\])', '')
$script = $script.Replace('[Setup]', "[Setup]`r`nUninstallable=no`r`nUsePreviousAppDir=no")
$testScript = Join-Path $work 'test.iss'
[IO.File]::WriteAllText($testScript, $script)
& $Compiler /Qp '/DVERSION=9.9.9' "/DPAYLOAD=$payload" "/DOUTPUT=$output" $testScript
if ($LASTEXITCODE -ne 0) { throw "Test installer compilation failed: $LASTEXITCODE" }
$setup = Join-Path $output 'Artian-Weapon-Suite-9.9.9-windows-x64-setup.exe'

function Invoke-TestSetup([string]$Root, [bool]$Success) {
    $log = Join-Path $work ([guid]::NewGuid().ToString('N') + '.log')
    $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
        '/ARTIANUPDATE=1', "/DIR=`"$Root`"", "/LOG=`"$log`"")
    $process = Start-Process -FilePath $setup -ArgumentList $arguments -PassThru -Wait
    if (($process.ExitCode -eq 0) -ne $Success) {
        throw "Unexpected installer exit $($process.ExitCode); expected success=$Success. See $log"
    }
}

$fresh = Join-Path $work 'fresh'
Invoke-TestSetup $fresh $false
if (Test-Path "$fresh\versions\9.9.9") { throw 'Unmarked update copied files' }
New-Item -ItemType Directory -Force $fresh | Out-Null
Set-Content "$fresh\.artian-install" 'Artian Weapon Suite'
Invoke-TestSetup $fresh $true
foreach ($relative in @('Artian-Maintenance.exe', '_internal\runtime.dat', '_internal\new.dat')) {
    if ((Get-FileHash "$fresh\launcher\$relative").Hash -ne
        (Get-FileHash "$payload\maintenance\$relative").Hash) {
        throw "Initial launcher copy is incomplete: $relative"
    }
}
if (Test-Path "$fresh\current.json") { throw 'Update mode activated unexpectedly' }
Invoke-TestSetup $fresh $false

$root = Join-Path $work 'retention'
$reference = Join-Path $root 'versions\0.0.0\maintenance'
$launcher = Join-Path $root 'launcher'
New-Item -ItemType Directory -Force "$reference\_internal" | Out-Null
Set-Content "$root\.artian-install" 'Artian Weapon Suite'
Set-Content "$root\current.json" '{"version":"0.0.0"}'
Set-Content "$reference\Artian-Maintenance.exe" 'Not executable: old helper fixture'
Set-Content "$reference\_internal\runtime.dat" 'old runtime'
Copy-Item -Recurse $reference $launcher
Remove-Item -LiteralPath "$launcher\_internal\runtime.dat"
Invoke-TestSetup $root $false
if (Test-Path "$root\versions\9.9.9") { throw 'Files copied before incomplete-launcher refusal' }
Copy-Item "$reference\_internal\runtime.dat" "$launcher\_internal\runtime.dat"
Set-Content "$launcher\_internal\runtime.dat" 'mixed runtime'
Invoke-TestSetup $root $false
if (Test-Path "$root\versions\9.9.9") { throw 'Files copied before mixed-launcher refusal' }
Copy-Item "$reference\_internal\runtime.dat" "$launcher\_internal\runtime.dat"
Invoke-TestSetup $root $true
if (Test-Path "$launcher\_internal\new.dat") { throw 'New files merged into old launcher' }
foreach ($relative in @('Artian-Maintenance.exe', '_internal\runtime.dat')) {
    if ((Get-FileHash "$launcher\$relative").Hash -ne
        (Get-FileHash "$reference\$relative").Hash) {
        throw "Retained launcher was modified: $relative"
    }
}
if ((Get-FileHash "$root\versions\9.9.9\maintenance\_internal\new.dat").Hash -ne
    (Get-FileHash "$payload\maintenance\_internal\new.dat").Hash) {
    throw 'Versioned helper was not updated'
}
if ((Get-Content "$root\current.json" -Raw).Trim() -ne '{"version":"0.0.0"}') {
    throw 'Installer changed the active-version pointer'
}
Write-Output "Installer isolation, initial copy, immutable versions, refusal and retention checks passed. Logs: $work"
