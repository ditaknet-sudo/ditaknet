# Detect the Windows host LAN and write it into config/runtime.env so the
# DitakNet container can suggest the real network during setup (bridge mode
# only sees Docker networks like 172.18.0.0/16).
#
# Run on the HOST before: docker compose up -d
#   powershell -ExecutionPolicy Bypass -File .\scripts\detect-host-subnets.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root "config\runtime.env"

function Test-PrivateIpv4([string]$ip) {
    if ($ip -match '^10\.') { return $true }
    if ($ip -match '^192\.168\.') { return $true }
    if ($ip -match '^172\.(1[6-9]|2[0-9]|3[0-1])\.') { return $true }
    return $false
}

function Test-SkipAddress([string]$ip) {
    if ($ip -like '127.*') { return $true }
    if ($ip -like '169.254.*') { return $true }
    # Docker Desktop / Hyper-V / WSL virtual switches — not the office LAN.
    if ($ip -like '172.17.*' -or $ip -like '172.18.*' -or $ip -like '172.19.*') { return $true }
    if ($ip -like '172.20.*' -or $ip -like '172.21.*') { return $true }
    if ($ip -like '192.168.65.*' -or $ip -like '192.168.99.*') { return $true }
    return $false
}

$cidrs = New-Object System.Collections.Generic.List[string]
Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object {
    $ip = $_.IPAddress
    $prefix = [int]$_.PrefixLength
    if (-not (Test-PrivateIpv4 $ip)) { return }
    if (Test-SkipAddress $ip) { return }
    if ($prefix -lt 8 -or $prefix -gt 32) { return }
    try {
        $addrBytes = [System.Net.IPAddress]::Parse($ip).GetAddressBytes()
        [Array]::Reverse($addrBytes)
        $addrInt = [BitConverter]::ToUInt32($addrBytes, 0)
        $mask = if ($prefix -eq 0) { [uint32]0 } else { [uint32](-bnot (([uint32]1 -shl (32 - $prefix)) - 1)) }
        $netInt = $addrInt -band $mask
        $netBytes = [BitConverter]::GetBytes($netInt)
        [Array]::Reverse($netBytes)
        $network = ([System.Net.IPAddress]::new($netBytes)).ToString()
        $cidr = "$network/$prefix"
        if (-not $cidrs.Contains($cidr)) { $cidrs.Add($cidr) }
    } catch {
        # Ignore malformed addresses.
    }
}

# Prefer typical LAN /24 first (192.168.*, then 10.*, then others).
$ranked = $cidrs | Sort-Object {
    if ($_ -like '192.168.*') { 0 }
    elseif ($_ -like '10.*') { 1 }
    else { 2 }
}, {
    $p = [int]($_ -split '/')[1]
    [Math]::Abs($p - 24)
}

$value = ($ranked -join ',')
if (-not $value) {
    Write-Warning "No host LAN subnet detected. Enter the network manually in setup."
    exit 0
}

if (-not (Test-Path $envFile)) {
    New-Item -ItemType File -Path $envFile -Force | Out-Null
}

$lines = Get-Content -LiteralPath $envFile -ErrorAction SilentlyContinue
if ($null -eq $lines) { $lines = @() }
$updated = $false
$out = foreach ($line in $lines) {
    if ($line -match '^\s*DITAKNET_HOST_SUBNETS=') {
        $updated = $true
        "DITAKNET_HOST_SUBNETS=$value"
    } else {
        $line
    }
}
if (-not $updated) {
    $out = @($out) + "DITAKNET_HOST_SUBNETS=$value"
}
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllLines($envFile, $out, $utf8)
Write-Host "Wrote DITAKNET_HOST_SUBNETS=$value to $envFile"
