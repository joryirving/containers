#!/usr/bin/env bash
set -euo pipefail

repository=$1
revision=$2
destination=$3

[[ "$revision" =~ ^[a-f0-9]{40}$ ]]
git clone --filter=blob:none --no-checkout "$repository" "$destination"
git -C "$destination" fetch --depth 1 origin "$revision"
git -C "$destination" checkout --detach FETCH_HEAD
test "$(git -C "$destination" rev-parse HEAD)" = "$revision"
