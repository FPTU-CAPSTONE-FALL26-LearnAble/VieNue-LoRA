# Build separately inside the reviewed GPU/SDK environment, never controller env.
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all, copy_metadata, collect_data_files, get_package_paths

# Allow headroom for Torch/Transformers' large lazy import graph.
sys.setrecursionlimit(10000)

root = Path(SPECPATH).parent
datas, binaries, hidden = [], [], []
for package in ('vieneu', 'vieneu_utils', 'neucodec', 'sea_g2p', 'peft', 'soundfile', 'perth'):
    d, b, h = collect_all(package, filter_submodules=lambda name: not name.startswith((
        'vieneu._v3', 'vieneu.v3', 'vieneu.fast', 'vieneu.remote', 'vieneu.turbo', 'vieneu.core_xpu')))
    datas += d
    binaries += b
    hidden += h
    if package not in ('vieneu_utils', 'sea_g2p'):
        datas += copy_metadata(package)
datas += copy_metadata('sea-g2p')
# The pinned 0.3B base config declares Qwen3ForCausalLM and Qwen2TokenizerFast.
# Do not import unrelated cloud-training integrations during packaging.
hidden += ['transformers.models.qwen3.modeling_qwen3',
    'transformers.models.qwen3.configuration_qwen3',
    'transformers.models.qwen2.tokenization_qwen2',
    'transformers.models.qwen2.tokenization_qwen2_fast']
datas += collect_data_files('transformers')
datas += copy_metadata('torch') + copy_metadata('torchaudio') + copy_metadata('transformers')
# PyInstaller 6.22's Windows DLL discovery imports *every* analyzed package in
# one subprocess. Unrelated training/model modules crash that subprocess in the
# reviewed SDK environment. Limit discovery-time initialization to native runtime
# roots; normal hooks/dependency analysis still collect all required binaries.
import PyInstaller.building.build_main as build_main
original_discovery = build_main.find_binary_dependencies
def runtime_discovery(binaries, packages, suppression):
    native_roots = ('torch', 'torchaudio', 'numpy', 'scipy', 'pyarrow', 'soundfile', '_soundfile_data', 'sea_g2p')
    return original_discovery(binaries, [p for p in packages if p in native_roots], suppression)
build_main.find_binary_dependencies = runtime_discovery
a = Analysis([str(root / 'scripts' / 'runtime_launcher.py')], pathex=[str(root / 'src'), get_package_paths('vieneu')[0]],
    datas=datas, binaries=binaries, hiddenimports=hidden,
    excludes=['PySide6', 'gradio', 'lmdeploy', 'llama_cpp', 'vieneu._v3_turbo_engine',
        'vieneu.v3turbo', 'vieneu.v3_turbo_serve', 'vieneu.fast', 'vieneu.remote', 'vieneu.turbo', 'vieneu.core_xpu'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LearnAble-TTS-Runtime', console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='LearnAble-TTS-Runtime')
