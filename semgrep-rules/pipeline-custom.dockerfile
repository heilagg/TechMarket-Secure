# Test file for semgrep-rules/pipeline-custom.yml (dockerfile rules)

FROM python:latest
FROM python:latest AS build
FROM python:3.12-slim
USER root
USER app
