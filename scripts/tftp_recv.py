#!/usr/bin/env python3
"""Minimal receive-only TFTP server (WRQ/upload only), stdlib only.
Used to pull files OFF the NVR box (which has a tftp client but no httpd/nc)
onto g1: run this on g1, then `tftp -p` each file from the box to it.
Usage: python3 tftp_recv.py <out_dir>   (listens on udp/6969)"""
import socket, os, sys, struct

PORT = int(os.environ.get("TPORT", "6969"))
OUTDIR = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUTDIR, exist_ok=True)
srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
srv.bind(("0.0.0.0", PORT))
print(f"TFTP recv on udp/{PORT} -> {OUTDIR}", flush=True)

while True:
    data, addr = srv.recvfrom(4096)
    if len(data) < 2 or struct.unpack("!H", data[:2])[0] != 2:   # WRQ only
        continue
    fields = data[2:].split(b"\x00")
    fname = os.path.basename(fields[0].decode("latin1", "replace")) or "unnamed"
    dst = os.path.join(OUTDIR, fname)
    print("WRQ", fname, flush=True)
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t.bind(("0.0.0.0", 0))
    t.settimeout(15)
    t.sendto(struct.pack("!HH", 4, 0), addr)        # ACK block 0 (ignore options -> 512B blocks)
    f = open(dst, "wb")
    expected, ok = 1, True
    while True:
        try:
            pkt, a = t.recvfrom(4096)
        except socket.timeout:
            print("  timeout", flush=True); ok = False; break
        if len(pkt) < 4 or struct.unpack("!H", pkt[:2])[0] != 3:   # DATA only
            continue
        blk = struct.unpack("!H", pkt[2:4])[0]
        if blk == (expected & 0xFFFF):
            payload = pkt[4:]
            f.write(payload)
            t.sendto(struct.pack("!HH", 4, blk), a)
            expected += 1
            if len(payload) < 512:
                break
        else:
            t.sendto(struct.pack("!HH", 4, blk), a)   # duplicate: re-ACK
    f.close(); t.close()
    print(f"  {'done' if ok else 'INCOMPLETE'} {fname} {os.path.getsize(dst)} bytes", flush=True)
