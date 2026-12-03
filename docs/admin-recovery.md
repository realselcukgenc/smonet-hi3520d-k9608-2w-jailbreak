# SMONET / JUAN K9608-2W (HiSilicon Hi3520D) — NVR web-admin PERSISTENT recovery

**Status: SOLVED & PERSISTENT (Dec 2 2026).** Web login works (`admin` / blank) and
survives every reboot. Cameras are never touched.

**Symptom:** NVR web login fails with *"user inexistence"* — the admin user is gone,
and re-creating it never sticks across a reboot. Caused by the re-flashed firmware:
its config-save path (`/dev/mtdblock3` block device) silently fails to write — it
**erases** the user block but can't write it back — so `dvr_app` loses the user table
on every boot and never re-creates a valid admin.

Box access: root telnet via `~/nvrsh.py` on g1. Writable+persistent store: the USB
stick at `/media/usb1` (vfat). Rootfs is squashfs (read-only).

---

## 1. Where the user table lives

`cat /proc/mtd` → **mtd3 "C" (Config), 0x60000 (384 KB)**, six 64 KB blocks:

| block | offset | holds |
|-------|--------|-------|
| 0 | 0x00000 | `<para>` + **camera records** (keep!) |
| 3 | **0x30000** | **USER table** (the one we fix) |
| 5 | 0x50000 | DeviceInfo JSON (keep!) |

## 2. User block = a 1192-byte (0x4A8) binary blob at 0x30000

`dvr_app` load = `fopen("/dev/mtdblock3","rb") → fseek(0x30000) → fread(1192)`.
Layout (structure-of-arrays, MAX 12 users):

| field | offset | notes |
|-------|--------|-------|
| CRC16 | 0x000 (u16) | CRC-16/X-25 over bytes [2..1192], LE |
| username[12] | 0x018 | 20 bytes each |
| password[12] | 0x108 | 20 bytes each, **plaintext** |
| bValid[12] | 0x1F8 | 1 byte each (1 = slot in use) |
| bIsSurperUser[12] | 0x204 | 1 byte each |
| bDeleteForbid[12] | 0x210 | 1 byte each |
| count | 0x21C (u32) | number of users |
| count2 | 0x220 (u32) | number of super-users |
| auth/attr[12] | 0x238 | 50 bytes each (first 13 = permission flags) |

**CRC-16/X-25**: poly 0x1021 reflected (0x8408), init 0xFFFF, xorout 0xFFFF, LE at
bytes 0..1. (Table lives in `dvr_app` at vaddr 0x900e7c.)

## 3. The known-good "admin / blank / super-user" record

1192 bytes, md5 `539bd7bbf2042ee778e8c9b2652d7cbe`. Non-zero bytes only:

| offset | bytes | meaning |
|--------|-------|---------|
| 0x000 | `3a c1` | CRC16 |
| 0x018 | `admin` | username[0] |
| 0x1F8 | `01` | bValid[0] |
| 0x204 | `01` | bIsSurperUser[0] |
| 0x210 | `01` | bDeleteForbid[0] |
| 0x21C | `01` | count = 1 |
| 0x220 | `01` | count2 = 1 |
| 0x238 | `01`×13 | all permissions on |
| 0x4A4 | `04 ff e1 ff` | trailing marker |

password[0] = all-zero = blank. To set a password: write ASCII at 0x108 (≤20 chars),
recompute the CRC over [2..1192].

## 4. The two gotchas that make this hard

1. **`/dev/mtdblock3` (block device) silently DROPS writes** on this box — `dd` reports
   success, flash is unchanged, and the driver's read-modify-erase leaves the block at
   `0xFF`. Writing via the **char device `/dev/mtd3`** DOES commit.
2. **There is no `flash_erase`/`nandwrite`/`flashcp`.** You can only write onto an
   already-erased (`0xFF`) block. A re-flash leaves block 3 erased, so writes land.
3. **`dvr_app` erases block 3 on every boot** (its broken save) AND an earlier boot
   stage erases it too, so a one-time write never persists. Also: do NOT SIGSTOP
   `dvr_app` — the hardware watchdog reboots the box.

## 5. THE PERSISTENT SOLUTION (what is deployed and working)

Two parts, both riding the existing USB `mount --bind` boot hook
(`enable_log_forever` = `1000000001` makes `run_app.sh` bind `/media/usb1/dvr_app`
over `/root/dvr_app/dvr_app`):

### (a) Patched `dvr_app` — stops it erasing block 3
Copy the real binary and NOP its user-save function so it never writes/erases block 3:
- real `dvr_app`: size 10368920, md5 `6dcbd80ced3a093028f390d9ea3e5ef6`
- patch **8 bytes at file offset 2139464 (0x20a548)**:
  `38 40 2d e9 88 15 01 e3` (push…)  →  `00 00 a0 e3 1e ff 2f e1` (`mov r0,#0; bx lr`)
- patched `dvr_app`: md5 `3750324f9664de2502a31c8a66b47ee3`
Stored on USB as `/media/usb1/dvr_app_patched`.

### (b) `dvr_app_chain` — writes the admin into block 3 right before `dvr_app` starts
This is the decisive timing: write block 3 AFTER the early boot-stage eraser, at the
very last moment before `exec`. `/media/usb1/dvr_app_chain`:
```sh
#!/bin/sh
umount /root/dvr_app/dvr_app
dd if=/media/usb1/userblob.bin of=/dev/mtd3 bs=1 seek=196608 conv=notrunc 2>/dev/null
exec /media/usb1/dvr_app_patched
```
`/media/usb1/userblob.bin` = the 1192-byte admin blob (md5 `539bd7bb…`).

### Boot flow (self-sustaining)
```
run_app.sh → (bind) /media/usb1/dvr_app  [telnetd + nvrelay x8]
          → dvr_app_chain: umount; WRITE admin→block3 (via /dev/mtd3); exec dvr_app_patched
          → dvr_app_patched reads block3 (valid admin), never erases it → web login works
```
Every reboot re-writes the admin before `dvr_app` reads it, so it always works.

## 6. Rebuild after a firmware re-flash (USB survives, but verify the files)

A re-flash erases block 3 (good — writable) but leaves the USB intact. If the USB
files are lost, recreate them with `deploy-nvr-admin.sh` (sent alongside this doc):
it copies `/root/dvr_app/dvr_app` → USB, patches it, writes `dvr_app_chain` and
`userblob.bin`, confirms `enable_log_forever`=`1000000001`, and reboots. All remote,
no physical access, no file transfer.

## 7. Reverting
- To go back to stock behaviour: restore the original chain
  (`cp /media/usb1/dvr_app_chain.orig2 /media/usb1/dvr_app_chain`) or remove
  `/media/usb1/enable_log_forever` (disables the whole USB injection, incl. nvrelay).
- Nothing here touches cameras (block 0) or device info (block 5).
