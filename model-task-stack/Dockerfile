# The nightly model build as a container (docs/nightly-container.md, section 2), built from the repository's root:
#   docker build -f model-task-stack/Dockerfile -t <name> .
# The base is named by its version and its digest, so that the name can never come to mean other bytes. Dependabot
# proposes a newer one once a month (.github/dependabot.yml).
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
# Before the code, so that a change of the code alone installs nothing again.
COPY model-task-stack/requirements.txt /opt/requirements.txt
RUN pip install --no-cache-dir -r /opt/requirements.txt && useradd --create-home nightly
# The only code the build imports; scripts/image_check.sh compares these files with git's.
COPY src/model /app/model
COPY src/nightly /app/nightly
WORKDIR /app
USER nightly
# In the list form, so that ECS's SIGTERM reaches Python and not a shell in front of it.
ENTRYPOINT ["python", "-m", "nightly.task"]
