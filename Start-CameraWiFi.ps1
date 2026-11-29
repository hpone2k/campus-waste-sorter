param(
    [ValidatePattern('^COM[1-9][0-9]{0,2}$')][string]$Port = 'COM5',
    [switch]$HotspotOnly,
    [switch]$RefreshAddress
)

$ErrorActionPreference = 'Stop'
if ($HotspotOnly -and $RefreshAddress) { throw 'Choose either -HotspotOnly or -RefreshAddress.' }
if ($PSVersionTable.PSEdition -ne 'Desktop') {
    $arguments = @('-NoProfile', '-File', $PSCommandPath, '-Port', $Port)
    if ($HotspotOnly) { $arguments += '-HotspotOnly' }
    if ($RefreshAddress) { $arguments += '-RefreshAddress' }
    & "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" @arguments
    if ($LASTEXITCODE) { throw 'Camera Wi-Fi setup did not complete.' }
    return
}

function Get-CameraAddress([string]$Mac) {
    if (!$Mac) { return }
    $normalized = ($Mac -replace '[:-]', '').ToUpperInvariant()
    $client = $manager.GetTetheringClients() | Where-Object {
        ($_.MacAddress -replace '[:-]', '').ToUpperInvariant() -eq $normalized
    } | Select-Object -First 1
    if ($client) {
        foreach ($name in $client.HostNames) {
            if ($name.Type -eq 'Ipv4') { return $name.CanonicalName }
        }
        $neighbor = Get-NetNeighbor -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
            ($_.LinkLayerAddress -replace '[:-]', '').ToUpperInvariant() -eq $normalized
        } | Where-Object { $_.State -notin 'Unreachable', 'Incomplete' } |
            Sort-Object @{Expression={ $_.State -ne 'Reachable' }} | Select-Object -First 1
        if ($neighbor) { return $neighbor.IPAddress }
    }
}

function Save-VerifiedCameraAddress([string]$Address, [int]$TimeoutMs) {
    $snapshot = "http://$Address/capture"
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $request = [Net.HttpWebRequest]::Create($snapshot)
    $request.Proxy = $null
    $request.Timeout = $TimeoutMs
    $request.ReadWriteTimeout = $TimeoutMs
    $request.AllowAutoRedirect = $false
    $response = $request.GetResponse()
    try {
        if ($response.ContentLength -lt 4 -or $response.ContentLength -gt 512000 -or
            $response.ContentType -notlike 'image/jpeg*') {
            throw 'Unexpected camera image response.'
        }
        $jpeg = New-Object byte[] ([int]$response.ContentLength)
        $stream = $response.GetResponseStream()
        $offset = 0
        while ($offset -lt $jpeg.Length) {
            $remaining = $TimeoutMs - $clock.ElapsedMilliseconds
            if ($remaining -le 0) { throw 'Timed out verifying the camera JPEG.' }
            $stream.ReadTimeout = [int]$remaining
            $count = $stream.Read($jpeg, $offset, $jpeg.Length - $offset)
            if ($count -eq 0) { throw 'Incomplete camera image response.' }
            $offset += $count
        }
    } finally { $response.Dispose() }
    if ($jpeg[0] -ne 255 -or $jpeg[1] -ne 216 -or $jpeg[-2] -ne 255 -or $jpeg[-1] -ne 217) {
        throw 'The camera did not return a complete JPEG.'
    }
    $runtime = Join-Path $PSScriptRoot 'vision/.runtime'
    [IO.Directory]::CreateDirectory($runtime) | Out-Null
    $target = Join-Path $runtime 'wifi-camera.json'
    $temp = Join-Path $runtime ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::WriteAllText($temp, (@{ url = $snapshot } | ConvertTo-Json -Compress))
        if (![IO.File]::Exists($target)) {
            try { [IO.File]::Move($temp, $target) } catch [IO.IOException] {
                if (![IO.File]::Exists($target)) { throw }
            }
        }
        if ([IO.File]::Exists($temp)) { [IO.File]::Replace($temp, $target, [NullString]::Value) }
    } finally {
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
    Write-Output "Verified camera snapshot: $snapshot"
    Write-Output "Live MJPEG stream: http://${Address}:81/stream"
}

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$network = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$tethering = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$sessionType = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringSessionAccessPointConfiguration,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$resultType = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$profile = $network::GetInternetConnectionProfile()
if (!$profile) { throw 'Connect the laptop to its regular network before starting camera Wi-Fi.' }
$manager = $tethering::CreateFromConnectionProfile($profile)
$privateDir = Join-Path $env:LOCALAPPDATA 'CampusWaste'
$keyFile = Join-Path $privateDir 'camera-hotspot-key.json'
$macFile = Join-Path $privateDir 'wifi-camera-mac.txt'
if ($RefreshAddress) {
    if ($manager.TetheringOperationalState -ne 'On') { throw 'The paired camera hotspot is off.' }
    if (!(Test-Path -LiteralPath $keyFile) -or !(Test-Path -LiteralPath $macFile)) {
        throw 'The camera has not been paired on this laptop.'
    }
    $ssid = (Get-Content -Raw -LiteralPath $keyFile | ConvertFrom-Json).ssid
    if ($manager.GetCurrentAccessPointConfiguration().Ssid -ne $ssid) { throw 'The paired camera hotspot is inactive.' }
    $pairedMac = (Get-Content -Raw -LiteralPath $macFile).Trim()
    if ($pairedMac -notmatch '^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$') { throw 'The saved camera identity is unavailable.' }
    $address = Get-CameraAddress $pairedMac
    if (!$address) { throw 'The paired camera is not connected to the hotspot.' }
    Save-VerifiedCameraAddress $address 2000
    return
}
[IO.Directory]::CreateDirectory($privateDir) | Out-Null
if (!(Test-Path -LiteralPath $keyFile)) {
    $bytes = New-Object byte[] 24
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $key = ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
    $ssid = 'CampusWaste-' + [Guid]::NewGuid().ToString('N').Substring(0, 6).ToUpperInvariant()
    $settings = @{ ssid = $ssid; protectedKey = (ConvertFrom-SecureString $key) }
    [IO.File]::WriteAllText($keyFile, ($settings | ConvertTo-Json -Compress))
}
$localSettings = Get-Content -Raw -LiteralPath $keyFile | ConvertFrom-Json
$protected = ConvertTo-SecureString $localSettings.protectedKey
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($protected)
try { $pass = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
if ($manager.TetheringOperationalState -eq 'Off') {
    if ($tethering::GetTetheringCapabilityFromConnectionProfile($profile) -ne 'Enabled') {
        throw 'Windows mobile hotspot is unavailable on the current connection.'
    }
    $configuration = [Activator]::CreateInstance($sessionType)
    $configuration.Ssid = $localSettings.ssid
    $configuration.Passphrase = $pass
    $configuration.Band = 'TwoPointFourGigahertz'
    $configuration.AuthenticationKind = 'Wpa2'
    $operation = $manager.StartTetheringAsync($configuration)
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $result = $task.GetAwaiter().GetResult()
    if ($result.Status -ne 'Success') { throw "Windows could not start camera Wi-Fi ($($result.Status))." }
} elseif ($manager.TetheringOperationalState -ne 'On' -or
          $manager.GetCurrentAccessPointConfiguration().Ssid -ne $localSettings.ssid) {
    throw 'Another mobile hotspot session is active. Stop that session before starting camera Wi-Fi.'
}
Write-Output "Camera hotspot is on: $($localSettings.ssid) (2.4 GHz)."
if ($HotspotOnly) { return }

$mac = if (Test-Path -LiteralPath $macFile) { (Get-Content -Raw -LiteralPath $macFile).Trim() }
$usbPresent = [IO.Ports.SerialPort]::GetPortNames() -contains $Port
$address = Get-CameraAddress $mac
if (!$address -and $mac) {
    # A powered camera reconnects when the laptop starts this hotspot again.
    $waitAttempts = if ($usbPresent) { 16 } else { 120 }
    foreach ($attempt in 1..$waitAttempts) {
        Start-Sleep -Milliseconds 750
        $address = Get-CameraAddress $mac
        if ($address) { break }
    }
}
if (!$address) {
    if (!$usbPresent) {
        throw "The paired camera has not joined the hotspot. Check camera power or connect its USB base to $Port and run this command again."
    }
    $serial = New-Object IO.Ports.SerialPort($Port, 460800, [IO.Ports.Parity]::None, 8, [IO.Ports.StopBits]::One)
    $serial.ReadTimeout = 600
    $serial.WriteTimeout = 1200
    try {
        $serial.Open()
        $serial.DiscardInBuffer()
        $ready = $false
        $until = [DateTime]::UtcNow.AddSeconds(7)
        while (!$ready -and [DateTime]::UtcNow -lt $until) {
            $serial.Write("`nPING`n")
            try { $ready = $serial.ReadLine().Trim() -eq 'CW1 READY' } catch [TimeoutException] {}
        }
        if (!$ready) { throw "$Port did not answer. Stop USB capture and check the camera connection." }
        $serial.Write("JOIN`t$($localSettings.ssid)`t$pass`n")
        # Driver startup and a new Windows DHCP lease can take longer than the first station attempt.
        $until = [DateTime]::UtcNow.AddSeconds(90)
        while (!$address -and [DateTime]::UtcNow -lt $until) {
            $serial.Write("NET`n")
            try { $reply = $serial.ReadLine().Trim() } catch [TimeoutException] { $reply = '' }
            if ($reply -match '^CW1 NET ([0-9A-Fa-f:]{17}) ([0-9.]+)$' -and $Matches[2] -ne '0.0.0.0') {
                $mac = $Matches[1]
                $address = $Matches[2]
                break
            }
            $address = Get-CameraAddress $mac
            if (!$address) { Start-Sleep -Milliseconds 700 }
        }
    } finally { $serial.Dispose() }
}
if (!$address) { throw 'The camera has no Wi-Fi address yet. Check power and the 2.4 GHz hotspot.' }
Save-VerifiedCameraAddress $address 5000
[IO.File]::WriteAllText($macFile, $mac)
