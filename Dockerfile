# ---- 1. build the React admin ----
FROM node:24-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. Django + workers ----
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir --upgrade pip
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=frontend /fe/dist /app/frontend/dist
RUN useradd --create-home app && mkdir -p /app/var/whatsapp /app/staticfiles && chown -R app:app /app/var /app/staticfiles \
    && chmod 700 /app/var/whatsapp
USER app
EXPOSE 8000
# collectstatic runs at start because settings need the .env secrets
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application -b 0.0.0.0:8000 -w 3"]
