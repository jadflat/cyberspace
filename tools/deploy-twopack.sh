#!/bin/sh
# One-pass two-app deploy to the board: pi@192.168.2.200 (password pi).
# Run from anywhere; paths are resolved from this script's folder.
# sudo steps use `echo pi | sudo -S` (passwordless sudo is off).
set -e
cd "$(dirname "$0")/.."
PSCP='"/c/Program Files/PuTTY/pscp.exe" -batch -q -pw pi'
PLINK='"/c/Program Files/PuTTY/plink.exe" -batch -pw pi'
H=pi@192.168.2.200

# 1. the shared two-app module + helper next to cz.py (every app imports them here)
$PSCP czmulti.py czmulti_app.py cz.py $H:/home/pi/czapps/

# 2. the patched apps (fill in from the worker's table as each lands)
$PSCP abgames.py c64games.py msxgames.py chgames.py meshapp.py radio.py $H:/home/pi/czapps/
$PSCP chiptune/chiptune.py dj/czdj.py sys/btspk.py sys/stats.py sys/samba.py $H:/home/pi/czapps/

# 3. the C players, rebuilt
$PSCP bin/retroplay bin/chgplay $H:/home/pi/czapps/

# 4. wrappers with the CZ_MULTI guard -> /usr/local/bin (root)
$PSCP wrap/cz-arduboy wrap/cz-chgame wrap/cz-chiptune wrap/cz-radio-test sys/cz-btspk $H:/tmp/
$PLINK $H 'for f in cz-arduboy cz-chgame cz-chiptune cz-radio-test cz-btspk; do
    echo pi | sudo -S -p "" cp /tmp/$f /usr/local/bin/$f && echo pi | sudo -S -p "" chmod 755 /usr/local/bin/$f
done'

# 5. the self-healing keyboard watch (root service)
$PSCP tools/kbdwatch.sh tools/cz-kbd-watch.service $H:/tmp/
$PLINK $H 'echo pi | sudo -S -p "" cp /tmp/kbdwatch.sh /usr/local/sbin/cz-kbd-watch.sh &&
    echo pi | sudo -S -p "" chmod 755 /usr/local/sbin/cz-kbd-watch.sh &&
    echo pi | sudo -S -p "" cp /tmp/cz-kbd-watch.service /etc/systemd/system/ &&
    echo pi | sudo -S -p "" systemctl daemon-reload &&
    echo pi | sudo -S -p "" systemctl enable --now cz-kbd-watch'

# 6. restart the session so everything picks up (stop apps first; the broker too)
$PLINK $H 'pkill -f czmultid.py; pkill -f "cyberspace.py"; pkill -f abgames.py; true'
$PLINK $H 'export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus;
    setsid nohup /usr/bin/python3 -B /home/pi/czapps/cyberspace/czmultid.py >/tmp/czmultid.log 2>&1 </dev/null &
    sleep 1.5
    setsid nohup /home/pi/czapps/cyberspace/cz-cyberspace >/tmp/cyberspace.log 2>&1 </dev/null &'

echo deployed
