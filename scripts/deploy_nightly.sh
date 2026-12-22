#!/bin/sh
# Build and deploy the nightly model build's stack, flights-archive-model (docs/nightly-model.md, section 5):
#   sh scripts/deploy_nightly.sh DISABLED   # the schedule switched off
#   sh scripts/deploy_nightly.sh ENABLED    # the schedule switched on
# The state is always given: with a default, a redeploy that left it out would switch a live schedule off unasked.
# This writes to AWS: run it only on the owner's go, in a terminal window of its own, since it needs a real terminal
# to turn echo off and to ask for confirmation. It deploys only from a clean tree: no changed, staged or new file
# (what git ignores does not count). It asks for the healthchecks.io ping address, reads it with echo off and never
# prints it; once the stack has one, Enter keeps it. sam deploy then asks for confirmation before it applies the
# change set. Nothing is deployed unless every check passes.
#
# The collector's stack is two bare commands away: the root samconfig.toml names flights-archive, and the root
# .aws-sam/build is the collector's build folder. So this script works in model-stack/ only, names the template and
# the build folder on its sam build and the stack on its sam deploy, and refuses a model-stack/samconfig.toml that
# does not name the model's stack, since a sam command typed in that folder follows it.
set -eu
PROFILE=flights-sam
REGION=il-central-1
EXPECTED=arn:aws:iam::137953273942:user/doron-admin
STACK=flights-archive-model
ARCHIVE_BUCKET=flights-archive-archivebucket-onpwo5ns74tw

ROOT=$(cd "$(dirname "$0")/.." && pwd)
FOLDER=$ROOT/model-stack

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
# What git ignores does not: sam build's own folder, model-stack/.aws-sam, is ignored, but so would be a file inside
# src/ that a .gitignore pattern matches, which this check does not see. Checked before the identity check, and again
# just before the build, since the prompt below waits on a person and the tree could change meanwhile.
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
clean_tree
who=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)
if [ "$who" != "$EXPECTED" ]; then
  echo "profile $PROFILE is $who, not $EXPECTED (account 137953273942); nothing deployed" >&2
  exit 1
fi

# Enter at the prompt keeps the address the deployed stack has: it is left out of sam deploy's overrides, and sam then
# has CloudFormation use the previous value. It is a secret, so the stack is asked only whether it has the key, never
# for the value. No stack yet, or a call that fails, is nothing to keep; aws's error is not shown, since a first deploy
# always meets one.
has_parameter() {
  key=$(aws cloudformation describe-stacks --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
    --query "Stacks[0].Parameters[?ParameterKey=='$1'].ParameterKey" --output text 2>/dev/null) && [ "$key" = "$1" ]
}
keep_url=
if has_parameter HealthcheckUrl; then keep_url=' (Enter keeps the current one)'; fi

# The address is the stack's secret parameter (NoEcho in model-stack/template.yaml). At a terminal, echo goes off
# before the prompt and comes back on after the line is read, before sam deploy asks for confirmation, or at any exit
# before that.
if [ -t 0 ]; then
  trap 'stty echo' EXIT
  trap 'exit 1' HUP INT TERM  # dash skips the EXIT trap when a signal ends it; bash, macOS's sh, runs it
  stty -echo
fi
printf 'healthchecks.io ping address for the model check%s: ' "$keep_url" >&2
read -r url || url=${url:-none}  # input that ends with nothing typed (Ctrl-D) is not Enter: refused below
if [ -t 0 ]; then
  stty echo
  echo >&2
fi
if [ -n "$keep_url" ] && [ -z "$url" ]; then
  echo "keeping the current ping address" >&2
else
  case "$url" in
    "") echo "no ping address typed, and there is no saved one to keep: this is the first deploy, or AWS could not be asked" \
      "(then run this again); nothing deployed" >&2; exit 1 ;;
    https://hc-ping.com/?*) ;;
    *) echo "the address is not an https address on hc-ping.com with a path; nothing deployed" >&2; exit 1 ;;
  esac
fi

clean_tree  # again: the tree may have changed while the prompt waited
cd "$FOLDER"
sam build --template-file template.yaml --build-dir .aws-sam/build
set -- "ArchiveBucketName=$ARCHIVE_BUCKET"
if [ -n "$url" ]; then set -- "$@" "HealthcheckUrl=$url"; fi  # empty: kept, so left out, never passed empty
sam deploy --template-file .aws-sam/build/template.yaml --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
  --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset \
  --parameter-overrides "$@" "ScheduleState=$state"
