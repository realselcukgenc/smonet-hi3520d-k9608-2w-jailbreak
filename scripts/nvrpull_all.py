#!/usr/bin/env python3
"""Pull files OFF the NVR box over telnet, hex-encoded with `hexdump`.

The box has no base64/gzip/nc and cannot initiate connections back (only
server->NVR works), so this rides the server->NVR telnet channel: it runs
`hexdump -v -e '16/1 "%02x" "\\n"'` on the box (newline every 16 bytes, or a
multi-MB file buffers as one line and stalls) and reads the hex until a per-file
sentinel appears TWICE (the first hit is the echoed command line), then decodes.

Config via environment:
  NVR_HOSTS       comma-separated IPs to try, in order (default 192.168.1.100)
  NVR_TELNET_PW   root password (REQUIRED)
  NVR_TELNET_USER login user (default "root")

usage: NVR_HOSTS=192.168.1.100 NVR_TELNET_PW=pw \\
       python3 nvrpull_all.py <outdir> /media/usb1/nvrelay /media/usb1/dvr_app ...
"""
import socket, time, sys, re, binascii, hashlib, os

HOSTS = [h.strip() for h in os.environ.get("NVR_HOSTS", "192.168.1.100").split(",") if h.strip()]
PORT = int(os.environ.get("NVR_TELNET_PORT", "23"))
USER = os.environ.get("NVR_TELNET_USER", "root").encode()
PW = os.environ.get("NVR_TELNET_PW", "").encode()

outdir = sys.argv[1]; files = sys.argv[2:]
os.makedirs(outdir, exist_ok=True)

s = None
for attempt in range(40):
    for H in HOSTS:
        try:
            s = socket.create_connection((H, PORT), 10)
            print(f"connected {H}", flush=True); break
        except OSError as e:
            print(f"try {attempt+1} {H}: {e}", flush=True)
    if s:
        break
    time.sleep(3)
if s is None:
    sys.exit("could not connect")
s.settimeout(2)


def drain():
    try:
        return s.recv(65536)
    except Exception:
        return b""


init = drain(); resp = bytearray(); i = 0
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
time.sleep(0.4); drain()
s.sendall(USER + b"\r\n"); time.sleep(0.8); drain()
s.sendall(PW + b"\r\n");   time.sleep(1.5); drain()


def read_until(marker, overall=600):
    buf = b""; t0 = time.time(); s.settimeout(45)
    while time.time() - t0 < overall:
        try:
            d = s.recv(65536)
            if not d:
                break
            buf += d
            if buf.count(marker) >= 2:            # 1st = echoed cmd, 2nd = real output end
                break
        except socket.timeout:
            if buf.count(marker) >= 2:
                break
    return buf


for remote in files:
    name = os.path.basename(remote)
    START = f"__S_{name}__"; END = f"__E_{name}__"
    s.sendall(f"echo {START}; hexdump -v -e '16/1 \"%02x\" \"\\n\"' {remote}; echo {END}\r\n".encode())
    text = read_until(END.encode()).decode("latin1", "replace")
    if text.count(START) < 2 or text.count(END) < 2:
        print(f"FAIL {name}: markers missing", flush=True); continue
    body = text.rsplit(END, 1)[0].rsplit(START, 1)[1]
    hexstr = re.sub(r"[^0-9a-fA-F]", "", body)
    if len(hexstr) % 2:
        print(f"FAIL {name}: odd hex len {len(hexstr)}", flush=True); continue
    data = binascii.unhexlify(hexstr)
    with open(os.path.join(outdir, name), "wb") as f:
        f.write(data)
    print(f"OK {name}  {len(data)} B  md5={hashlib.md5(data).hexdigest()}", flush=True)
s.close()
