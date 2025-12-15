# Використовуємо офіційний легкий образ Python
FROM python:3.10-slim

# Встановлюємо робочу директорію в контейнері
WORKDIR /app

# Встановлюємо системні залежності (потрібні для psycopg2 та інших)
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Копіюємо файл залежностей
COPY requirements.txt .

# Встановлюємо Python-залежності
# --no-cache-dir зменшує розмір образу
RUN pip install --no-cache-dir -r requirements.txt

# Копіюємо весь код проєкту в контейнер
COPY . .

# Вказуємо змінну середовища для Flask (опціонально)
ENV FLASK_APP=app.app

# Відкриваємо порт 5000 (стандартний для Flask)
EXPOSE 5000

# Команда для запуску додатку через Gunicorn (для продакшену)
# Спочатку треба додати gunicorn в requirements.txt: pip install gunicorn
CMD ["gunicorn", "-w", "4", "-b", "0.0.0.0:5000", "app.app:app"]