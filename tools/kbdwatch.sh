#!/bin/sh
# cz-kbd-watch: keep the tca8418's keypad-enable register set.
# Something on the board zeroes register 0x19 (keypad enable) on the tca8418c at
# i2c bus 1, address 0x34; when it flips, every key stops reaching the system
# until this write revives it. Verified live 2026-12-04: the one-byte write
# brings the keyboard back without a reboot.
# Runs as a root service; logs flips to the journal.
BUS=1
ADDR=0x34
REG=0x19
while true; do
    V=$(i2cget -y -f "$BUS" "$ADDR" "$REG" 2>/dev/null)
    if [ "$V" != "0x01" ]; then
        logger -t cz-kbd-watch "r19 was $V; rewriting 0x01"
        i2cset -y -f "$BUS" "$ADDR" "$REG" 0x01 2>/dev/null
    fi
    sleep 5
done
