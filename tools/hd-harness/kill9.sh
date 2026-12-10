rm -rf /tmp/czhd && cp -r /usr/share/cyberspace /tmp/czhd && cp /tmp/up/* /tmp/czhd/
pactl list short sinks | awk '{print $2}' > /tmp/sinks.txt
for s in $(cat /tmp/sinks.txt); do pactl get-sink-volume "$s" | head -1 | awk -v s="$s" '{print s, $5}'; done > /tmp/sinkvol.txt
for s in $(cat /tmp/sinks.txt); do pactl set-sink-volume "$s" 0%; done
cd /tmp && python3 -B /tmp/hl8.py /tmp/czhd > /tmp/hl8.out 2>&1 &
APP=$!
for i in $(seq 1 60); do sleep 1; grep -q "adopted after" /tmp/hl8.log 2>/dev/null && break; done
sleep 12
echo "before: $(pgrep -c -x mpv) mpv"; pgrep -a -x mpv | cut -c1-40
kill -9 $APP
sleep 2
echo "after kill -9: $(pgrep -c -x mpv) mpv"
pgrep -a -x mpv | cut -c1-60
while read s v; do pactl set-sink-volume "$s" "$v"; done < /tmp/sinkvol.txt
grep -E 'CmaFree' /proc/meminfo
