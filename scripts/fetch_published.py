"""What the last site the nightly job published was built from, fetched into one folder: its data model and the stored
weather, chance and verdict files (docs/forecast-model.md, "Where it runs", "The same input still gives the same
pages"). A site can then be built here, by hand, from what the job had. Run from the repository root:

    PYTHONPATH=src .venv/bin/python scripts/fetch_published.py --state-bucket <StateBucketName> \
        --model-bucket <ModelBucketName> --out DIR

DIR is a new or empty folder, checked before any AWS call. DIR/model gets the three tables the site reads, of the model
build that state/published.json names (not of the newest build, which may not be published yet), each checked against
the build's own manifest. DIR/inputs gets the stored files that a build by this checkout reads, each at the path its key
gives; it is there, empty, when none is stored.

--state-bucket and --model-bucket are the publish stack's StateBucketName and the model stack's ModelBucketName
outputs, both read as profile flights-sam, which must be arn:aws:iam::137953273942:user/doron-admin. Nothing is written
to either bucket. A run that stops on the way removes what it had fetched, so that half of it is never taken for the
whole. Exit 0 when both folders are complete; 2 when it refuses, or an error of this Mac or of AWS stopped it.
"""
from __future__ import annotations

import argparse
import shlex
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError, ParamValidationError

from nightly.bucket import Bucket
from publisher.forecast_files import fetch_inputs
from publisher.notes import STATE_KEY, StateError, read_state
from publisher.source import ModelError
from timeline.chances import InputError
from timeline.recipe import LIVE, Recipe

# scripts/nightly_check.py holds the identity check, and scripts/publish_check.py the folder's check and the fetch of
# one model build. They are imported from there, the script's own folder put on the path, so that each has one rule.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
from nightly_check import Refused, open_bucket  # noqa: E402
from publish_check import check_work, fetch_build  # noqa: E402

GONE = ("the model of the last published site is gone.\n"
        "A model is removed after 30 days: run this again after the next night that publishes.\n"
        "If the site was published in the last 30 days, check the bucket: it is the model stack's ModelBucketName "
        "output.\n"
        "Nothing was kept.")


def fetch(states: Bucket, models: Bucket, out: Path, recipe: Recipe) -> None:
    """The published build's tables in out/model and the stored files a build by `recipe` reads in out/inputs, or
    neither."""
    found = read_state(states)
    if found is None:
        raise Refused(f"{states.name} holds no {STATE_KEY}, so it is not the publisher's private bucket. Nothing was "
                      "fetched. Use the publish stack's StateBucketName output.")
    published, _etag = found
    build_id = published["model_build_id"]
    model, inputs = out / "model", out / "inputs"
    try:
        fetch_build(models, build_id, model, GONE)
        items = fetch_inputs(states, inputs, recipe)
    except BaseException:  # Ctrl-C too
        for folder in (model, inputs):  # `out` was empty, so both are this run's own
            shutil.rmtree(folder, ignore_errors=True)
        raise
    print(f"The last site the nightly job published: model build {build_id}, the airport's list up to "
          f"{published['board_time']}.\n"
          f"Its model is in {model}\n"
          f"The stored weather, chance and verdict files are in {inputs} ({len(items):,})\n"
          "To build a site from them:\n"
          f"    PYTHONPATH=src .venv/bin/python -m timeline.build --model {shlex.quote(str(model))} "
          f"--inputs {shlex.quote(str(inputs))} --out <a new folder>")


def main(argv: list[str], opener: Callable[[str], Bucket] = open_bucket, recipe: Recipe = LIVE) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-bucket", required=True,
                        help="the publisher's private bucket: the publish stack's StateBucketName output")
    parser.add_argument("--model-bucket", required=True,
                        help="the model bucket: the model stack's ModelBucketName output")
    parser.add_argument("--out", type=Path, required=True, help="a new or empty folder, for model/ and inputs/")
    args = parser.parse_args(argv)
    try:
        check_work(args.out)  # a local refusal comes before the identity check
        fetch(opener(args.state_bucket), opener(args.model_bucket), args.out, recipe)
        return 0
    except Refused as refused:
        why = str(refused)
    except (InputError, ModelError, StateError) as err:
        why = f"{err}. Nothing was kept. Tell the session."
    except OSError as err:
        why = f"Stopped by an error on this Mac: {err}. Nothing was kept. Mend it and run the same command again."
    except ParamValidationError:  # boto3's check of a bucket's name, before it sends anything
        why = (f"One of these is not a bucket's name: {args.state_bucket!r}, {args.model_bucket!r}. Nothing was "
               "fetched. Use the publish stack's StateBucketName output and the model stack's ModelBucketName output "
               "as they are, without s3://.")
    except (BotoCoreError, ClientError) as err:
        why = (f"Stopped by an AWS error: {' '.join(str(err).split()).rstrip('.')}. Nothing was kept. Mend it and run "
               "the same command again.")
    print(why, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
