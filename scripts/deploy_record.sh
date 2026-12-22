#!/bin/sh
# Build and deploy the nightly record's stack, flights-archive-record (docs/nightly-record.md, "Deploy and prove"):
#   sh scripts/deploy_record.sh DISABLED   # the schedule switched off
#   sh scripts/deploy_record.sh ENABLED    # the schedule switched on
# The state is always given: with a default, a redeploy that left it out would switch a live schedule off unasked.
# This writes to AWS: run it only on the owner's go, in a terminal window of its own, since it needs a real terminal
# to turn echo off and to ask for confirmation. It deploys only from a clean tree: no changed, staged or new file
# (what git ignores does not count). So the commit it passes to the stack, git rev-parse HEAD, names the code deployed;
# each night's note carries it (section 4). It reads the model's bucket name from that stack's outputs, read only, and
# checks its prefix, so no bucket name is written here. It asks for two addresses and prints neither: the record
# check's own healthchecks.io ping address, read with echo off, and the address the record's emails go to, read with
# echo on; once the stack has them, Enter keeps either. sam deploy then asks for confirmation before it applies the
# change set. Nothing is deployed unless every check passes.
#
# It also deploys only when the four frozen timeline files, load.py, counting.py, rates.py and record.py in
# src/timeline/, are as tag record-v1 holds them (section 10, "Packaging"). The function's package is src/, those four
# files with it, and it runs them as the frozen record. Under condition 2 of "The record" (docs/flight-lookup.md) a
# change to one of them is a new version or housekeeping: the owner's to rule on, and a design change of its own,
# which is what changes this check. A tag that cannot be read here, as in a clone without tags, stops it too, and no
# option skips the check. It covers only these four files: src/model/ already differs from the tag, after the lighter
# build's proven housekeeping.
#
# The other stacks are each a bare command away: the root samconfig.toml names the collector's stack, the root
# .aws-sam/build is the collector's build folder, and model-stack/ and publish-stack/ have their own. So this script
# works in record-stack/ only, names the template and the build folder on its sam build and the stack on its sam
# deploy, and refuses a record-stack/samconfig.toml that does not name the record stack, since a sam command typed in
# that folder follows it.
set -eu
PROFILE=flights-sam
REGION=il-central-1
EXPECTED=arn:aws:iam::137953273942:user/doron-admin
STACK=flights-archive-record
TAG=record-v1

ROOT=$(cd "$(dirname "$0")/.." && pwd)
FOLDER=$ROOT/record-stack

# One argument, DISABLED or ENABLED: none, or anything else, a stack name included, is refused.
case "$#:${1:-}" in
  1:DISABLED | 1:ENABLED) state=$1 ;;
  *) echo "give the schedule's state, DISABLED or ENABLED, and nothing else; nothing deployed" >&2; exit 1 ;;
esac
if ! grep -qsxF "stack_name = \"$STACK\"" "$FOLDER/samconfig.toml"; then
  echo "$FOLDER/samconfig.toml has no line stack_name = \"$STACK\"; nothing deployed" >&2
  exit 1
fi
# A changed, staged or new file in this repository stops the deploy, whatever git's status.showUntrackedFiles says.
# What git ignores does not: sam build's own folder, record-stack/.aws-sam, is ignored, but so would be a file inside
# src/ that a .gitignore pattern matches, which this check does not see. Checked before the identity check, and again
# just before the commit is read, since the prompts below wait on a person and the tree could change meanwhile.
clean_tree() {
  if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then
    echo "$ROOT is not a git checkout that git can read; nothing deployed" >&2
    exit 1
  fi
  if [ -n "$changes" ]; then
    echo "the tree has changes no commit holds (git status --porcelain --untracked-files=normal lists them); nothing deployed" >&2
    exit 1
  fi
}
# The four frozen timeline files as the tag holds them. refs/tags/ so that a branch of the same name is never read as
# the tag. git diff exits 1 on a difference and 128 when the tag cannot be read: any exit but 0 stops the deploy.
# Checked after the clean-tree check, so the files compared are the commit's, before any AWS call, and again just
# before the commit is read: a commit made while the prompts wait leaves the tree clean.
frozen_as_tagged() {
  if ! git -C "$ROOT" diff --quiet "refs/tags/$TAG" -- \
    src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py; then
    echo "the four frozen timeline files differ from tag $TAG, or the tag cannot be read here; a change to them is a" \
      "new version or housekeeping, the owner's to rule on (docs/flight-lookup.md, \"The record\", condition 2);" \
      "nothing deployed" >&2
    exit 1
  fi
}
clean_tree
frozen_as_tagged
who=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)
if [ "$who" != "$EXPECTED" ]; then
  echo "profile $PROFILE is $who, not $EXPECTED (account 137953273942); nothing deployed" >&2
  exit 1
fi

# The model's bucket, read only from its own stack, as scripts/deploy_publish.sh reads it. The function only reads it:
# a name outside the model stack bucket's prefix, the archive's above all, is refused here, before any prompt, as well
# as by the template's AllowedPattern.
model=$(aws cloudformation describe-stacks --stack-name flights-archive-model --profile "$PROFILE" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='ModelBucketName'].OutputValue" --output text)
case "$model" in
  flights-archive-model-modelbucket-?*) ;;
  *) echo "stack output ModelBucketName is '$model', not a flights-archive-model-modelbucket-* bucket; nothing deployed" >&2; exit 1 ;;
esac

# Enter at a prompt keeps the address the deployed stack has: it is left out of sam deploy's overrides, and sam then has
# CloudFormation use the previous value. Both addresses are secrets, so the stack is asked only whether it has the key,
# never for the value. No stack yet, or a call that fails, is nothing to keep; aws's error is not shown, since a first
# deploy always meets one.
has_parameter() {
  key=$(aws cloudformation describe-stacks --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
    --query "Stacks[0].Parameters[?ParameterKey=='$1'].ParameterKey" --output text 2>/dev/null) && [ "$key" = "$1" ]
}
keep_url=
keep_email=
if has_parameter HealthcheckUrl; then keep_url=' (Enter keeps the current one)'; fi
if has_parameter AlertEmail; then keep_email=' (Enter keeps the current one)'; fi

# The ping address is the stack's secret parameter (NoEcho in record-stack/template.yaml), and it must be the record
# check's own: the collector's, the model's and the site publish's checks have addresses of the same form. At a
# terminal, echo goes off before the prompt and comes back on after the line is read, before the email address is
# typed and sam deploy asks for confirmation, or at any exit before that.
if [ -t 0 ]; then
  trap 'stty echo' EXIT
  trap 'exit 1' HUP INT TERM  # dash skips the EXIT trap when a signal ends it; bash, macOS's sh, runs it
  stty -echo
fi
printf 'healthchecks.io ping address for the record check%s: ' "$keep_url" >&2
read -r url || url=${url:-none}  # input that ends with nothing typed (Ctrl-D) is not Enter: refused below
if [ -t 0 ]; then
  stty echo
  echo >&2
fi
# read drops spaces around the line, not inside it: one inside is refused, as in the email address below.
if [ -n "$keep_url" ] && [ -z "$url" ]; then
  echo "keeping the current ping address" >&2
else
  case "$url" in
    "") echo "no ping address typed, and there is no saved one to keep: this is the first deploy, or AWS could not be asked" \
      "(then run this again); nothing deployed" >&2; exit 1 ;;
    *[[:space:]]*) echo "the ping address has a space in it; nothing deployed" >&2; exit 1 ;;
    https://hc-ping.com/?*) ;;
    *) echo "the address is not an https address on hc-ping.com with a path; nothing deployed" >&2; exit 1 ;;
  esac
fi

# The email topic's one subscriber (NoEcho in the template too, whose AllowedPattern is stricter: a single @). Read
# with echo on, so a slip shows as it is typed; read drops spaces around the line, not inside it.
printf "email address for the record's emails%s: " "$keep_email" >&2
read -r email || email=${email:-none}  # as for the ping address: Ctrl-D is not Enter
if [ -n "$keep_email" ] && [ -z "$email" ]; then
  echo "keeping the current email address" >&2
else
  case "$email" in
    "") echo "no email address typed, and there is no saved one to keep: this is the first deploy, or AWS could not be asked" \
      "(then run this again); nothing deployed" >&2; exit 1 ;;
    *[[:space:]]*) echo "the email address has a space in it; nothing deployed" >&2; exit 1 ;;
    ?*@?*.?*) ;;
    *) echo "the email address is not of the form name@domain.tld; nothing deployed" >&2; exit 1 ;;
  esac
fi

clean_tree  # again: the tree may have changed while the prompts waited
frozen_as_tagged  # again: a commit made meanwhile leaves the tree clean, so only this sees a change to the four
commit=$(git -C "$ROOT" rev-parse HEAD)
cd "$FOLDER"
sam build --template-file template.yaml --build-dir .aws-sam/build
set -- "ModelBucketName=$model"
if [ -n "$url" ]; then set -- "$@" "HealthcheckUrl=$url"; fi  # empty: kept, so left out, never passed empty
if [ -n "$email" ]; then set -- "$@" "AlertEmail=$email"; fi
sam deploy --template-file .aws-sam/build/template.yaml --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
  --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset \
  --parameter-overrides "$@" "Commit=$commit" "ScheduleState=$state"
