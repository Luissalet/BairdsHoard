$ErrorActionPreference = 'Stop'
$adType = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEAdvertisement, Windows.Devices.Bluetooth, ContentType=WindowsRuntime]
$pubType = [Windows.Devices.Bluetooth.Advertisement.BluetoothLEAdvertisementPublisher, Windows.Devices.Bluetooth, ContentType=WindowsRuntime]
$publishers = @()
try {
    $results = foreach ($name in 'Baird Keyboard','Baird Mouse') {
        try {
            $ad = $adType::new()
            $ad.LocalName = $name
            $publisher = $pubType::new($ad)
            $publishers += $publisher
            $publisher.Start()
            $timer = [Diagnostics.Stopwatch]::StartNew()
            while ($publisher.Status -in 'Created','Waiting' -and $timer.ElapsedMilliseconds -lt 3000) {
                Start-Sleep -Milliseconds 100
            }
            @{ name = $name; state = [string]$publisher.Status }
        } catch {
            @{ name = $name; state = 'Rejected'; code = ('0x{0:X8}' -f $_.Exception.GetBaseException().HResult) }
        }
    }
    if ($results | Where-Object { $_.state -eq 'Started' }) {
        Start-Sleep -Seconds 20
    }
    ConvertTo-Json -InputObject @($results) -Compress
} finally {
    foreach ($publisher in $publishers) {
        if ($publisher.Status -in 'Started','Waiting') { $publisher.Stop() }
    }
}
