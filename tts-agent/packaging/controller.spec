# Build in the controller environment; AI libraries are deliberately excluded.
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis([str(root / 'scripts' / 'desktop_launcher.py')], pathex=[str(root / 'src')],
    hiddenimports=['keyring.backends.Windows'],
    datas=[(str(root / 'src' / 'learnable_tts_agent' / 'assets'), 'learnable_tts_agent/assets')],
    excludes=['torch', 'torchaudio', 'transformers', 'vieneu', 'neucodec', 'numpy', 'soundfile'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LearnAble-TTS-Agent',
    console=False, disable_windowed_traceback=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='LearnAble-TTS-Agent')
