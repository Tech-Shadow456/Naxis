"""Stage 0: can this PC run the Brain (a small local language model)? Reads only; installs nothing."""
import shutil

from . import brain, config


def _meminfo():
    d = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":")
                d[k] = int(v.split()[0]) // 1024
    except Exception:
        pass
    return d


def check():
    flags = set()
    model = "unknown"
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("flags") and not flags:
                    flags = set(line.split(":", 1)[1].split())
                if line.startswith("model name") and model == "unknown":
                    model = line.split(":", 1)[1].strip()
    except Exception:
        pass
    mem = _meminfo()
    disk = shutil.disk_usage(config.ROOT)
    st = brain.status()
    avx2, avx = "avx2" in flags, "avx" in flags
    avail = mem.get("MemAvailable", 0)
    if avx2 and avail >= 2500:
        rec = "GOOD: a 1.5B model (for example qwen2.5:1.5b) should run at usable speed."
    elif avx and avail >= 1500:
        rec = "OK: use a very small model (qwen2.5:0.5b). Expect a few words per second."
    else:
        rec = ("LIMITED: your CPU has no AVX, so even the smallest model (qwen2.5:0.5b) will be slow (about 1 to 3 words "
               "per second) or may not run. NAXIS works fully without the Brain. Install it only if you accept slow answers.")
    return {"cpu": model, "avx": avx, "avx2": avx2, "sse4_2": "sse4_2" in flags, "ram_total_mb": mem.get("MemTotal"),
            "ram_available_mb": avail, "swap_total_mb": mem.get("SwapTotal"), "disk_free_gb": round(disk.free / 1e9, 1),
            "ollama_installed": bool(shutil.which("ollama")), "brain_running": st["running"], "brain_models": st["models"],
            "recommendation": rec}


def report():
    r = check()
    lines = [f"CPU: {r['cpu']}", f"AVX: {r['avx']}   AVX2: {r['avx2']}   SSE4.2: {r['sse4_2']}",
             f"RAM total: {r['ram_total_mb']} MB, available now: {r['ram_available_mb']} MB, swap: {r['swap_total_mb']} MB",
             f"Disk free: {r['disk_free_gb']} GB", f"Ollama installed: {r['ollama_installed']}   Brain running: {r['brain_running']}",
             f"Models installed: {', '.join(r['brain_models']) or 'none'}", "", "Verdict: " + r["recommendation"]]
    return "\n".join(lines)
