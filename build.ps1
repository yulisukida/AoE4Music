param([string]$SDK=$env:WWISESDK,[switch]$ApiOnly,[string]$BuildDir="build/v2")
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$vs=& "$([Environment]::GetFolderPath('ProgramFilesX86'))\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$cmake=Join-Path $vs 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
if ($ApiOnly) {
    $target='api_test'
    $options=@('-DAPI_ONLY=ON')
} else {
    if (!$SDK) {
        $candidates=@([Environment]::GetEnvironmentVariable('WWISESDK','Machine'),
          [Environment]::GetEnvironmentVariable('WWISESDK','User'),
          'C:\Audiokinetic\Wwise2023.1.3.8471\SDK',
          'C:\Program Files (x86)\Audiokinetic\Wwise 2023.1.3.8471\SDK',
          'C:\Program Files\Audiokinetic\Wwise 2023.1.3.8471\SDK')
        $SDK=$candidates | Where-Object {$_ -and (Test-Path "$_\include\AK\AkWwiseSDKVersion.h")} | Select-Object -First 1
    }
    if (!$SDK) {throw 'Wwise SDK 2023.1.3.8471 not detected. Supply -SDK path.'}
    $target='wwise_wrapper'
    $options='-DAPI_ONLY=OFF',"-DWWISESDK=$SDK"
}
& $cmake -S . -B $BuildDir -G 'Visual Studio 17 2022' -A x64 @options
if ($LASTEXITCODE) {throw 'CMake configuration failed'}
& $cmake --build $BuildDir --config Release --target $target --parallel
if ($LASTEXITCODE) {throw 'Build failed'}
