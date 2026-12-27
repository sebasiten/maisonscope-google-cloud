FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py devices.json .
ENV PORT=8080 MAISONSCOPE_DATA_FILE=/tmp/data.json
EXPOSE 8080
CMD ["python", "app.py"]
