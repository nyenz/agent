# For the tests: Windows' own voice says a sentence into a sound file, in the form the microphone gives.
param([string]$out)
Add-Type -AssemblyName System.Speech
$v = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v.SetOutputToWaveFile($out, (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "Sixteen", "Mono")))
$v.Speak("Open Notepad and write milk, bread and eggs. Then ask Chat G P T what a pond is."); $v.Dispose()
