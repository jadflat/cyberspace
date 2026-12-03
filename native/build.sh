#!/bin/sh
# Builds the native compositor next to the app. Run from the cyberspace folder on the device.
set -e
cc -O3 -fPIC -shared -o libczfast.so native/czfast.c
echo "built libczfast.so ($(stat -c%s libczfast.so) bytes)"
