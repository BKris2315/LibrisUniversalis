#!/bin/sh
# Build from a clean virtual environment on the target Linux distribution.
set -eu
cd "$(dirname "$0")/../.."
out=dist/LibrisUniversalis
mkdir -p "$out"
python packaging/linux/bundle.py "$out/_internal"
cc -O2 -Wall -Wextra -o "$out/LibrisUniversalis" packaging/linux/launcher.c
cp LICENSE "$out/"
"$out/LibrisUniversalis" list
