# CPython 3.11 runner for student code (#22). The isolation is in docker-compose.yml: run it only
# with those settings.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /srv
COPY sandbox ./sandbox
RUN python -m compileall -q sandbox

CMD ["python", "-m", "sandbox.server"]
