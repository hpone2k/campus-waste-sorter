param([string]$Python = $env:CAMPUS_VISION_PYTHON, [ipaddress]$HotspotAddress)

$ErrorActionPreference = 'Stop'
$endpoint = 'http://127.0.0.1:8765'
if (!$HotspotAddress) {
    $direct = @(Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue | Where-Object {
        $_.Status -eq 'Up' -and $_.InterfaceDescription -like 'Microsoft Wi-Fi Direct Virtual Adapter*'
    } | Select-Object -ExpandProperty ifIndex)
    $active = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
        $_.InterfaceIndex -in $direct -and $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*'
    } | Select-Object -First 1 -ExpandProperty IPAddress
    $HotspotAddress = if ($active) { $active } else { '192.168.137.1' }
}
function Show-DashboardAddress($Health) {
    $addresses = @($Health.dashboard_urls | Where-Object { $_ })
    if (!$addresses) { $addresses = @($endpoint) }
    Write-Output ("Campus vision is running at " + $addresses[-1] + '/?source=wifi#sorting')
}
try {
    $health = Invoke-RestMethod "$endpoint/api/health" -TimeoutSec 2
    if ($health.service -eq 'campus-waste-vision') {
        Show-DashboardAddress $health
        return
    }
} catch {
    # A stopped server is the normal startup case.
}
if (-not $Python) {
    $Python = Join-Path $env:USERPROFILE 'Downloads/v4477/vision4477/.venv/Scripts/python.exe'
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'Specify -Python with the Python executable from your BusGuard vision environment.'
}
$logDir = Join-Path $PSScriptRoot 'vision/.runtime'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$process = Start-Process -FilePath $Python -ArgumentList '-u','vision/server.py','--hotspot-address',$HotspotAddress.IPAddressToString -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir 'server.out.log') -RedirectStandardError (Join-Path $logDir 'server.err.log')
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    if ($process.HasExited) {
        throw "Campus vision stopped. See $logDir/server.err.log"
    }
    try {
        $health = Invoke-RestMethod "$endpoint/api/health" -TimeoutSec 1
        if ($health.service -eq 'campus-waste-vision') {
            Show-DashboardAddress $health
            return
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
throw "Startup is taking longer than expected. See $logDir/server.err.log"
