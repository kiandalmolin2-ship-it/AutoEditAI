"""Hardware detection and memory-aware model selection."""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, asdict


@dataclass
class HardwareInfo:
    cuda: bool = False
    gpu_name: str = ""
    vram_total_mb: int = 0
    vram_free_mb: int = 0
    ram_total_mb: int = 0
    ram_free_mb: int = 0
    torch: bool = False
    torch_version: str = ""
    ctranslate2_cuda: bool = False
    ffmpeg: bool = False
    nvenc: bool = False
    cpu_count: int = 0

    def to_dict(self):
        return asdict(self)


def register_cuda_dlls() -> list[str]:
    """Windows: make CUDA/cuDNN DLLs from the pip 'nvidia-*' wheels loadable for CTranslate2.

    faster-whisper on GPU needs cuBLAS 12 and cuDNN 9; the installer provides them as
    pip packages (no system-wide CUDA toolkit required).
    """
    added = []
    if os.name != "nt":
        return added
    import site
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        base = os.path.join(sp, "nvidia")
        if not os.path.isdir(base):
            continue
        for pkg in os.listdir(base):
            b = os.path.join(base, pkg, "bin")
            if os.path.isdir(b):
                try:
                    os.add_dll_directory(b)
                    os.environ["PATH"] = b + os.pathsep + os.environ.get("PATH", "")
                    added.append(b)
                except OSError:
                    pass
    return added


def _ram() -> tuple[int, int]:
    try:
        import psutil  # type: ignore
        vm = psutil.virtual_memory()
        return vm.total // 2**20, vm.available // 2**20
    except ImportError:
        pass
    try:
        with open("/proc/meminfo") as f:
            info = {l.split(":")[0]: int(l.split()[1]) for l in f}
        return info["MemTotal"] // 1024, info.get("MemAvailable", 0) // 1024
    except OSError:
        return 0, 0


def _nvidia_smi() -> tuple[str, int, int]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "", 0, 0
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        if out:
            name, total, free = [x.strip() for x in out[0].split(",")]
            return name, int(float(total)), int(float(free))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return "", 0, 0


def detect() -> HardwareInfo:
    hw = HardwareInfo(cpu_count=os.cpu_count() or 1)
    hw.ram_total_mb, hw.ram_free_mb = _ram()
    hw.gpu_name, hw.vram_total_mb, hw.vram_free_mb = _nvidia_smi()
    try:
        import torch  # type: ignore
        hw.torch = True
        hw.torch_version = torch.__version__
        if torch.cuda.is_available():
            hw.cuda = True
            hw.gpu_name = hw.gpu_name or torch.cuda.get_device_name(0)
            free, total = torch.cuda.mem_get_info()
            hw.vram_free_mb, hw.vram_total_mb = free // 2**20, total // 2**20
    except Exception:  # torch missing or broken CUDA install
        pass
    try:
        import ctranslate2  # type: ignore
        hw.ctranslate2_cuda = ctranslate2.get_cuda_device_count() > 0
        hw.cuda = hw.cuda or hw.ctranslate2_cuda
    except Exception:
        pass
    ff = shutil.which("ffmpeg")
    hw.ffmpeg = bool(ff)
    if ff:
        try:
            enc = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10).stdout
            hw.nvenc = "h264_nvenc" in enc
        except (OSError, subprocess.SubprocessError):
            pass
    return hw


def pick_device(setting: str = "auto") -> str:
    if setting in ("cpu", "cuda"):
        return setting
    return "cuda" if detect().cuda else "cpu"


# Whisper model memory needs (approx. MB VRAM float16 / RAM int8)
WHISPER_VRAM = {"large-v3": 4500, "large-v3-turbo": 2500, "medium": 2600, "small": 1100, "base": 500, "tiny": 300}
WHISPER_FALLBACK = ["large-v3", "large-v3-turbo", "medium", "small", "base", "tiny"]


def choose_whisper(requested: str, device: str, hw: HardwareInfo | None = None) -> tuple[str, str, str]:
    """Return (model, device, compute_type) that fits into available memory.

    Falls back to smaller models / CPU automatically when VRAM is short.
    """
    hw = hw or detect()
    if os.path.isdir(requested):  # custom CTranslate2 model directory -> trust the user
        return requested, device, "float16" if device == "cuda" else "int8"
    if device == "cuda":
        free = hw.vram_free_mb or hw.vram_total_mb
        start = WHISPER_FALLBACK.index(requested) if requested in WHISPER_FALLBACK else 0
        for m in WHISPER_FALLBACK[start:]:
            if not free or WHISPER_VRAM.get(m, 0) + 800 < free:
                return m, "cuda", "float16"
        return requested, "cpu", "int8"
    return requested, "cpu", "int8"
