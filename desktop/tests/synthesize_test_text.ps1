$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$speech = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$buffer = [IO.MemoryStream]::new()
try {
    $speech.SetOutputToWaveStream($buffer)
    $speech.Speak([Console]::In.ReadToEnd())
    $speech.SetOutputToNull()
    $wav = $buffer.ToArray()
    [Console]::OpenStandardOutput().Write($wav, 0, $wav.Length)
} finally {
    $speech.Dispose()
    $buffer.Dispose()
}
