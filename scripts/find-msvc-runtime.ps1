param([Parameter(Mandatory)][string[]]$VisualStudioPaths)
$ErrorActionPreference = 'Stop'

# Keep CRT and OpenMP from the same x64 toolset, even when several are installed.
foreach ($installation in ($VisualStudioPaths | Select-Object -Unique)) {
    $root = Join-Path $installation 'VC/Redist/MSVC'
    if (!(Test-Path -LiteralPath $root -PathType Container)) { continue }
    $versions = Get-ChildItem -LiteralPath $root -Directory |
        Where-Object Name -Match '^14\.\d+\.\d+(\.\d+)?$' |
        Sort-Object { [version]$_.Name } -Descending
    foreach ($version in $versions) {
        $x64 = Join-Path $version.FullName 'x64'
        if (!(Test-Path -LiteralPath $x64 -PathType Container)) { continue }
        foreach ($crt in (Get-ChildItem -LiteralPath $x64 -Directory -Filter 'Microsoft.VC*.CRT')) {
            $openmp = Join-Path $x64 ($crt.Name -replace '\.CRT$', '.OpenMP')
            if ((Test-Path -LiteralPath (Join-Path $crt.FullName 'msvcp140.dll') -PathType Leaf) -and
                (Test-Path -LiteralPath (Join-Path $crt.FullName 'vcruntime140.dll') -PathType Leaf) -and
                (Test-Path -LiteralPath (Join-Path $openmp 'vcomp140.dll') -PathType Leaf)) {
                return $crt.FullName, $openmp
            }
        }
    }
}
throw "Runtime MSVC x64 incompleto. Servono CRT e OpenMP della stessa versione. Percorsi controllati: $($VisualStudioPaths -join ', ')"
