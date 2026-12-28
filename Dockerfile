FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN groupadd --system --gid 10001 ayla && useradd --system --uid 10001 --gid 10001 --no-create-home ayla && mkdir /data && chown 10001:10001 /data
COPY --chown=10001:10001 ayla /app/ayla
COPY --chown=10001:10001 tests /app/tests
USER 10001:10001
CMD ["python","-m","ayla"]
