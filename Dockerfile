FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py domain.py integrations.py mailer.py tracking.py profile_catalog.py job_feeds.py portal_search.py model_analysis.py text_content.py ./
COPY static static
COPY templates templates
RUN mkdir -p /app/instance && chown 10001:10001 /app/instance
USER 10001:10001

ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec waitress-serve --threads=3 --listen=0.0.0.0:${PORT} app:app"]

