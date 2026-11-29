FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV SERVER_MONITOR_CONFIG=/data/config
ENV SERVER_MONITOR_DATA=/data
VOLUME ["/data"]

EXPOSE 8765
CMD ["python", "-m", "server_monitor", "--web", "--web-host", "0.0.0.0", "--web-port", "8765"]