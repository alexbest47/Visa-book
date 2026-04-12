FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

RUN pip install --no-cache-dir playwright==1.44.0 python-telegram-bot==21.3 python-dotenv==1.0.1 anthropic==0.49.0

COPY . .

USER pwuser

HEALTHCHECK --interval=60s --timeout=10s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

CMD ["python", "main.py"]
