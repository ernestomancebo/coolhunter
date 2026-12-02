#!/bin/sh
set -eu

dest=$1
mkdir -p "$dest"
tmp=$(mktemp "$dest/.modanet.XXXXXXXX")
trap 'rm -f "$tmp"' EXIT
trap 'exit 1' HUP INT TERM

fetch() {
    name=modanet2018_instances_$1.json
    expected=$2
    file=$dest/$name
    if [ -f "$file" ] && [ "$(shasum -a 256 < "$file" | cut -d ' ' -f 1)" = "$expected" ]; then
        echo "Verified $file"
        return
    fi
    curl --fail --location --show-error --silent --retry 3 \
        "https://media.githubusercontent.com/media/eBay/modanet/master/annotations/$name" -o "$tmp"
    actual=$(shasum -a 256 < "$tmp" | cut -d ' ' -f 1)
    if [ "$actual" != "$expected" ]; then
        echo "Unexpected SHA-256 for $name: $actual" >&2
        exit 1
    fi
    mv -f "$tmp" "$file"
    echo "Downloaded and verified $file"
    tmp=$(mktemp "$dest/.modanet.XXXXXXXX")
}

fetch train b8a3fd0dcfa8d6f209a0cef88cedd76decbf593bf47b4246504f681b7fb625af
fetch val b7d2d3266b0594f3e16831008b58770334e375eb58fda0be141005c5fd4854d2
