# Test file for semgrep-rules/pipeline-custom.yml (dockerfile rules)
# ruleid: techmarket-docker-latest-tag
FROM python:latest
# ruleid: techmarket-docker-latest-tag
FROM python:latest AS build
# ok: techmarket-docker-latest-tag
FROM python:3.12-slim
# ruleid: techmarket-docker-user-root
USER root
# ok: techmarket-docker-user-root
USER app
