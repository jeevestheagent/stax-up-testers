"""Replaces the focused field's content on the iOS simulator.
Plain ASCII text (e-mails, passwords, numbers) is typed key by key with `axe type`.
Other text is pasted (simulator pasteboard + Cmd+V) so accents and symbols survive.
Usage: python3 scripts/ios/type.py "text"

Why not always paste: the simulators run with the software keyboard on screen
(ConnectHardwareKeyboard false), and on iOS 27 the Cmd+V shortcut sent through
AXe is often dropped there. Plain keys always arrive (the clearing below uses
them), so testers could not get the test login into the sign-in form by paste.
Autocorrect, capitals and predictions are switched off on the simulator, so
typed text lands exactly as given."""
import os, subprocess, sys, unicodedata

TIMEOUT = 60  # one stuck AXe call (seen: a paste hanging over 120 s) must not eat the tester's turn


def type_text(text, udid, run=subprocess.run):
    def call(cmd, **kw):
        try:
            return run(cmd, capture_output=True, text=True, timeout=TIMEOUT, **kw)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {TIMEOUT}s")

    def axe(*a):
        return call(["axe", *a, "--udid", udid])

    def type_keys(t):
        return call(["axe", "type", "--udid", udid, "--", t])

    axe("key-combo", "--modifiers", "227", "--key", "4")   # Cmd+A
    axe("key", "42")                                        # delete
    axe("key-sequence", "--keycodes", ",".join(["42"] * 60), "--delay", "0.02")
    if text == "":
        print("typed: check it on the next screenshot")
        return 0
    if text.isascii():
        r = type_keys(text)
    else:
        paste = call(["xcrun", "simctl", "pbcopy", udid], input=text)
        r = axe("key-combo", "--modifiers", "227", "--key", "25") if paste.returncode == 0 else paste  # Cmd+V
        if r.returncode:  # fallback: key by key, US layout, no accents
            r = type_keys(unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode())
    print("failed: " + (r.stderr or r.stdout or "")[-300:] if r.returncode else "typed: check it on the next screenshot")
    return r.returncode


if __name__ == "__main__":
    type_text(sys.argv[1], os.environ["UDID"])
