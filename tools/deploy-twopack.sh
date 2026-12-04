#!/bin/sh
# One-pass two-app deploy to the board: pi@192.168.2.200 (password pi).
# Run from anywhere; paths resolve from this script's folder.
# sudo steps use `echo pi | sudo -S` (passwordless sudo is off).
set -e
cd "$(dirname "$0")/../.."
pscp() { "/c/Program Files/PuTTY/pscp.exe" -batch -q -pw pi "$@"; }
plink() { "/c/Program Files/PuTTY/plink.exe" -batch -pw pi "$@"; }
H=pi@192.168.2.200

# 1. the shared two-app helper next to the apps (czmulti itself already lives in cyberspace/)
pscp czmulti_app.py $H:/home/pi/czapps/

# 2. the patched apps
pscp abgames.py c64games.py msxgames.py gbagames.py chgames.py meshapp.py radio.py $H:/home/pi/czapps/
pscp sys/btspk.py sys/stats.py sys/samba.py $H:/home/pi/czapps/sys/
pscp chiptune/chiptune.py $H:/home/pi/czapps/chiptune/chiptune.py
# dj/czdj.py is NOT deployed blind: the live DJ is 0.3.7x and the PC copy has drifted - merge by hand.

# 3. the rebuilt C players (retroplay has the guest fixes; chgplay still needs its chg_board link fix)
pscp bin/retroplay $H:/home/pi/czapps/

# 4. wrappers with the CZ_MULTI guard -> /usr/local/bin (root)
pscp wrap/cz-arduboy wrap/cz-chgame wrap/cz-chiptune wrap/cz-radio-test sys/cz-btspk $H:/tmp/
plink $H 'for f in cz-arduboy cz-chgame cz-chiptune cz-radio-test cz-btspk; do
    echo pi | sudo -S -p "" cp /tmp/$f /usr/local/bin/$f
    echo pi | sudo -S -p "" chmod 755 /usr/local/bin/$f
done'

# 4b. flag the guest-capable apps in the launcher's desktop entries (root)
plink $H 'for f in cz-c64 cz-chgame cz-chiptune cz-dj cz-gba cz-mesh cz-msx cz-radio-test cz-samba cz-stats cz-btspk; do
    d=/usr/share/APPLaunch/applications/$f.desktop
    grep -q X-CzMulti $d 2>/dev/null || echo pi | sudo -S -p "" sh -c "echo X-CzMulti=true >> $d"
done'

# 5. the self-healing keyboard watch (root service)
pscp cyberspace/tools/kbdwatch.sh cyberspace/tools/cz-kbd-watch.service $H:/tmp/
plink $H 'echo pi | sudo -S -p "" sh -c "cp /tmp/kbdwatch.sh /usr/local/sbin/cz-kbd-watch.sh && chmod 755 /usr/local/sbin/cz-kbd-watch.sh && cp /tmp/cz-kbd-watch.service /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now cz-kbd-watch"'

# 6. restart the two-app session so everything picks up (stop apps first; the broker too)
plink $H 'pkill -f czmultid.py; pkill -f cyberspace.py; pkill -f abgames.py; true'
plink $H 'export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
    setsid nohup /usr/bin/python3 -B /home/pi/czapps/cyberspace/czmultid.py >/tmp/czmultid.log 2>&1 </dev/null &
    sleep 1.5
    setsid nohup /home/pi/czapps/cyberspace/cz-cyberspace >/tmp/cyberspace.log 2>&1 </dev/null &'

# 6b. the broker as a boot-persistent user service (the guest list can never vanish again)
pscp cyberspace/tools/czmulti.service $H:/tmp/
plink $H 'mkdir -p ~/.config/systemd/user && cp /tmp/czmulti.service ~/.config/systemd/user/ &&
    systemctl --user daemon-reload && systemctl --user enable --now czmulti'

echo deployed
