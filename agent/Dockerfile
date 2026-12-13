FROM python:3.11-slim

WORKDIR /srv/saarthi

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/saarthi

COPY agent/requirements.txt /srv/saarthi/agent/requirements.txt
RUN pip install --no-cache-dir -r /srv/saarthi/agent/requirements.txt

COPY agent /srv/saarthi/agent

EXPOSE 8081
CMD ["python", "-m", "agent.voice_agent", "start"]
