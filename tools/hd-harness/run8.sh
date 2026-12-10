rm -rf /tmp/czhd && cp -r /usr/share/cyberspace /tmp/czhd && cp /tmp/up/* /tmp/czhd/
pactl list short sinks | awk '{print $2}' > /tmp/sinks.txt
for s in $(cat /tmp/sinks.txt); do pactl get-sink-volume "$s" | head -1 | awk -v s="$s" '{print s, $5}'; done > /tmp/sinkvol.txt
for s in $(cat /tmp/sinks.txt); do pactl set-sink-volume "$s" 0%; done
: > /tmp/cz-vkeys.log
cd /tmp && python3 -B /tmp/hl8.py /tmp/czhd > /tmp/hl8.out 2>&1
echo "exit $?"
while read s v; do pactl set-sink-volume "$s" "$v"; done < /tmp/sinkvol.txt
pgrep -a mpv | cut -c1-60
cat /tmp/hl8.log
grep -E 'hd preload|hd spawn|hd adopted|warm-up|vphase (enter|hd_first)|hd first|hd done|hd start failed|hd loadfile|never|Traceback' /tmp/cz-vkeys.log | cut -c1-110
tail -5 /tmp/hl8.out
