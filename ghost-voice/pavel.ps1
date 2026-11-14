# Ghost voice for quantareon.com: Microsoft Pavel (Windows), the same raw voice GPT used. Output: 22050 Hz mono 16-bit.
$ErrorActionPreference = 'Continue'
Write-Host '--- installing Russian speech (Irina, Pavel)'
foreach ($cap in 'Language.TextToSpeech~~~ru-RU~0.0.1.0') {
  try { $r = Add-WindowsCapability -Online -Name $cap; Write-Host ($cap + ' -> restart=' + $r.RestartNeeded) } catch { Write-Host ("capability failed " + $cap + ': ' + $_) }
}
Get-WindowsCapability -Online -Name 'Language.TextToSpeech~~~ru-RU~0.0.1.0' | ForEach-Object { Write-Host ('state: ' + $_.State) }
Get-ChildItem 'C:\Windows\Speech_OneCore\Engines\TTS' -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ('engine dir: ' + $_.Name) }
Write-Host '--- OneCore voices'
Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens' -ErrorAction SilentlyContinue | ForEach-Object { Write-Host $_.PSChildName }
# make the OneCore Russian voices visible to System.Speech (classic SAPI)
Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens' -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -like '*ruRU*' } | ForEach-Object {
  foreach ($dst in 'HKLM:\SOFTWARE\Microsoft\Speech\Voices\Tokens', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Speech\Voices\Tokens') {
    if (-not (Test-Path $dst)) { New-Item -Path $dst -Force | Out-Null }
    Copy-Item -Path $_.PSPath -Destination $dst -Recurse -Force
  }
}
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
Write-Host '--- System.Speech voices'
$s.GetInstalledVoices() | ForEach-Object { Write-Host ($_.VoiceInfo.Name + ' | ' + $_.VoiceInfo.Culture) }
$pavel = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Name -like '*Pavel*' } | Select-Object -First 1
if (-not $pavel) { Write-Host 'PAVEL NOT FOUND'; exit 1 }
$s.SelectVoice($pavel.VoiceInfo.Name)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
New-Item -ItemType Directory -Force -Path 'ghost-voice/raw' | Out-Null
$items = Get-Content 'ghost-voice/texts.json' -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($it in $items) {
  $out = Join-Path (Resolve-Path 'ghost-voice/raw') ($it.id + '.wav')
  $s.SetOutputToWaveFile($out, $fmt); if ($it.ssml) { $s.SpeakSsml($it.ssml) } else { $s.Speak($it.text) }; $s.SetOutputToNull()
  Write-Host ('made ' + $it.id + ' ' + (Get-Item $out).Length)
}
'voice: ' + $pavel.VoiceInfo.Name | Out-File -Encoding utf8 'ghost-voice/raw/voice.txt'
