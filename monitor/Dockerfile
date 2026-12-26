FROM python:3.12-slim
WORKDIR /app
RUN pip install -q --no-cache-dir fastapi uvicorn psycopg2-binary tzdata 'PyJWT[crypto]>=2.10.1,<3'
COPY app.py analytics.py index.html login.html ./
RUN chmod 644 app.py analytics.py index.html login.html
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","3100","--no-access-log"]
