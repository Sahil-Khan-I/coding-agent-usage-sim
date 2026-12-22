"""Safe, unprivileged system & Apple Silicon hardware inspection for local inference economics."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional


def _run_safe(cmd: list[str], timeout: float = 2.0) -> Optional[str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def detect_system_info() -> dict[str, Any]:
    """Return safe, unprivileged hardware and local inference engine metadata."""
    system = platform.system()
    machine = platform.machine()
    chip: Optional[str] = None
    memory_bytes: Optional[int] = None
    os_label = f"{system} {platform.release()}"

    if system == "Darwin":
        chip = _run_safe(["sysctl", "-n", "machdep.cpu.brand_string"])
        mem_s = _run_safe(["sysctl", "-n", "hw.memsize"])
        if mem_s and mem_s.isdigit():
            memory_bytes = int(mem_s)
        ver = _run_safe(["sw_vers", "-productVersion"])
        if ver:
            os_label = f"macOS {ver}"
    elif system == "Linux":
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    memory_bytes = kb * 1024
                    break
        except OSError:
            pass
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("model name"):
                    chip = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass

    storage_free_gb: Optional[float] = None
    try:
        usage = shutil.disk_usage(Path.home())
        storage_free_gb = round(usage.free / (1024**3), 1)
    except OSError:
        pass

    engines: list[dict[str, Any]] = []
    for eid, name, binary, dirs in [
        ("ollama", "Ollama", "ollama", [Path.home() / ".ollama"]),
        ("lm_studio", "LM Studio", "lms", [Path.home() / ".lmstudio", Path.home() / ".cache" / "lm-studio"]),
        ("llama_cpp", "llama.cpp", "llama-cli", []),
        ("mlx", "MLX LM", "mlx_lm.generate", []),
        ("vllm", "vLLM", "vllm", []),
    ]:
        bin_path = shutil.which(binary)
        dir_found = any(d.exists() for d in dirs)
        if bin_path or dir_found:
            engines.append({
                "id": eid,
                "name": name,
                "binaryFound": bool(bin_path),
                "dataDirFound": dir_found,
                "status": "detected",
            })

    return {
        "os": os_label,
        "platform": system.lower(),
        "arch": machine,
        "chip": chip or machine,
        "appleSilicon": system == "Darwin" and machine == "arm64",
        "memoryGb": round(memory_bytes / (1024**3), 1) if memory_bytes else None,
        "storageFreeGb": storage_free_gb,
        "detectedEngines": engines,
    }
