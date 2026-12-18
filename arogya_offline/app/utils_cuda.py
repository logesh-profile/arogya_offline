"""Shared CUDA 12 Windows DLL registration and VRAM query helpers."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import subprocess
import sys
from typing import Optional

_INITIALIZED = False


def ensure_cuda_dlls_loaded() -> bool:
    """Register PyTorch / llama_cpp / NVIDIA CUDA 12 DLL directories on Windows."""
    global _INITIALIZED
    if os.name != "nt":
        return True
    if _INITIALIZED:
        return True

    prefixes = [Path(sys.prefix), Path(os.__file__).resolve().parent.parent]
    rel_dirs = (
        ("Lib", "site-packages", "llama_cpp", "lib"),
        ("Lib", "site-packages", "torch", "lib"),  # Prepend last so torch's cuDNN/cuBLAS match torch 2.5.1 first
    )
    found_any = False
    for base in prefixes:
        for rel in rel_dirs:
            d = base.joinpath(*rel)
            if d.is_dir():
                found_any = True
                try:
                    os.add_dll_directory(str(d))
                except Exception:
                    pass
                d_str = str(d)
                if d_str not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = d_str + os.pathsep + os.environ.get("PATH", "")
                for dll_name in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll"):
                    dll_path = d / dll_name
                    if dll_path.is_file():
                        try:
                            ctypes.CDLL(str(dll_path))
                        except OSError:
                            pass

    _INITIALIZED = found_any
    try:
        ctypes.WinDLL("cublas64_12.dll")
        return True
    except OSError:
        return False


def get_free_vram_mib() -> Optional[int]:
    """Query free GPU memory in MiB via nvidia-smi, returning None if unavailable."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            timeout=2,
        ).decode().strip()
        return int(out.splitlines()[0].strip())
    except Exception:
        return None
