$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$net=Split-Path (Get-Command dotnet).Source
$sdk=Join-Path $net 'sdk\9.0.306'
$out=Join-Path $PSScriptRoot 'release'
New-Item -ItemType Directory -Force -Path $out | Out-Null
Add-Type -AssemblyName System.Drawing.Common
$bitmap=New-Object System.Drawing.Bitmap 128,128
$g=[System.Drawing.Graphics]::FromImage($bitmap)
$g.SmoothingMode='AntiAlias'
$green=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#135D50'))
$white=[System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml('#FFFBED'))
$g.FillEllipse($green,2,2,124,124)
$g.FillPolygon($white,[System.Drawing.Point[]]@([System.Drawing.Point]::new(24,63),[System.Drawing.Point]::new(28,30),[System.Drawing.Point]::new(52,46),[System.Drawing.Point]::new(76,46),[System.Drawing.Point]::new(100,30),[System.Drawing.Point]::new(104,63)))
$g.FillEllipse($white,24,43,80,56)
foreach($x in 43,76){$g.FillEllipse($green,$x,62,9,12)}
$pen=[System.Drawing.Pen]::new($green,3.8)
$g.DrawArc($pen,51,70,13,12,0,165)
$g.DrawArc($pen,64,70,13,12,15,165)
$ms=[IO.MemoryStream]::new()
$bitmap.Save($ms,[Drawing.Imaging.ImageFormat]::Png)
$png=$ms.ToArray()
$bw=[IO.BinaryWriter]::new([IO.File]::Create((Join-Path $out 'cat.ico')))
$bw.Write([byte[]]@(0,0,1,0,1,0,128,128,0,0,1,0,32,0))
$bw.Write([int]$png.Length); $bw.Write([int]22);$bw.Write($png);$bw.Close()
$bitmap.Dispose();$g.Dispose()
$refs=Get-ChildItem "$net\packs\Microsoft.NETCore.App.Ref\9.0.10\ref\net9.0\*.dll","$net\packs\Microsoft.WindowsDesktop.App.Ref\9.0.10\ref\net9.0\*.dll" | Group-Object Name | ForEach-Object { $_.Group | Sort-Object Length -Descending | Select-Object -First 1 } | ForEach-Object {"/reference:$($_.FullName)"}
$wv=Join-Path $PSScriptRoot 'sdkWV'
if(Test-Path -LiteralPath $wv){
  foreach($n in 'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.Wpf.dll'){Copy-Item -LiteralPath "$wv\lib_manual\netcoreapp3.0\$n" -Destination $out -Force}
  Copy-Item -LiteralPath "$wv\runtimes\win-x64\native\WebView2Loader.dll" -Destination $out -Force
  Copy-Item -LiteralPath "$wv\LICENSE.txt" -Destination "$out\WebView2-LICENSE.txt" -Force
 } elseif(Test-Path -LiteralPath "$PSScriptRoot\..\bin\WebView2Loader.dll"){
  foreach($n in 'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.Wpf.dll','WebView2Loader.dll','WebView2-LICENSE.txt'){
    Copy-Item -LiteralPath "$PSScriptRoot\..\bin\$n" -Destination $out -Force
  }
}
Copy-Item -LiteralPath .\feedback.py,.\desk_cli.py,.\workspace_tools.py,.\local_letter.py,.\desk_access.py,.\system_fonts.py,.\community\topics.json,.\community\THIRD_PARTY_NOTICES.txt -Destination $out -Force
$refs+=@("/reference:$out\Microsoft.Web.WebView2.Core.dll","/reference:$out\Microsoft.Web.WebView2.Wpf.dll")
$src=Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs'|ForEach-Object FullName
& dotnet "$sdk\Roslyn\bincore\csc.dll" /nologo /utf8output /nostdlib+ /nullable:enable /langversion:13 /target:winexe /optimize+ "/win32icon:$out\cat.ico" "/out:$out\ShibaDesk.dll" $refs $src
if ($LASTEXITCODE) {throw '编译未通过'}
'{"runtimeOptions":{"tfm":"net9.0","framework":{"name":"Microsoft.WindowsDesktop.App","version":"9.0.0"}}}'|Set-Content -LiteralPath "$out\ShibaDesk.runtimeconfig.json" -Encoding utf8
[void][Reflection.Assembly]::LoadFrom("$sdk\Microsoft.NET.HostModel.dll")
[Microsoft.NET.HostModel.AppHost.HostWriter]::CreateAppHost("$net\packs\Microsoft.NETCore.App.Host.win-x64\9.0.10\runtimes\win-x64\native\apphost.exe","$out\柴猫猫工作台.exe","ShibaDesk.dll",$true,"$out\ShibaDesk.dll",$false,$false,$null)

$goExe=if($env:GOROOT){Join-Path $env:GOROOT 'bin\go.exe'}else{(Get-Command go.exe -ErrorAction SilentlyContinue).Source}
if($goExe -and (Test-Path -LiteralPath $goExe)){
    Push-Location -LiteralPath .\community
    try{
        $env:GOPROXY='off'
        $env:GOTOOLCHAIN='local'
        & $goExe test -count=1 -timeout 80s .
        if($LASTEXITCODE){throw '社区模块测试失败'}
        & $goExe build -trimpath -o "$out\CommunityBoard.exe" .
        if($LASTEXITCODE){throw '社区模块编译失败'}
    }finally{Pop-Location}
}elseif(Test-Path -LiteralPath "$PSScriptRoot\..\bin\CommunityBoard.exe"){
    Copy-Item -LiteralPath "$PSScriptRoot\..\bin\CommunityBoard.exe" -Destination $out -Force
}else{throw '缺少 Go 工具链和已编译的社区模块'}
