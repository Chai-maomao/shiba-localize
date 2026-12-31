# Run in PowerShell 7 with the .NET 9 SDK. Does not contact GitHub.
$ErrorActionPreference='Stop'
$src=Split-Path -Parent $PSScriptRoot
$dotnet=Split-Path -Parent (Get-Command dotnet).Source
function Get-Net9Directory([string]$base){
    (Get-ChildItem -LiteralPath $base -Directory | Where-Object Name -Match '^9\.0\.\d+$' |
        Sort-Object { [Version]$_.Name } -Descending | Select-Object -First 1).FullName
}
$csc=Join-Path (Get-Net9Directory "$dotnet\sdk") 'Roslyn\bincore\csc.dll'
$refs=foreach($pack in 'Microsoft.NETCore.App.Ref','Microsoft.WindowsDesktop.App.Ref'){
    $dir=Get-Net9Directory "$dotnet\packs\$pack"
    Get-ChildItem "$dir\ref\net9.0\*.dll"
}
$refs=$refs | Group-Object Name | ForEach-Object { $_.Group | Sort-Object Length -Descending | Select-Object -First 1 } |
    ForEach-Object {"/reference:$($_.FullName)"}
$temp=[IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$id="shiba-update-test-"+[guid]::NewGuid().ToString('N')
$root=Join-Path $temp $id
[void][IO.Directory]::CreateDirectory($root)
try{
    Copy-Item -LiteralPath "$src\..\bin\柴猫猫工作台.exe","$src\..\bin\ShibaDesk.runtimeconfig.json" -Destination $root
    & dotnet $csc /nologo /nostdlib+ /nullable:enable /langversion:13 /target:exe "/out:$root\ShibaDesk.dll" $refs "$src\Global.cs" "$src\Styles.cs" "$src\WorkflowUpdate.cs" "$src\WorkflowStartup.cs" "$PSScriptRoot\WorkflowUpdateTests.cs"
    if($LASTEXITCODE){throw 'test build failed'}
    & dotnet "$root\ShibaDesk.dll" $root
    if($LASTEXITCODE){throw 'update test failed'}
}finally{
    $target=(Resolve-Path -LiteralPath $root).ProviderPath
    if([IO.Path]::GetDirectoryName($target) -eq [IO.Path]::TrimEndingDirectorySeparator($temp) -and [IO.Path]::GetFileName($target) -eq $id){
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
