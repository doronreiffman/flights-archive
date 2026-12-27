#!/bin/sh
# Start one run of the nightly model build as a container task, by hand (docs/nightly-container.md, section 6):
#   sh scripts/run_task.sh               # one build, started as the schedule starts it
#   sh scripts/run_task.sh --drill       # fails on purpose before reading anything, to prove the alert
#   sh scripts/run_task.sh --limit 90    # one build that is stopped after this many seconds, for this run only
# This writes to AWS: run it only on the owner's go. It names the bucket the run will write, starts the task, says when
# it is running, waits until it has stopped and prints what AWS says of it, which AWS shows for one hour only. Ctrl-C
# while it waits ends this script, not the task.
#
# Exit 0 once the task's program ran, whatever its own exit code. Exit 1 when no task was started, when one stopped
# before its program ran, or when its end was not seen; the last line then says whether a task was started.
set -eu
PROFILE=flights-sam
REGION=il-central-1
EXPECTED=arn:aws:iam::137953273942:user/doron-admin
STACK=flights-archive-model-task
TAB=$(printf '\t')  # between two values of one line in aws's text output

stop() {
  printf '%s\n' "$1" >&2
  exit 1
}

# What an option changes in this one run becomes the arguments that run-task gets below; a plain run changes nothing.
# "nightly" is the container's name in model-task-stack/template.yaml.
usage="give nothing, --drill, or --limit and a whole number of seconds, 1 or more; no task was started"
case "$#:${1:-}" in
  0:) ;;
  1:--drill) set -- --overrides '{"containerOverrides":[{"name":"nightly","command":["--drill"]}]}' ;;
  2:--limit)
    case "$2" in
      "" | 0* | *[!0123456789]*) stop "$usage" ;;
    esac
    set -- --overrides \
      '{"containerOverrides":[{"name":"nightly","environment":[{"name":"LIMIT_SECONDS","value":"'"$2"'"}]}]}' ;;
  *) stop "$usage" ;;
esac

who=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text) ||
  stop "AWS did not say who profile $PROFILE is; no task was started"
[ "$who" = "$EXPECTED" ] || stop "profile $PROFILE is $who, not $EXPECTED (account 137953273942); no task was started"

# Read once, aws's error with it: only its own words tell a stack that does not exist from a read that failed.
if ! outputs=$(aws cloudformation describe-stacks --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text 2>&1); then
  case "$outputs" in
    *"Stack with id $STACK does not exist"*) stop "there is no stack $STACK yet; no task was started" ;;
  esac
  stop "$outputs
the stack $STACK could not be read; no task was started"
fi
output() {
  while IFS=$TAB read -r key value; do
    if [ "$key" = "$1" ]; then
      printf '%s\n' "$value"
      return
    fi
  done <<EOF
$outputs
EOF
  stop "the stack $STACK has no output $1; no task was started"
}
bucket=$(output ModelBucketName)
cluster=$(output ClusterName)
definition=$(output TaskDefinitionArn)
subnets=$(output SubnetIds)
group=$(output SecurityGroupId)
log=$(output LogGroupName)
echo "the bucket this run writes to: $bucket"

# Ctrl-C can cut off a call that AWS has already taken, and without a trap it would end this script in silence.
trap 'stop "Ctrl-C during the start: a task may have been started; the ECS console shows it"' INT
# AWS can take the call and still start nothing: the reason is then in its answer, not in an error.
answer=$(aws ecs run-task --cluster "$cluster" --task-definition "$definition" --launch-type FARGATE --count 1 \
  --network-configuration "awsvpcConfiguration={subnets=[$subnets],securityGroups=[$group],assignPublicIp=ENABLED}" \
  "$@" --profile "$PROFILE" --region "$REGION" \
  --query '[tasks[0].taskArn,failures[0].reason]' --output text) ||
  stop "the call failed: no task was started, unless the connection broke after AWS took it: the ECS console shows it"
task=${answer%%"$TAB"*}
[ "$task" != None ] || stop "AWS took the call and started nothing: ${answer#*"$TAB"}; no task was started"
trap 'stop "the task was started; Ctrl-C does not stop it"' INT
id=${task##*/}
echo "task $id was started; this shows its log:"
echo "  aws logs tail $log --log-stream-name-prefix task/nightly/$id --since 1d --profile $PROFILE --region $REGION"

wait_until() {  # why it gave up is kept, not shown: only the last wait's matters
  problem=$(aws ecs wait "$1" --cluster "$cluster" --tasks "$task" --profile "$PROFILE" --region "$REGION" 2>&1)
}
# This wait ends at once, with an error, on a task that has stopped, and also on one so new that AWS does not show it
# yet: so it is asked twice. Either way the script goes on to the task's end.
if wait_until tasks-running || wait_until tasks-running; then
  echo "the task is running"
else
  echo "the task was not seen running: it has stopped already, or AWS does not show it yet; the ECS console shows which"
fi
# aws gives up after 10 minutes, and the longest run is 19 (the 18-minute limit and the hard stop): so asked twice too.
wait_until tasks-stopped || wait_until tasks-stopped || stop "$problem
the task was started, but was not seen to stop: its log shows how far it is"

# The container has a reason of its own, which says more of its end than the task's. What AWS does not give is None.
container="containers[?name=='nightly']"
if ! said=$(aws ecs describe-tasks --cluster "$cluster" --tasks "$task" --profile "$PROFILE" --region "$REGION" \
  --query "tasks[0].[['created at',createdAt],['fetch began',pullStartedAt],['fetch ended',pullStoppedAt],\
['started at',startedAt],['stopped at',stoppedAt],['task says',stoppedReason],\
['container',$container.reason|[0]],['exit code',$container.exitCode|[0]]]" --output text) || [ "$said" = None ]; then
  stop "the task was started and has stopped, but AWS did not say more: its log may"
fi
printf '%s\n' "$said"
case "$said" in
  *"started at${TAB}None"*"exit code${TAB}None"*)
    stop "the task was started, but its container never ran: the reason is above" ;;
esac
