# Production image for hosting the API as a server. (The recommended AWS setup is Lambda, see ../template.yaml.)
# Build from the backend folder:  docker build -t gridsentry-api .
# Run:  docker run -p 8000:8000 -e SAMARIUM_CORS_ORIGINS=https://your-site.example -e SAMARIUM_STORAGE=dynamodb ... gridsentry-api
FROM python:3.13-slim
# HOST=0.0.0.0: inside a container the server must listen on every interface so the port mapping can reach it.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SAMARIUM_ENV=production HOST=0.0.0.0
WORKDIR /srv
COPY requirements.txt requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-server.txt
COPY app ./app
RUN useradd --system --uid 10001 --no-create-home gridsentry && mkdir -p /srv/.data && chown gridsentry /srv/.data
USER gridsentry
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'), timeout=3)"
CMD ["python", "-m", "app.serve"]
