FROM python:3.12-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev && rm -rf /var/lib/apt/lists/*
COPY requirements-lock.txt requirements-production.txt /build/
RUN pip wheel --wheel-dir=/wheels -r /build/requirements-production.txt

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends libmariadb3 && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home vomantis \
    && install -d -o vomantis -g vomantis /data/media /data/static
COPY --from=build /wheels /wheels
RUN pip install --no-index /wheels/*.whl && rm -rf /wheels
WORKDIR /app
COPY manage.py ./
COPY maintenance/ maintenance/
COPY vomantis/ vomantis/
COPY templates/ templates/
COPY static/ static/
USER vomantis
CMD ["gunicorn", "--bind", "127.0.0.1:8000", "--workers", "2", "--timeout", "120", "vomantis.wsgi:application"]
