FROM python:3.12-slim
WORKDIR /app
RUN pip install -q --no-cache-dir fastapi uvicorn psycopg2-binary tzdata
COPY app.py index.html ./
RUN chmod 644 app.py index.html
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","3100","--no-access-log"]
