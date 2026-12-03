#!/usr/bin/env python3
"""nvr-api-watchdog: reboot the Hi3520D NVR when its gw.cgi credentialed API gets
stuck locked (envload/recsearch -> errno 4).

The admin login degrades over uptime (worn flash / dual user-table slot): after
enough credentialed requests it hard-locks (remain="-1") and ONLY a reboot clears
it. A clean admin is re-written into mtd3 on every boot (see the USB boot-hook), so
a reboot always restores the API. Runs from a systemd timer; reboots only after
several consecutive locked checks, with a minimum gap between reboots (anti-loop).

Config via environment (no secrets hard-coded):
  NVR_HTTP_HOST   gw.cgi IP           (default 192.168.1.100)
  NVR_HOST        telnet IP           (default = NVR_HTTP_HOST)
  NVR_TELNET_PW   root password       (REQUIRED)
  NVR_TELNET_USER login user          (default "root")
  NVR_ADMIN_USER / NVR_ADMIN_PW       gw.cgi creds (default "admin" / "")
"""
import socket, time, os, sys, urllib.parse, urllib.request

HTTP_HOST = os.environ.get("NVR_HTTP_HOST", "192.168.1.100")
HTTP_PORT = int(os.environ.get("NVR_HTTP_PORT", "80"))
TELNET_HOST = os.environ.get("NVR_HOST", HTTP_HOST)
TELNET_PORT = int(os.environ.get("NVR_TELNET_PORT", "23"))
TN_USER = os.environ.get("NVR_TELNET_USER", "root").encode()
TN_PW = os.environ.get("NVR_TELNET_PW", "").encode()
USR = os.environ.get("NVR_ADMIN_USER", "admin")
PWD = os.environ.get("NVR_ADMIN_PW", "")
THRESHOLD = 3                                   # consecutive locks before reboot (x timer interval)
MIN_REBOOT_GAP = 6 * 3600                       # anti-loop brake
STATE_DIR = "/var/lib/nvr-api-watchdog"
STATE = os.path.join(STATE_DIR, "fails")
LAST = os.path.join(STATE_DIR, "last_reboot")


def esc(v):
    return (str(v).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def api_state():
    """True = ok (errno 0), False = locked (errno 4), None = unreachable."""
    cred = f'usr="{esc(USR)}" pwd="{esc(PWD)}"'
    inner = f'<envload type="0" {cred}><misc hddoverwrite="" /></envload>'
    xml = f'<juan ver="0" squ="abcdef" dir="0" enc="1">{inner}</juan>'
    q = urllib.parse.quote(xml, safe="/=:,;@!*'()~-._")
    url = f"http://{HTTP_HOST}:{HTTP_PORT}/cgi-bin/gw.cgi?xml={q}&_={int(time.time()*1000)}"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            d = r.read().decode("utf-8", "replace")
    except Exception:
        return None
    after = d.split("<envload", 1)[-1] if "<envload" in d else ""
    if 'errno="4"' in after:
        return False
    if 'errno="0"' in after:
        return True
    return None


def _read(path, default):
    try:
        return open(path).read().strip() or default
    except Exception:
        return default


def _write(path, val):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        open(path, "w").write(str(val))
    except Exception:
        pass


def reboot_nvr():
    try:
        s = socket.create_connection((TELNET_HOST, TELNET_PORT), 10)
    except Exception as e:
        print("telnet connect failed:", e, file=sys.stderr)
        return False

    def rd(t=1.5):
        s.settimeout(t); o = b""
        try:
            while True:
                d = s.recv(8192)
                if not d:
                    break
                o += d
        except Exception:
            pass
        return o

    init = rd(2)
    resp = bytearray(); i = 0
    while i + 2 < len(init):
        if init[i] == 255:
            c, opt = init[i + 1], init[i + 2]
            if c == 253:
                resp += bytes([255, 252, opt])
            elif c == 251:
                resp += bytes([255, 254, opt])
            i += 3
        else:
            i += 1
    if resp:
        s.sendall(bytes(resp))
    time.sleep(0.4); rd(1.0)
    s.sendall(TN_USER + b"\r\n"); time.sleep(0.8); rd(1.5)
    s.sendall(TN_PW + b"\r\n");   time.sleep(1.5); rd(1.5)
    s.sendall(b"reboot\r\n");     time.sleep(2.0); rd(1.0)
    s.close()
    return True


def main():
    st = api_state()
    if st is True:
        _write(STATE, 0)
        print("NVR API ok (errno 0)")
        return
    if st is None:
        print("NVR unreachable; no action (it may be rebooting)")
        return
    n = int(_read(STATE, "0") or 0) + 1
    _write(STATE, n)
    print(f"NVR API locked (errno 4): {n}/{THRESHOLD}")
    if n >= THRESHOLD:
        gap = time.time() - float(_read(LAST, "0") or 0)
        if gap < MIN_REBOOT_GAP:
            print(f"locked, but last reboot was {gap/3600:.1f}h ago "
                  f"(<{MIN_REBOOT_GAP/3600:.0f}h brake); not rebooting")
            return
        print("threshold reached -> rebooting NVR to clear the lock")
        if reboot_nvr():
            _write(STATE, 0)
            _write(LAST, time.time())


if __name__ == "__main__":
    main()
