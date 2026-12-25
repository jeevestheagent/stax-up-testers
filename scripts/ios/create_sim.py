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


def main(argv=None, sleep=time.sleep, attempts=3, wait=10):
    args = sys.argv[1:] if argv is None else argv
    wanted, major = args[0], args[1]
    # A few runners list only "iPhone Duo" as supported by the iOS runtime, even though the Mac knows every
    # model. Waiting didn't change that (Dec 21), so: ask again briefly, then try to create the wanted model
    # anyway, and only substitute if simctl refuses it.
    for attempt in range(attempts):
        data = json.loads(simctl("list", "-j", "devicetypes", "runtimes"))
        model, device_type, rt = select_simulator(data, wanted, major)
        if model == wanted or attempt == attempts - 1:
            break
        sleep(wait)
    if model != wanted:
        offered = ", ".join(t["name"] for t in (rt.get("supportedDeviceTypes") or data.get("devicetypes", [])))
        known = {t["name"]: t for t in data.get("devicetypes", [])}
        print(f"{wanted} not listed for iOS {rt['version']} (offered: {offered})", file=sys.stderr)
        if wanted in known:
            try:
                udid = simctl("create", "Tester", known[wanted]["identifier"], rt["identifier"]).strip()
            except subprocess.CalledProcessError as e:
                print(f"creating {wanted} anyway failed: {(e.stderr or '').strip()[-200:]}", file=sys.stderr)
            else:
                print(f"created {wanted} anyway", file=sys.stderr)
                print("UDID=" + udid)
                print(f"DEVICE={wanted}, iOS {rt['version']}")
                return
        # Another installed iOS runtime may still take the wanted model (an older point release, say).
        if wanted in known:
            others = sorted(
                (
                    r for r in data.get("runtimes", [])
                    if r is not rt and r.get("isAvailable") and ".SimRuntime.iOS" in r.get("identifier", "")
                    and wanted in {t["name"] for t in r.get("supportedDeviceTypes") or []}
                ),
                key=_version_key,
            )
            if others:
                other = others[-1]
                print(f"using iOS {other['version']}, which supports {wanted}", file=sys.stderr)
                print("UDID=" + simctl("create", "Tester", known[wanted]["identifier"], other["identifier"]).strip())
                print(f"DEVICE={wanted}, iOS {other['version']}")
                return
        # Screenshots fail on foldable and dual-screen models, so a tester on one only burns money. Stop here,
        # before the agent starts: re-running the failed job usually lands on a runner with normal models.
        if _UNUSUAL.search(model):
            sys.exit(f"Only {model} is available on this runner for iOS {rt['version']}, and testers can't take "
                     f"screenshots on it. Re-run the failed job to get another runner.")
        print(f"{wanted} not available for iOS {rt['version']}: using {model}", file=sys.stderr)
    print("UDID=" + simctl("create", "Tester", device_type["identifier"], rt["identifier"]).strip())
    print(f"DEVICE={model}, iOS {rt['version']}")

if __name__ == "__main__":
    main()
