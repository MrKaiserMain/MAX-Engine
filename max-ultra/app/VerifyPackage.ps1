$ErrorActionPreference = 'Stop'
# Do not execute package code before checking its bytes.
$root = $PSScriptRoot
if ((Split-Path -Leaf $root) -eq 'app' -and (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $root) 'MAX_LAYOUT.json') -PathType Leaf)) {
    $root = Split-Path -Parent $root
}

function Get-PackageFile([string]$Name) {
    $path = $root
    $parts = $Name.Split('/')
    for ($i = 0; $i -lt $parts.Length; $i++) {
        $path = Join-Path $path $parts[$i]
        $attributes = [IO.File]::GetAttributes($path)
        $directory = ($attributes -band [IO.FileAttributes]::Directory) -ne 0
        if (($attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or $directory -ne ($i -lt $parts.Length - 1)) {
            throw "Expected regular package file: $Name"
        }
    }
    return $path
}

# Use the .NET hash implementation; no PowerShell utility module is required.
function Get-PackageHash([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($Path)
        try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}

try {
    $raw = [IO.File]::ReadAllText((Get-PackageFile 'PACKAGE_MANIFEST.json'), [Text.UTF8Encoding]::new($false, $true))
    # The generated manifest uses literal strings, not JSON escape sequences.
    # Parse this narrow schema without ConvertFrom-Json's duplicate-key loss in Windows PowerShell.
    $ws = '[ \t\r\n]*'
    $entry = '"(?<path>[^"\\\x00-\x1f]+)"' + $ws + ':' + $ws + '"(?<digest>[0-9a-f]{64})"'
    $member = '(?:"(?<meta>version|algorithm)"' + $ws + ':' + $ws + '"(?<value>[^"\\\x00-\x1f]*)"|"(?<files>files)"' + $ws + ':' + $ws + '\{' + $ws + $entry + '(?:' + $ws + ',' + $ws + $entry + ')*' + $ws + '\})'
    $pattern = '\A' + $ws + '\{' + $ws + $member + '(?:' + $ws + ',' + $ws + $member + ')*' + $ws + '\}' + $ws + '\z'
    $match = [regex]::Match($raw, $pattern, [Text.RegularExpressions.RegexOptions]::CultureInvariant, [TimeSpan]::FromSeconds(3))
    if (-not $match.Success -or $match.Groups['files'].Captures.Count -ne 1) { throw 'Invalid package manifest schema' }
    $meta = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    for ($i = 0; $i -lt $match.Groups['meta'].Captures.Count; $i++) {
        $meta.Add($match.Groups['meta'].Captures[$i].Value, $match.Groups['value'].Captures[$i].Value)
    }
    if (-not $meta.ContainsKey('algorithm') -or $meta['algorithm'] -cne 'SHA256') { throw 'Expected SHA256 package manifest' }
    $entries = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    $prefixes = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::OrdinalIgnoreCase)
    $local = @('runtime','models','config','data','logs','reports','profiles','downloads')
    $excluded = @('.gitattributes','.gitignore','README.md','PACKAGE_MANIFEST.json')
    for ($i = 0; $i -lt $match.Groups['path'].Captures.Count; $i++) {
        $name = $match.Groups['path'].Captures[$i].Value
        $parts = $name.Split('/')
        if ($local -contains $parts[0] -or $excluded -contains $name) { throw "Invalid package entry: $name" }
        $prefix = ''
        for ($j = 0; $j -lt $parts.Length; $j++) {
            $part = $parts[$j]
            $device = $part.Split('.')[0].TrimEnd(' ')
            if (-not $part -or $part -match '[ .]$|[<>:"\\|?*\x00-\x1f]' -or $device -match '^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9\u00b9\u00b2\u00b3]|LPT[1-9\u00b9\u00b2\u00b3])$') {
                throw "Invalid package entry: $name"
            }
            $prefix += $(if ($j -eq 0) { $part } else { '/' + $part })
            $identity = $prefix + $(if ($j -eq $parts.Length - 1) { ':file' } else { ':directory' })
            if ($prefixes.ContainsKey($prefix) -and $prefixes[$prefix] -cne $identity) { throw "Package path collision: $prefix" }
            $prefixes[$prefix] = $identity
        }
        $entries.Add($name, $match.Groups['digest'].Captures[$i].Value)
    }
    $bad = @()
    foreach ($entry in $entries.GetEnumerator()) {
        try {
            $path = Get-PackageFile $entry.Key
            $actual = Get-PackageHash $path
            if ($actual -cne $entry.Value) { $bad += "$($entry.Key) (SHA256 mismatch: expected $($entry.Value), got $actual)" }
        } catch { $bad += "$($entry.Key) ($($_.Exception.Message))" }
    }
    if ($bad.Count) { throw ('Package verification failed: ' + ($bad -join ', ')) }
    Write-Host "PASS: $($entries.Count) package files match the local manifest. User data and models are not checked." -ForegroundColor Green
    Write-Host 'This detects corruption; authenticate the ZIP SHA-256 separately if needed.'
    exit 0
} catch { Write-Host "ERROR: $_" -ForegroundColor Red; exit 1 }
