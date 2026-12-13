FROM python:3.11-slim

WORKDIR /srv/saarthi/api

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/saarthi

COPY api/requirements.txt /srv/saarthi/api/requirements.txt
RUN pip install --no-cache-dir -r /srv/saarthi/api/requirements.txt

COPY api /srv/saarthi/api
COPY agent /srv/saarthi/agent

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
