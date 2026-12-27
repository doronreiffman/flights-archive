#!/bin/sh
# Build, check, push and deploy the nightly model build's container task (docs/nightly-container.md):
#   sh scripts/deploy_task.sh DISABLED TRIAL   # the schedule off, the model written to the trial bucket
#   sh scripts/deploy_task.sh ENABLED LIVE     # the schedule on, the model written to the bucket the site reads
# Both words are always given: with a default, a deploy that left one out could switch a live schedule off, or send the
# live job back to the trial bucket. The wrong one of two right words is caught too: a deploy that would change the
# bucket, or give a first task the live one, asks for the word again.
# This writes to AWS: run it only on the owner's go, in a terminal window of its own, since it needs a real terminal
# to turn echo off and to ask for confirmation. It deploys only from a clean tree: no changed, staged or new file
# (what git ignores does not count). sam deploy asks for confirmation before it applies each of the two change sets.
#
# In this order: it checks, reads and asks; deploys the image store's stack; builds, checks and pushes the commit's
# image, once a commit; saves the ping address; deploys the task's stack. Before the first deploy a refusal ends
# "nothing deployed"; from there on it says what stands, or what may. So does Ctrl-C, which stops it at any moment.
#
# model-task-stack/samconfig.toml names the task's stack alone, so both sam deploys name theirs: base.yaml under the
# other name would replace the task by the image store.
set -eu
PROFILE=flights-sam
REGION=il-central-1
EXPECTED=arn:aws:iam::137953273942:user/doron-admin
BASE_STACK=flights-archive-model-task-base
STACK=flights-archive-model-task
MODEL_STACK=flights-archive-model
STORE=flights-archive-model-task
REPOSITORY=137953273942.dkr.ecr.il-central-1.amazonaws.com/$STORE
ARCHIVE_BUCKET=flights-archive-archivebucket-onpwo5ns74tw
PARAMETER=/flights-archive-model-task/healthcheck-url

ROOT=$(cd "$(dirname "$0")/.." && pwd)
FOLDER=$ROOT/model-task-stack

stands='nothing deployed'
stop() {
  printf '%s\n' "$*; $stands" >&2
  exit 1
}

# Two words, in this order: none, one, or anything else, a stack name included, is refused.
case "$#:${1:-}:${2:-}" in
  2:DISABLED:TRIAL | 2:DISABLED:LIVE | 2:ENABLED:TRIAL | 2:ENABLED:LIVE) state=$1 word=$2 ;;
  *) stop "give the schedule's state, DISABLED or ENABLED, then the bucket's word, TRIAL or LIVE, and nothing else" ;;
esac
if ! grep -qsxF "stack_name = \"$STACK\"" "$FOLDER/samconfig.toml"; then
  stop "$FOLDER/samconfig.toml has no line stack_name = \"$STACK\""
fi

# The one way out, whatever ends the script: echo back on, and Docker logged out of the image store, since it keeps the
# login, good for 12 hours, in its settings. The terminal may be gone by then, which must not skip the logout, and a
# second Ctrl-C must not break it off.
registry=
leave() {
  trap '' HUP INT QUIT TERM
  if [ -t 0 ]; then stty echo || :; fi
  if [ -n "$registry" ] && ! docker logout "$registry" >&2; then
    echo "Docker may still hold the login to the image store: docker logout $registry ends it" >&2
  fi
}
trap leave EXIT
# A signal without a trap of its own could end the script past the way out: dash at any, bash, macOS's sh, at Ctrl-\.
# `doubt` is set only while sam deploy runs, for an interrupt or a failure there: CloudFormation goes on with a change
# set that got its yes, and a first deploy that rolls back leaves a stack behind. It says no more than is known.
doubt=
trap 'stands=${doubt:-$stands}; stop interrupted' HUP INT QUIT TERM

# A changed, staged or new file in this repository stops the deploy, whatever git's status.showUntrackedFiles says.
# What git ignores does not. Checked before any AWS call, and again after each wait on a person.
clean_tree() {
  if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then
    stop "$ROOT is not a git checkout that git can read"
  fi
  if [ -n "$changes" ]; then
    stop "the tree has changes no commit holds (git status --porcelain --untracked-files=normal lists them)"
  fi
}
clean_tree
commit=$(git -C "$ROOT" rev-parse HEAD) || stop "$ROOT has no commit that git can read"
# Again after a wait on a person: the tree may have changed, or a commit been made, which leaves it clean.
still_the_commit() {
  clean_tree
  if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$commit" ]; then
    stop "the checkout is no longer at commit $commit, where this deploy began"
  fi
}
who=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text) ||
  stop "AWS did not say who profile $PROFILE is"
if [ "$who" != "$EXPECTED" ]; then
  stop "profile $PROFILE is $who, not $EXPECTED (account 137953273942)"
fi

# Stack $1's output $2; nothing when there is no such stack. Two answers count for that. One is AWS's own words, which
# are not shown, since a first deploy always meets them. The other is the status REVIEW_IN_PROGRESS: the stack's first
# change set was answered no, and it holds nothing. Any other failed read ends the script: taken for "no stack", it
# would skip the question that keeps a live task off the trial bucket. So does a stack in any other status without the
# output, as a first deploy that failed leaves it: AWS will only delete that one, not update it.
output_of() {
  if said=$(aws cloudformation describe-stacks --stack-name "$1" --profile "$PROFILE" --region "$REGION" \
    --query "Stacks[0].[StackStatus, Outputs[?OutputKey=='$2'].OutputValue | [0]]" --output text 2>&1); then
    case "$said" in  # the status, a tab, the output or None
      REVIEW_IN_PROGRESS[[:space:]]*) ;;
      *[[:space:]]None | None | "")
        stop "the stack $1 is there (${said%%[[:space:]]*}) but has no output $2," \
          "as after a first deploy that failed" ;;
      *) printf '%s\n' "${said##*[[:space:]]}" ;;
    esac
  else
    case "$said" in
      *"Stack with id $1 does not exist"*) ;;
      *) printf '%s\n' "$said" >&2; stop "the stack $1 could not be read" ;;
    esac
  fi
}
# The digest of the commit's image in the store; nothing when it is not there.
digest_in_store() {
  aws ecr list-images --repository-name "$STORE" --filter tagStatus=TAGGED --profile "$PROFILE" --region "$REGION" \
    --query "imageIds[?imageTag=='$commit'].imageDigest" --output text || stop "the image store could not be read"
}

# A pushed tag keeps its image for good, so a commit's image is built once, and only then is Docker needed. The image
# must be for arm64, and an engine builds for its own processor.
digest=
store=$(output_of "$BASE_STACK" RepositoryUri) || exit 1
if [ -n "$store" ]; then digest=$(digest_in_store) || exit 1; fi
if [ -z "$digest" ]; then
  machine=$(docker version --format '{{.Server.Arch}}') ||
    stop "Docker does not answer: start Colima first (colima start)"
  if [ "$machine" != arm64 ]; then
    stop "Docker's engine is for '$machine', not arm64: start Colima first (colima start)"
  fi
fi

# The live bucket's name, read only from its own stack. A name outside its prefix, the archive's above all, is refused
# here as well as by the template's AllowedPattern.
bucket=
if [ "$word" = LIVE ]; then
  bucket=$(output_of "$MODEL_STACK" ModelBucketName) || exit 1
  case "$bucket" in
    flights-archive-model-modelbucket-?*) ;;
    *) stop "stack output ModelBucketName is '$bucket', not a flights-archive-model-modelbucket-* bucket" ;;
  esac
fi

# Where the deployed task writes now, if there is one. A change of bucket is what the site notices, and a task never
# deployed is not proven for the live one, so the word is asked for again. Input that ends without it is a no. A first
# TRIAL leaves both names empty here, and asks nothing.
now=$(output_of "$STACK" ModelBucketName) || exit 1
if [ -n "$now" ] && [ "$word" = TRIAL ]; then bucket=$(output_of "$BASE_STACK" TrialBucketName) || exit 1; fi
if [ "$now" != "$bucket" ]; then
  case "$word" in
    LIVE) meaning="the site will read this task's model" ;;
    *) meaning="the site will no longer read this task's model" ;;
  esac
  if [ -n "$now" ]; then
    printf 'this deploy moves the task from %s to %s: %s\n' "$now" "$bucket" "$meaning" >&2
  else
    printf 'this first deploy gives the task the live bucket, %s, and %s\n' "$bucket" "$meaning" >&2
  fi
  printf 'type %s again to go on: ' "$word" >&2
  read -r again || :
  if [ "$again" != "$word" ]; then stop "$word was not typed again"; fi
fi

# Enter at the prompt keeps the saved address. It is a secret, so AWS is asked only whether there is one, in a call that
# never returns a value. A call that fails, its error shown, is nothing to keep.
keep_url=
if saved=$(aws ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=$PARAMETER" \
  --profile "$PROFILE" --region "$REGION" --query 'Parameters[].Name' --output text) &&
  [ "$saved" = "$PARAMETER" ]; then
  keep_url=' (Enter keeps the current one)'
fi

# At a terminal, echo goes off before the prompt and comes back on after the line is read, before sam deploy asks for
# confirmation, or at any exit before that.
if [ -t 0 ]; then
  stty -echo
fi
printf 'healthchecks.io ping address for the model task check%s: ' "$keep_url" >&2
read -r url || url=${url:-none}  # input that ends with nothing typed (Ctrl-D) is not Enter: refused below
if [ -t 0 ]; then
  stty echo
  echo >&2
fi
if [ -n "$keep_url" ] && [ -z "$url" ]; then
  echo "keeping the current ping address" >&2
else
  case "$url" in
    "") stop "no ping address typed, and there is no saved one to keep: this is the first deploy, or AWS could not" \
      "be asked (then run this again)" ;;
    https://hc-ping.com/?*) ;;
    *) stop "the address is not an https address on hc-ping.com with a path" ;;
  esac
fi

still_the_commit  # the prompts waited

# The image store and the trial bucket. With nothing to change it asks nothing. An answer of no ends sam with exit 0,
# so only the stack itself tells a first deploy that was declined, and nothing tells a later one: the owner is told
# before the question.
cd "$FOLDER"
if [ -n "$store" ]; then
  echo "if sam asks about the image store: a no leaves it as it is and this deploy goes on; Ctrl-C stops it" >&2
fi
doubt="the task's stack was not deployed; the image store's stack may have changed: see the CloudFormation console"
sam deploy --template-file base.yaml --stack-name "$BASE_STACK" --profile "$PROFILE" --region "$REGION" \
  --confirm-changeset --no-fail-on-empty-changeset ||
  { stands=$doubt; stop "sam deploy of $BASE_STACK failed, and its lines above say why"; }
stands="the task's stack was not deployed; the image store's stack stands"
doubt=
store=$(output_of "$BASE_STACK" RepositoryUri) || exit 1
if [ -z "$store" ]; then
  stands='nothing deployed'
  stop "the image store's stack was declined; run this again to start over"
fi
if [ "$store" != "$REPOSITORY" ]; then stop "stack output RepositoryUri is '$store', not $REPOSITORY"; fi
if [ "$word" = TRIAL ]; then
  bucket=$(output_of "$BASE_STACK" TrialBucketName) || exit 1
  case "$bucket" in
    flights-archive-model-task-base-trialbucket-?*) ;;
    *) stop "stack output TrialBucketName is '$bucket', not a flights-archive-model-task-base-trialbucket-* bucket" ;;
  esac
fi

# The image is checked before the push, since a pushed tag cannot be replaced. The login's token goes from AWS to Docker
# through a pipe: never an argument, never printed. The digest is the store's own answer, not Docker's.
still_the_commit  # sam deploy may have waited; what is pushed keeps the commit's name for good
if [ -z "$digest" ]; then
  image=$REPOSITORY:$commit
  (cd "$ROOT" && docker build -f model-task-stack/Dockerfile -t "$image" .) || stop "docker build failed"
  sh "$ROOT/scripts/image_check.sh" "$image" || stop "the image failed its check and was not pushed"
  token=$(aws ecr get-login-password --profile "$PROFILE" --region "$REGION") ||
    stop "AWS gave no login to the image store"
  registry=${REPOSITORY%%/*}  # from here on, every way out logs out
  printf '%s' "$token" | docker login --username AWS --password-stdin "$registry" || stop "docker login failed"
  docker push "$image" || stop "docker push failed"
  digest=$(digest_in_store) || exit 1
fi
if ! expr "$digest" : 'sha256:[0-9a-f]\{64\}$' >/dev/null; then
  stop "the image store gives '$digest' as the digest of commit $commit, not sha256: and 64 hexadecimal characters"
fi

# The address goes to aws on its standard input: an argument would show in the list of running programs.
if [ -n "$url" ]; then
  printf '%s' "$url" | aws ssm put-parameter --name "$PARAMETER" --type SecureString --overwrite \
    --value file:///dev/stdin --profile "$PROFILE" --region "$REGION" >/dev/null ||
    stop "the ping address was not saved"
  echo "the ping address is saved" >&2
fi

still_the_commit  # the build and the push took their time, and template.yaml is read only now
echo "commit $commit, image $digest, bucket $bucket"  # for the record
doubt="the image store's stack stands; the task's stack may have changed: see the CloudFormation console"
sam deploy --template-file template.yaml --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
  --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset --no-fail-on-empty-changeset --parameter-overrides \
  "ArchiveBucketName=$ARCHIVE_BUCKET" "ModelBucketName=$bucket" "ImageUri=$REPOSITORY@$digest" "ScheduleState=$state" ||
  { stands=$doubt; stop "sam deploy of $STACK failed, and its lines above say why"; }
