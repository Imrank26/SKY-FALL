@echo off
cd /d "%~dp0"
if not exist ".win\Scripts\pythonw.exe" (
    echo Preparing Skyfall...
    uv venv .win || goto failed
    uv pip install --python .win\Scripts\python.exe -e . || goto failed
)
if not exist .win\Lib\site-packages\faster_whisper (
    uv pip install --python .win\Scripts\python.exe faster-whisper==1.2.1 sounddevice==0.5.6 || goto failed
)
if not exist .win\speech.ready (
    set HF_HUB_DISABLE_XET=1
    .win\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('base.en',device='cpu',compute_type='int8',download_root='.win/speech')" || goto failed
    echo ready>.win\speech.ready
)
if not exist .win\SkyBridge.exe call build-bridge.cmd || goto failed
start "" ".win\Scripts\pythonw.exe" "skyfall.py"
exit /b
:failed
echo Setup failed. Check uv and Python 3.11 or newer.
pause
exit /b 1

