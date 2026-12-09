$ErrorActionPreference = 'Stop'

$version = '6.7.1'
$url = "https://github.com/jrsoftware/issrc/releases/download/is-6_7_1/innosetup-$version.exe"
$sha256 = '4d11e8050b6185e0d49bd9e8cc661a7a59f44959a621d31d11033124c4e8a7b0'
$tools = Join-Path (Split-Path $PSScriptRoot -Parent) 'build\release-tools'
$destination = Join-Path $tools "inno-$version"
$installer = Join-Path $tools "innosetup-$version.exe"
$scratch = Join-Path $tools 'scratch'
New-Item -ItemType Directory -Force $tools, $scratch | Out-Null
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $installer
if ((Get-FileHash -Algorithm SHA256 $installer).Hash.ToLowerInvariant() -ne $sha256) {
    Remove-Item -Force $installer
    throw 'Inno Setup download checksum mismatch.'
}

$oldTemp = $env:TEMP
$oldTmp = $env:TMP
try {
    $env:TEMP = $scratch
    $env:TMP = $scratch
    $args = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER',
              '/PORTABLE=1', '/NOICONS', "/DIR=`"$destination`"")
    $process = Start-Process -FilePath $installer -ArgumentList $args -PassThru -Wait
    if ($process.ExitCode -ne 0) {
        throw "Inno Setup portable installation failed: $($process.ExitCode)"
    }
    if (-not (Test-Path (Join-Path $destination 'ISCC.exe') -PathType Leaf)) {
        throw 'Inno Setup compiler is missing after portable installation.'
    }
} finally {
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
}
Write-Output "Verified Inno Setup $version compiler: $(Join-Path $destination 'ISCC.exe')"
