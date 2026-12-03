#!/bin/bash
cd "$(dirname "$0")"
N=6
for i in $(seq 0 $((N-1))); do python3 render.py chunk $i $N > tmp/chunk_$i.log 2>&1 & done
wait
echo ALLDONE > tmp/render_done.txt
