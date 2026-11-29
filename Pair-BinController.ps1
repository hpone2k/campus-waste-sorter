param(
    [Parameter(Mandatory)][ValidatePattern('^COM[1-9][0-9]{0,2}$')][string]$Port,
    [ValidateRange(1, 65535)][int]$DashboardPort = 8765
)

$ErrorActionPreference = 'Stop'

function Get-BinSerialReply($Serial, [string]$Command, [scriptblock]$Accept, [int]$TimeoutMs = 1600) {
    $Serial.WriteLine($Command)
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while ($clock.ElapsedMilliseconds -lt $TimeoutMs) {
        try { $line = $Serial.ReadLine().Trim() } catch [TimeoutException] { continue }
        if (!$line.StartsWith('{')) { continue }
        try { $reply = ConvertFrom-Json -InputObject $line -ErrorAction Stop } catch { continue }
        if ($reply.error) { throw 'The device rejected the serial command.' }
        if (& $Accept $reply) { return $reply }
    }
}

function Get-BinAddress($Reply) {
    $ip = $null
    if ($Reply.connected -ne $true -or ![Net.IPAddress]::TryParse([string]$Reply.ip, [ref]$ip) -or
        $ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { return }
    $b = $ip.GetAddressBytes()
    if ($b[0] -eq 10 -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or
        ($b[0] -eq 192 -and $b[1] -eq 168)) { return "http://$($ip.IPAddressToString)" }
}

function Get-BinHotspotSettings {
    $null = & (Join-Path $PSScriptRoot 'Start-CameraWiFi.ps1') -HotspotOnly
    $file = Join-Path $env:LOCALAPPDATA 'CampusWaste/camera-hotspot-key.json'
    $saved = [IO.File]::ReadAllText($file) | ConvertFrom-Json
    $secret = ConvertTo-SecureString -String $saved.protectedKey
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    try {
        return @{ssid = $saved.ssid; password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)}
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        $secret.Dispose()
    }
}

function Invoke-BinDashboard([int]$LocalPort, [string]$Path, $Body) {
    $request = [Net.HttpWebRequest]::Create("http://127.0.0.1:$LocalPort$Path")
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = $request.ReadWriteTimeout = 10000
    if ($null -ne $Body) {
        $request.Method = 'POST'
        $request.ContentType = 'application/json'
        $bytes = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress))
        $request.ContentLength = $bytes.Length
        $stream = $request.GetRequestStream()
        try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
    }
    $response = $request.GetResponse()
    try {
        if ([int]$response.StatusCode -ne 200) { throw 'Unexpected response from the local dashboard.' }
        $reader = [IO.StreamReader]::new($response.GetResponseStream())
        try { return (ConvertFrom-Json -InputObject ($reader.ReadToEnd())) } finally { $reader.Dispose() }
    } finally { $response.Dispose() }
}

function Register-SerialBin($Serial, [scriptblock]$Hotspot, [scriptblock]$Register) {
    $identity = {param($r) $r.device -ceq 'campus-bin-s3' -and ![string]::IsNullOrWhiteSpace($r.boot)}
    $info = $null
    $startup = [Diagnostics.Stopwatch]::StartNew()
    while (!$info -and $startup.Elapsed.TotalSeconds -lt 8) {
        $info = Get-BinSerialReply $Serial 'INFO' $identity 800
    }
    if (!$info) { throw 'This port did not identify itself as campus-bin-s3. Check the S3 port and firmware.' }

    $settings = & $Hotspot
    try {
        $command = 'WIFI ' + ($settings | ConvertTo-Json -Compress)
        $ack = Get-BinSerialReply $Serial $command {param($r) $r.ok -eq $true -and $r.connecting -eq $true}
        if (!$ack) { throw 'The identified controller did not acknowledge the Wi-Fi settings.' }
    } finally { $command = $null; $settings = $null }

    $deadline = [Diagnostics.Stopwatch]::StartNew()
    $address = $null
    while (!$address -and $deadline.Elapsed.TotalSeconds -lt 90) {
        Start-Sleep -Milliseconds 600
        $state = Get-BinSerialReply $Serial 'INFO' $identity 1200
        if ($state) {
            if ($state.boot -cne $info.boot) { throw 'The controller restarted while joining Wi-Fi. Retry pairing.' }
            $address = Get-BinAddress $state
        }
    }
    if (!$address) { throw 'The identified controller did not join the project hotspot within 90 seconds.' }
    $pair = Get-BinSerialReply $Serial 'PAIR' $identity
    if (!$pair -or $pair.boot -cne $info.boot -or (Get-BinAddress $pair) -ne $address -or
        [string]$pair.key -cnotmatch '^[0-9a-fA-F]{32}$') { throw 'The controller supplied incomplete pairing information.' }
    $null = & $Register $address $pair.key
    $pair = $null
    return $address
}

if ($MyInvocation.InvocationName -ne '.') {
    try { $health = Invoke-BinDashboard $DashboardPort '/api/health' $null }
    catch { throw 'Start the local dashboard before pairing the controller.' }
    if ($health.service -cne 'campus-waste-vision') { throw 'The chosen local port did not identify the campus dashboard.' }
    if ([IO.Ports.SerialPort]::GetPortNames() -notcontains $Port) { throw "$Port is not connected." }
    $serial = [IO.Ports.SerialPort]::new($Port, 115200, [IO.Ports.Parity]::None, 8, [IO.Ports.StopBits]::One)
    $serial.DtrEnable = $serial.RtsEnable = $false
    $serial.ReadTimeout = 250
    $serial.WriteTimeout = 2000
    $serial.NewLine = "`n"
    $serial.Encoding = [Text.UTF8Encoding]::new($false)
    try {
        $serial.Open()
        $serial.DiscardInBuffer()
        $address = Register-SerialBin $serial { Get-BinHotspotSettings } {
            param($address, $key)
            try { $ack = Invoke-BinDashboard $DashboardPort '/api/hardware/pair' @{address=$address; token=$key} }
            catch { throw 'The local dashboard could not verify this controller over Wi-Fi.' }
            if ($ack.ok -ne $true) { throw 'The local dashboard did not accept the pairing.' }
        }
        Write-Output "Paired the smart-bin controller at $address."
    } finally { $serial.Dispose() }
}
