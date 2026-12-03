# Jailbreaking a cloud-locked wireless NVR — SMONET / JUAN K9608-2W (HiSilicon Hi3520D)

Turning a cheap, cloud-only 8-channel wireless NVR into a fully local, scriptable
system: **root shell, cloud-free camera streaming, local recording, recovered web
admin, and self-healing** — without soldering, without re-pairing the cameras, and
reversible at any time (just pull the USB stick).

> **Device:** SMONET-branded **JUAN K9608-2W** · SoC **HiSilicon Hi3520D** ·
> **HiLinux / BusyBox v1.20.2** · 8 wireless cameras on the NVR's own WiFi AP.
> Everything is driven from a home server (**"the server"**, Ubuntu) over the LAN;
> the NVR is never physically opened.
>
> ⚠️ **Educational write-up of work on my own hardware.** IPs/credentials here are
> placeholders — set yours via environment variables (see `scripts/`).

---

## What works now

- 🔓 **Root shell** over telnet, persistently, via a USB boot-hook
- 📹 **Cloud-free live view** of all 8 cameras (vendor P2P / EseeCloud dropped)
- 💾 **24/7 local recording** on the server (per-camera `.mkv`, 30-day retention)
- 🔑 **Recovered web admin** (`admin` / blank) that survives every reboot
- ▶️ **NVR HDD playback + settings** usable again through a local viewer
- ♻️ **Self-healing**: a watchdog reboots the NVR when its admin API wedges
- 📦 **Full USB backup** so a dead stick is a 5-minute rebuild

Nothing touches the cameras (no re-pairing, no ladders); every piece is reversible.

---

## Architecture

```mermaid
flowchart LR
    subgraph NVR["NVR box (Hi3520D) — WiFi AP for the cameras"]
        AP["WiFi AP 172.20.14.x<br/>(AP-isolated)"]
        RELAY["nvrelay<br/>TCP relay :8030-8037"]
        APP["dvr_app (patched)<br/>+ telnetd + admin hook"]
    end
    CAMS["8x WiFi cameras<br/>172.20.14.30-.37<br/>(bubble / H.264)"] --- AP
    AP --- RELAY
    RELAY -->|"G1 reaches each cam<br/>via the relay"| DEMUX
    subgraph SERVER["Home server (Ubuntu)"]
        DEMUX["bubble demuxer (Python)<br/>3-step handshake -> H.264"]
        FFMPEG["ffmpeg"]
        GO2RTC["go2rtc"]
        REC["nvr-rec@camN<br/>24/7 .mkv, 30-day"]
        VIEW["CamView<br/>WebRTC live + playback"]
        WD["nvr-api-watchdog"]
    end
    DEMUX --> FFMPEG --> GO2RTC
    GO2RTC --> VIEW
    GO2RTC --> REC
    APP -. "gw.cgi admin API<br/>(settings, HDD playback)" .-> VIEW
    WD -. "reboot on hard-lock" .-> APP
```

The cameras are AP-isolated, so the server can't reach them directly — but the **NVR
box** can (it's their gateway). `nvrelay` bridges each camera to a port the server can
hit; a Python demuxer speaks the cameras' **"bubble"** protocol and pulls raw H.264,
which feeds **go2rtc** for both WebRTC live view and the 24/7 recorders. The NVR's own
cloud/streaming stack is completely bypassed.

---

## The hardware & flash layout

| | |
|---|---|
| NVR | SMONET / JUAN **K9608-2W**, 8 wireless channels |
| SoC | HiSilicon **Hi3520D** (ARM) |
| OS | HiLinux, **BusyBox v1.20.2** (2017) |
| Cameras | 8× WiFi IP cameras on the NVR's own AP (WPA2-PSK) |
| Camera subnet | `172.20.14.30–.37` = cam1…cam8 (the NVR's factory AP subnet) |

`cat /proc/mtd`:

| mtd | name | size | holds |
|-----|------|------|-------|
| mtd0 | U | 0x50000 | U-Boot |
| mtd1 | E | 0x10000 | U-Boot env |
| mtd2 | L | 0x20000 | logo |
| mtd3 | **C** | **0x60000** | **Config** (user table, device info, camera records) |
| mtd4 | K | 0x280000 | kernel |
| mtd5 | R | 0xCA0000 | rootfs (squashfs, read-only) |

---

## 1. The problem: a firmware re-flash bricked everything useful

The unit was **re-flashed to the latest vendor firmware** (writing new partition
images to the mtd devices with a small on-box Python script, `reflash_live.py`; the
original partitions were dumped first as a safety net). The new firmware:

1. **Killed every one of the NVR's own streaming paths** — `bubble://`, the port-80
   HTTP stream, RTSP, and snapshots all went dead.
2. **Broke the web admin** — login returned **"user inexistence"**; the admin account
   was gone and re-creating it never survived a reboot.

Two problems to solve: get video **without** the NVR's cooperation, and get the web
admin back for good.

---

## 2. Getting (and keeping) root

The firmware honours a USB boot-hook: with `enable_log_forever` = `1000000001` on the
stick, the boot script bind-mounts `/media/usb1/dvr_app` over the stock binary and runs
it — arbitrary code at boot, as root. Our wrapper (`scripts/dvr_app`):

```sh
#!/bin/sh
/usr/sbin/telnetd &                       # root shell on :23
cp /media/usb1/nvrelay /tmp/nvrelay        # camera relay
chmod +x /tmp/nvrelay
/tmp/nvrelay :8030 172.20.14.30:80 &       # one relay per camera (...:8037 -> .37)
# ... :8031..:8037 ...
exec /media/usb1/dvr_app_chain "$@"        # -> admin fix -> the real app
```

From the server, a ~40-line stdlib telnet client (`scripts/nvrsh.py`) logs in as root
and runs commands; everything else is built on it.

> **Network reality:** only **server → NVR** connections work; the NVR can't initiate
> connections back (AP/client isolation), and one of its addresses is a flaky WiFi
> uplink. Drive the NVR over its stable management IP, and any "pull a file off the
> box" rides the server→NVR telnet channel (see §6).

---

## 3. The camera bypass (video without the NVR)

```mermaid
sequenceDiagram
    participant S as Server
    participant R as nvrelay (on NVR)
    participant C as Camera (172.20.14.3x)
    S->>R: connect :803x
    R->>C: open :80
    S->>C: bubble handshake (3 steps)
    C-->>S: raw H.264 stream (via relay)
    Note over S: Python demux -> ffmpeg -> go2rtc<br/>(WebRTC live + 24/7 .mkv)
```

Cameras speak a **"bubble"** protocol: a 3-step handshake, then raw H.264
(`bubble://…?ch=N&stream=0`, stream 0 = main). They allow multiple simultaneous
connections, so the server pulls alongside whatever the NVR is doing. go2rtc fans each
stream out to WebRTC live view and to `nvr-rec@camN` recorders (single pull per cam).

---

## 4. Recovering the web admin — and making it stick

The re-flashed firmware's config-save is broken: it **erases** the user table but can't
write it back, so the admin is lost on every boot → *"user inexistence."*

### Where the user table lives

mtd3 (Config, 6× 64 KB blocks): block 0 = `<para>` + camera records; **block 3
(`0x30000`) = USER table**; block 5 = DeviceInfo JSON.

The user table is a **1192-byte (0x4A8) blob** at `0x30000`, loaded by `dvr_app` via
`fopen("/dev/mtdblock3") → fseek(0x30000) → fread(1192)`. Structure-of-arrays (max 12
users), reverse-engineered with capstone (objdump can't do this ARM):

| field | offset | notes |
|-------|--------|-------|
| CRC16 | 0x000 (u16) | CRC-16/X-25 over bytes [2..1192], little-endian |
| username[12] | 0x018 | 20 bytes each |
| password[12] | 0x108 | 20 bytes each, **plaintext** |
| bValid[12] | 0x1F8 | 1 = slot in use |
| bIsSurperUser[12] | 0x204 | super-user flag |
| bDeleteForbid[12] | 0x210 | |
| count / count2 | 0x21C / 0x220 (u32) | users / super-users |
| auth/attr[12] | 0x238 | 50 bytes each (first 13 = permission flags) |

**CRC-16/X-25**: poly `0x1021` reflected (`0x8408`), init `0xFFFF`, xor-out `0xFFFF`.
A known-good "`admin` / blank / super-user" record is just those fields set, CRC
`3a c1`, trailer `04 ff e1 ff` at `0x4A4`.

### The three gotchas

1. **`/dev/mtdblock3` (block device) silently drops writes** — `dd` reports success,
   flash stays `0xFF`. The **char device `/dev/mtd3`** commits (onto an already-erased
   `0xFF` block — no `flash_erase`/`nandwrite` here, but a fresh re-flash leaves it erased).
2. **`dvr_app` erases block 3 every boot** (broken save), *and* an earlier boot stage
   erases it too — a one-time write never persists.
3. **Don't `SIGSTOP dvr_app`** — the hardware watchdog reboots the box.

### The persistent fix

```mermaid
flowchart TD
    A["run_app.sh (boot)"] --> B["bind-mount USB dvr_app wrapper"]
    B --> C["telnetd + nvrelay x8"]
    C --> D["dvr_app_chain:<br/>write admin -> /dev/mtd3 (block 3)"]
    D --> E["exec dvr_app_patched<br/>(user-save NOP'd)"]
    E --> F["reads a valid admin, never erases it"]
    F --> G["web login works (admin / blank)"]
```

Two parts on the USB hook:

**(a) Patched `dvr_app`** — NOP its user-save so it never erases block 3. Patch **8
bytes at file offset `0x20a548`**: `38 40 2d e9 88 15 01 e3` → `00 00 a0 e3 1e ff 2f e1`
(`mov r0,#0; bx lr`) → `dvr_app_patched`.

**(b) `dvr_app_chain`** — writes the admin into block 3 at the *last possible moment*,
after the early eraser, right before the app starts:

```sh
#!/bin/sh
umount /root/dvr_app/dvr_app
dd if=/media/usb1/userblob.bin of=/dev/mtd3 bs=1 seek=196608 conv=notrunc 2>/dev/null
exec /media/usb1/dvr_app_patched
```

Every reboot re-writes the admin before the app reads it. **Web login works and
survives reboots; cameras untouched.** Re-deployable after a future re-flash with
`scripts/deploy-nvr-admin.sh` (all remote, no file transfer).

---

## 5. NVR HDD playback + settings — and the login that rots

With admin back, the viewer reaches the NVR's credentialed `gw.cgi` API (`<envload>`
for settings, `<recsearch>` for HDD recordings). It worked, then kept wedging.

**Finding:** the admin login **degrades over uptime** — it alternates OK / `errno 4`
(worn flash / dual user-table slot); after enough failures the recorder **hard-locks**
the login (`remain="-1"`), and *only a reboot clears it* (its own ~5-min cooldown
doesn't). A fresh boot always restores it (the USB hook re-writes a clean admin), so
**reboot = cure, not cause.**

**The hammer:** the viewer's motion poller was running a credentialed `<recsearch>`
**every 40 s** → bursts of logins → hard-lock within ~30 min of every boot. Disabling
that poller (it wasn't needed) keeps the API healthy and playback/settings just work.

**The safety net:** `scripts/nvr-api-watchdog.py` (systemd timer, every 15 min) probes
the API; on persistent `errno 4` it reboots the NVR over telnet, with a **6-hour brake**
so it can never loop — and logs API health every 15 min as a free uptime monitor.

---

## 6. Getting files off the box (the hardest plumbing)

The box has **no base64 / gzip / nc**, **can't initiate** connections to the server
(so tftp/wget "push" fails), and its `od` is **BusyBox od** (no `-A/-t/-v`). The method
that works: ride the server→NVR telnet channel and encode with **hexdump**:

```
hexdump -v -e '16/1 "%02x" "\n"'     # per-byte hex, newline every 16 bytes
```

The newline every 16 bytes is **essential** — without it hexdump buffers the whole
multi-MB file as one line and stalls. `scripts/nvrpull_all.py` runs this per file,
reads until a per-file sentinel appears **twice** (the first hit is the echoed command
line), strips non-hex, and writes the bytes to disk — md5-verified.

---

## 7. USB backup & restore

The whole jailbreak lives on one USB stick. The only **irreplaceable** file is the
`nvrelay` binary; everything else is a short script or rebuildable. Back up the stick's
essentials to the server (`nvrelay`, `dvr_app`, `dvr_app_chain`, `userblob.bin`,
`enable_log_forever`, `mtd3_backup.bin`, `reflash_live.py`), md5-verified.
`dvr_app_patched` (10 MB) isn't backed up — `deploy-nvr-admin.sh` rebuilds it.

**Restore (dead/replaced USB, box alive):** copy the files onto a fresh FAT32 stick,
`chmod +x` the binaries, plug in, run `deploy-nvr-admin.sh` once to regenerate
`dvr_app_patched`, reboot. Keep an off-box copy too, in case the server dies.

---

## Scripts

| file | what it does |
|------|--------------|
| `scripts/nvrsh.py` | stdlib telnet client: run commands on the NVR as root |
| `scripts/nvrpull_all.py` | pull files off the box over telnet (hexdump channel) |
| `scripts/tftp_recv.py` | tiny receive-only TFTP server (early attempt; kept for reference) |
| `scripts/dvr_app` | USB boot wrapper: telnetd + nvrelay ×8 + chain |
| `scripts/dvr_app_chain` | writes the admin into mtd3, then exec's the patched app |
| `scripts/deploy-nvr-admin.sh` | rebuild the admin-recovery USB files from the live box |
| `scripts/nvr-api-watchdog.py` | reboot the NVR when its gw.cgi admin API hard-locks |
| `docs/admin-recovery.md` | focused write-up of just the admin recovery |

> Set `NVR_HOST`, `NVR_TELNET_USER`, `NVR_TELNET_PW` (and for the watchdog,
> `NVR_HTTP_HOST`) via environment — the scripts no longer hard-code them.

---

## Lessons worth repeating

- Write flash via the **char** mtd device (`/dev/mtd3`), not `mtdblock`.
- On a worn/dual-slot login, **don't retry** a rejected login — each failure renews the
  lockout. A reboot is the only reliable reset.
- BusyBox `od` ≠ GNU `od`; use `hexdump -e` and **add newlines** for big dumps.
- A WiFi extender that rewrites client MACs breaks any fixed-IP device map — it didn't
  help the weak cameras here.
- Keep everything on a removable USB hook → every change is reversible by pulling it.

*Built end-to-end from a home server over the network; the NVR was never opened.*
