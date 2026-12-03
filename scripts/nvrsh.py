#!/usr/bin/env python3
# Minimal telnet client for the NVR: log in as root and run commands.
#
# Config via environment (no secrets are hard-coded):
#   NVR_HOST        the NVR's IP          (default 192.168.1.100 — change it)
#   NVR_TELNET_PW   the root password     (REQUIRED — set this)
#   NVR_TELNET_USER login user            (default "root")
#   NVR_TELNET_PORT telnet port           (default 23)
#
# usage: NVR_HOST=192.168.1.100 NVR_TELNET_PW=yourpw python3 nvrsh.py 'id' 'uname -a'
import socket, time, sys, os

H = os.environ.get("NVR_HOST", "192.168.1.100")
P = int(os.environ.get("NVR_TELNET_PORT", "23"))
USER = os.environ.get("NVR_TELNET_USER", "root").encode()
PW = os.environ.get("NVR_TELNET_PW", "").encode()
CMDS = sys.argv[1:] or ["id", "uname -a"]


def clean(b):
    r = bytearray(); i = 0
    while i < len(b):
        if b[i] == 255 and i + 2 < len(b):
            i += 3                                  # strip telnet IAC (3 bytes)
        elif b[i] == 255:
            break
        else:
            r.append(b[i]); i += 1
    return bytes(r).decode("latin1", "replace")


def rd(t=2.0):
    s.settimeout(t); o = b""
    try:
        while True:
            d = s.recv(8192)
            if not d:
                break
            o += d
    except socket.timeout:
        pass
    except Exception:
        pass
    return o


s = socket.create_connection((H, P), 10)
init = rd(2)
resp = bytearray(); i = 0                            # refuse all telnet option negotiation
while i + 2 < len(init):
    if init[i] == 255:
        c = init[i + 1]; opt = init[i + 2]
        if c == 253:
            resp += bytes([255, 252, opt])           # DO   -> WONT
        elif c == 251:
            resp += bytes([255, 254, opt])           # WILL -> DONT
        i += 3
    else:
        i += 1
if resp:
    s.sendall(bytes(resp))
time.sleep(0.4); rd(1.0)
s.sendall(USER + b"\r\n"); time.sleep(0.8); rd(1.5)
s.sendall(PW + b"\r\n");   time.sleep(1.5)
print(clean(rd(2.0)), end="")
for c in CMDS:
    s.sendall(c.encode() + b"\r\n"); time.sleep(0.8)
    print("\n========[ " + c + " ]========")
    print(clean(rd(2.5)), end="")
s.close(); print()
