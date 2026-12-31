# Render only the provided phrases. Never export font files.
param([Parameter(Mandatory)][string]$InputJson, [Parameter(Mandatory)][string]$OutputJson)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase
$selection=Get-Content -LiteralPath $InputJson -Encoding utf8 -Raw | ConvertFrom-Json
$families=[System.Windows.Media.Fonts]::SystemFontFamilies
$out=@()
foreach($spec in $selection.fonts){
  $weight=[int]$spec.weight
  if($spec.workspaceFile){
    # Read this face directly. A verified file never falls back to the installed family.
    $root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..\..'))
    $versions=@{
      '477351b2f1f9795c84479bab6ceb91c4b6201b074768031c63d1186738292d29'='MuyaoSoftbrush-Local02.ttf'
      '0998821acbd51ed2b0b97a1acd43ce0629b9f2daf9e8c562a8adfe7fcff85212'='MuyaoSoftbrush-Local03.ttf'
    }
    $library=Join-Path $root '.agents\资源\本地字体'
    if($versions.ContainsKey([string]$spec.workspaceSha256)){
      $file=Join-Path (Join-Path $library '沐瑶软笔手写体\修订版') $versions[[string]$spec.workspaceSha256]
    }else{
      $file=[IO.Path]::GetFullPath([string]$spec.workspaceFile)
      if(!$file.StartsWith($library+'\',[StringComparison]::OrdinalIgnoreCase) -or $spec.workspaceSha256 -notmatch '^[0-9a-f]{64}$'){throw 'Unverified workspace font.'}
      $record=Join-Path (Split-Path -Parent $file) ('.补字\'+[IO.Path]::GetFileName($file)+'\'+$spec.workspaceSha256+'.json')
      if(!(Test-Path -LiteralPath $record -PathType Leaf)){throw 'Missing font addition record.'}
    }
    $hash=[System.Security.Cryptography.SHA256]::Create()
    try{$actual=[BitConverter]::ToString($hash.ComputeHash([IO.File]::ReadAllBytes($file))).Replace("-","")}finally{$hash.Dispose()}
    if($spec.workspaceFile -ne $file -or
        $actual -ne $spec.workspaceSha256){throw 'Workspace font does not match.'}
    $glyph=[System.Windows.Media.GlyphTypeface]::new([Uri]::new($file))
    if($glyph.FamilyNames.Values -notcontains $spec.family -or $glyph.Weight.ToOpenTypeWeight() -ne $weight -or
       $glyph.StyleSimulations -ne 'None' -or $glyph.Style -ne [System.Windows.FontStyles]::Normal){throw 'Workspace font face mismatch.'}
  }else{
    $family=$families | Where-Object { $_.Source -eq $spec.family -or $_.FamilyNames.Values -contains $spec.family } | Select-Object -First 1
    if(!$family){throw "Missing font family: $($spec.family)"}
    $glyph=$null
    foreach($tf in $family.GetTypefaces()){
      $face=$null
      if($tf.TryGetGlyphTypeface([ref]$face) -and $face.Weight.ToOpenTypeWeight() -eq $weight -and $face.StyleSimulations -eq 'None' -and $face.Style -eq [System.Windows.FontStyles]::Normal){
        $glyph=$face
        break
      }
    }
    if(!$glyph){throw "Missing real font face: $($spec.family) ($weight)"}
  }
  $samples=@()
  foreach($group in $selection.groups){
    foreach($item in $group.samples){
      $columns=$item.zh.Split('/')
      $maxRows=($columns | ForEach-Object {([regex]::Replace($_,'[\uD800-\uDBFF][\uDC00-\uDFFF]','x')).Length} | Measure-Object -Maximum).Maximum
      $width=[int](120*$columns.Count+16)
      $height=[int](104*$maxRows+32)
      $vis=[System.Windows.Media.DrawingVisual]::new()
      $dc=$vis.RenderOpen()
      $dc.DrawRectangle([System.Windows.Media.Brushes]::White,$null,[System.Windows.Rect]::new(0,0,$width,$height))
      $missing=@()
      for($c=0;$c -lt $columns.Count;$c++){
        $row=0
        for($j=0;$j -lt $columns[$c].Length;$j++){
          $code=[char]::ConvertToUtf32($columns[$c],$j)
          $ch=[char]::ConvertFromUtf32($code)
          $x=$width-68-120*$c
          $y=68+104*$row
          $row++
          if($code -gt 65535){$j++}
          $dots=($code -eq 0x2026 -or $code -eq 0xFE19)
          if($dots -and $glyph.CharacterToGlyphMap.ContainsKey([int]0xFE19)){ $code=0xFE19 }
          if(!$glyph.CharacterToGlyphMap.ContainsKey($code)){
            $missing+=[string]$ch
            $dc.DrawRectangle($null,[System.Windows.Media.Pen]::new([System.Windows.Media.Brushes]::IndianRed,4),[System.Windows.Rect]::new(($x-32),($y-32),64,64))
            continue
          }
          $index=$glyph.CharacterToGlyphMap[$code]
          $shape=$glyph.GetGlyphOutline($index,96,96)
          $base=$y+96*($glyph.Baseline-$glyph.Height/2)
          $left=$x-48*$glyph.AdvanceWidths[$index]
          if($dots -and !$shape.Bounds.IsEmpty){
            $box=$shape.Bounds
            if($box.Width -gt $box.Height){
              $shape=$shape.Clone()
              $shape.Transform=[System.Windows.Media.RotateTransform]::new(90,($box.X+$box.Width/2),($box.Y+$box.Height/2))
            }
            $left=$x-($box.X+$box.Width/2)
            $base=$y-($box.Y+$box.Height/2)
          }
          $dc.PushTransform([System.Windows.Media.TranslateTransform]::new($left,$base))
          $dc.DrawGeometry([System.Windows.Media.Brushes]::Black,$null,$shape)
          $dc.Pop()
        }
      }
      $dc.Close()
      $bitmap=[System.Windows.Media.Imaging.RenderTargetBitmap]::new($width,$height,96,96,[System.Windows.Media.PixelFormats]::Pbgra32)
      $bitmap.Render($vis)
      $encoder=[System.Windows.Media.Imaging.PngBitmapEncoder]::new()
      $encoder.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
      $stream=[System.IO.MemoryStream]::new()
      $encoder.Save($stream)
      $samples+=@{src='data:image/png;base64,'+[Convert]::ToBase64String($stream.ToArray());missing=($missing -join '')}
      $stream.Dispose()
    }
  }
  $out+=@{name=$spec.name;local=$spec.local;family=$spec.family;weight=$weight;samples=$samples}
}
[IO.File]::WriteAllText($OutputJson,(ConvertTo-Json -InputObject $out -Compress -Depth 6))
