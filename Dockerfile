FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

COPY italy-vms-bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY italy-vms-bot/ .

USER pwuser

HEALTHCHECK --interval=60s --timeout=10s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

CMD ["python", "main.py"]
