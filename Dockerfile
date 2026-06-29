FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Весь сервис самодостаточен: common вендорится в bot/common, лежит рядом — поэтому
# работают оба вида импортов:  from common.db import ...  и  from ai import ...
COPY . .

EXPOSE 8080

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
