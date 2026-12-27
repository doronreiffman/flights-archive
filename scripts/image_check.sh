#!/bin/sh
# Prove a built image of the nightly model build (docs/nightly-container.md, section 2):
#   sh scripts/image_check.sh <image>
# CI runs it on every push, and the deploy script before it pushes an image, since a pushed tag cannot be replaced.
# Exit 0 only when all four hold: the image is for arm64, the processor the task runs on; its program does not run as
# root; its code is the files git holds, no more and no fewer; and its alert drill fails in its own words. Otherwise it
# names the first that does not hold and exits 1. No run of the image has a network, and the drill's two bucket names
# are made up.
set -eu
LINE='alert drill: nothing was read or written'
ROOT=$(cd "$(dirname "$0")/.." && pwd)

if [ "$#" -ne 1 ]; then
  echo "give one image and nothing else: sh scripts/image_check.sh <image>" >&2
  exit 1
fi
image=$1
wrong() {
  printf '%s\n' "$image: $1" >&2
  exit 1
}

machine=$(docker image inspect --format '{{.Architecture}}' "$image") || wrong "docker cannot read it"
[ "$machine" = arm64 ] || wrong "built for $machine, not arm64"

user=$(docker run --rm --network none --entrypoint id "$image" -u) || wrong "its user's id cannot be read"
# 0 is root. An answer that is no number fails the comparison too, whose own complaint is not shown.
[ "$user" -gt 0 ] 2>/dev/null || wrong "its user id is \"$user\", not a number above 0"

# Compiled files are left out: Python writes them where it can, and git holds none.
held=$(docker run --rm --network none --entrypoint find "$image" /app ! -type d ! -name '*.pyc') ||
  wrong "its files cannot be listed"
tracked=$(git -C "$ROOT" ls-files src/model src/nightly) || wrong "git cannot list the files it should hold"
tracked=$(printf '%s\n' "$tracked" | sed 's|^src/|/app/|')
not_in() {  # the lines of $1 that $2 lacks; grep's exit 1 is "none", anything above it an error that ends the script
  printf '%s\n' "$1" | grep -vxF -e "$2" || [ "$?" -eq 1 ]
}
extra=$(not_in "$held" "$tracked")
missing=$(not_in "$tracked" "$held")
[ -z "$extra$missing" ] || wrong "its files are not the ones git holds
too many: ${extra:-none}
missing: ${missing:-none}"

code=0
said=$(docker run --rm --network none -e ARCHIVE_BUCKET=drill-archive -e MODEL_BUCKET=drill-models \
  "$image" --drill 2>&1) || code=$?
case "$said" in
  *"$LINE"*) ;;
  *) wrong "the drill did not say \"$LINE\" (exit $code):
$said" ;;
esac
[ "$code" -eq 1 ] || wrong "the drill ended with exit $code, not 1"
echo "$image: arm64, not root, the files git holds, and the drill fails as it should"
