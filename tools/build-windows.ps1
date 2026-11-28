$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess -or $env:OS -ne 'Windows_NT') { throw 'Use 64-bit Windows Python' }
Set-Location (Split-Path $PSScriptRoot -Parent)
python tools/fetch-native.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
python -m PyInstaller --noconfirm --clean --windowed --onedir --name Open25SDRCalibrate --paths src --icon assets/radio.ico --add-data 'assets;assets' --add-data 'native;native' Open25SDRCalibrate.pyw
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item README.md dist/Open25SDRCalibrate/README.md
Copy-Item examples/calibration.conf dist/Open25SDRCalibrate/example-calibration.conf
Compress-Archive -Force dist/Open25SDRCalibrate dist/Open25SDRCalibrate-windows-x64.zip
