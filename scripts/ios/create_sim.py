"""Creates the wanted simulator and prints UDID=... and DEVICE=... (for $GITHUB_ENV).
Usage: python3 scripts/ios/create_sim.py "<model>" <iOS major>
Falls back to the closest model of the same family / newest runtime, and says so."""
import json
import re
import subprocess
import sys
import time


def simctl(*a):
    return subprocess.run(["xcrun", "simctl", *a], capture_output=True, text=True, check=True).stdout


def _version_key(runtime):
    return [int(x) for x in re.findall(r"\d+", runtime.get("version", ""))]


def select_simulator(data, wanted, major):
    rts = sorted(
        (
            r for r in data.get("runtimes", [])
            if r.get("isAvailable") and ".SimRuntime.iOS" in r.get("identifier", "")
        ),
        key=_version_key,
    )
    if not rts:
        sys.exit("No iOS runtime on this Mac")
    major_str = str(major)
    rt = (
        [r for r in rts if (_version_key(r) and str(_version_key(r)[0]) == major_str)]
        or rts
    )[-1]
    types = {t["name"]: t for t in rt.get("supportedDeviceTypes") or data.get("devicetypes", [])}
    if not types:
        sys.exit(f"No iOS simulator device types available for iOS {rt.get('version', '')}")
    if wanted in types:
        model = wanted
    else:
        family = "iPad" if wanted.startswith("iPad") else "iPhone"
        candidates = [n for n in types if n.startswith(family)] or list(types)
        model = _closest(candidates, wanted)
    return model, types[model], rt


# Foldable and dual-screen models: screenshots and taps fail on them, so they are a last resort.
_UNUSUAL = re.compile(r"\b(Duo|Fold|Flip)\b", re.I)


def _size_class(name):
    """Rough screen-size class from a model name, so a missing SE falls back to a small phone, not a Pro Max."""
    n = name.lower()
    if "pro max" in n:
        return "pro max"
    for word in ("plus", "mini", "air", "se", "pro"):
        if re.search(rf"\b{word}\b", n):
            return word
    if re.search(r"\d+e\b", n):
        return "e"
    return "base"


def _closest(candidates, wanted):
    """Newest model of the same size class, else the newest plain model, else the newest one at all.
    Each step skips foldables while anything else is left."""
    usual = [n for n in candidates if not _UNUSUAL.search(n)] or candidates
    want = _size_class(wanted)
    small = {"se", "mini", "e"}
    for pick in (
        lambda n: _size_class(n) == want,
        lambda n: want in small and _size_class(n) in small,
        lambda n: _size_class(n) == "base",
    ):
        match = [n for n in usual if pick(n)]
        if match:
            return match[-1]
    return usual[-1]


def main(argv=None, sleep=time.sleep, attempts=7, wait=10):
    args = sys.argv[1:] if argv is None else argv
    wanted, major = args[0], args[1]
    # Right after a runner boots, CoreSimulator can list only part of the device types (on Dec 21 two
    # runners offered just "iPhone Duo" while others had every model). Ask again for up to a minute
    # before settling for a substitute.
    for attempt in range(attempts):
        data = json.loads(simctl("list", "-j", "devicetypes", "runtimes"))
        model, device_type, rt = select_simulator(data, wanted, major)
        if model == wanted or attempt == attempts - 1:
            break
        sleep(wait)
    if model != wanted:
        offered = ", ".join(t["name"] for t in (rt.get("supportedDeviceTypes") or data.get("devicetypes", [])))
        print(f"{wanted} not available for iOS {rt['version']}: using {model}", file=sys.stderr)
        print(f"device types offered: {offered}", file=sys.stderr)
    print("UDID=" + simctl("create", "Tester", device_type["identifier"], rt["identifier"]).strip())
    print(f"DEVICE={model}, iOS {rt['version']}")


if __name__ == "__main__":
    main()
