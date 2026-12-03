#!/usr/bin/env bash
# deploy-nvr-admin.sh — set up PERSISTENT NVR web-admin (admin / blank) on the
# SMONET/JUAN K9608-2W (Hi3520D) after a firmware re-flash (or if the USB files are lost).
#
# What it does (all remote via ~/nvrsh.py, no physical access, no file transfer):
#   1. copies the box's real dvr_app to the USB and patches it (NOP the block-3 save)
#   2. writes dvr_app_chain so it injects the admin into block 3 right before dvr_app starts
#   3. builds the 1192-byte admin blob on the USB
#   4. ensures enable_log_forever = 1000000001 (activates the USB mount-bind hook)
#   5. verifies, then offers to reboot
#
# Prereqs on the USB (/media/usb1) from the camera-bypass setup: nvrelay + the dvr_app
# wrapper (telnetd + nvrelay + exec dvr_app_chain). This script (re)writes dvr_app_chain
# and dvr_app_patched only. Run on g1:  bash deploy-nvr-admin.sh
set -u
N="python3 $HOME/nvrsh.py"
PATCHED_MD5=3750324f9664de2502a31c8a66b47ee3
BLOB_MD5=539bd7bbf2042ee778e8c9b2652d7cbe

echo "[1/5] Copy + patch dvr_app -> /media/usb1/dvr_app_patched ..."
$N 'cp /root/dvr_app/dvr_app /media/usb1/dvr_app_patched' \
   'printf "\x00\x00\xa0\xe3\x1e\xff\x2f\xe1" | dd of=/media/usb1/dvr_app_patched bs=1 seek=2139464 conv=notrunc 2>/dev/null' \
   'chmod +x /media/usb1/dvr_app_patched' \
   'echo PATCHED:; md5sum /media/usb1/dvr_app_patched'

echo "[2/5] Write dvr_app_chain (injects admin into block 3 before dvr_app) ..."
$N 'cp /media/usb1/dvr_app_chain /media/usb1/dvr_app_chain.bak 2>/dev/null; printf "#!/bin/sh\numount /root/dvr_app/dvr_app\ndd if=/media/usb1/userblob.bin of=/dev/mtd3 bs=1 seek=196608 conv=notrunc 2>/dev/null\nexec /media/usb1/dvr_app_patched\n" > /media/usb1/dvr_app_chain' \
   'echo CHAIN:; cat /media/usb1/dvr_app_chain'

echo "[3/5] Build the admin blob /media/usb1/userblob.bin ..."
$N 'dd if=/dev/zero of=/media/usb1/userblob.bin bs=1 count=1192 2>/dev/null' \
   'printf "\x3a\xc1" | dd of=/media/usb1/userblob.bin bs=1 seek=0 conv=notrunc 2>/dev/null' \
   'printf "admin" | dd of=/media/usb1/userblob.bin bs=1 seek=24 conv=notrunc 2>/dev/null' \
   'printf "\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=504 conv=notrunc 2>/dev/null' \
   'printf "\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=516 conv=notrunc 2>/dev/null' \
   'printf "\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=528 conv=notrunc 2>/dev/null' \
   'printf "\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=540 conv=notrunc 2>/dev/null' \
   'printf "\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=544 conv=notrunc 2>/dev/null' \
   'printf "\x01\x01\x01\x01\x01\x01\x01\x01\x01\x01\x01\x01\x01" | dd of=/media/usb1/userblob.bin bs=1 seek=568 conv=notrunc 2>/dev/null' \
   'printf "\x04\xff\xe1\xff" | dd of=/media/usb1/userblob.bin bs=1 seek=1188 conv=notrunc 2>/dev/null' \
   'echo BLOB:; md5sum /media/usb1/userblob.bin'

echo "[4/5] Ensure enable_log_forever flag ..."
$N 'printf "1000000001" > /media/usb1/enable_log_forever; echo FLAG:; cat /media/usb1/enable_log_forever; echo'

echo "[5/5] Checks: patched dvr_app md5 should be $PATCHED_MD5 ; blob md5 should be $BLOB_MD5"
echo "If both match and CHAIN shows 4 lines ending in 'exec /media/usb1/dvr_app_patched', reboot:"
echo "    $N 'reboot'"
echo "Then wait ~2 min and log in to the NVR web UI as admin / (blank)."
