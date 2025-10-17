# -------------------------------
# 🐍 بناء صورة بايثون خفيفة
# -------------------------------
FROM python:3.10-slim

# إعداد المتغيرات العامة
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# تحديد مجلد العمل داخل الحاوية
WORKDIR /app

# نسخ ملفات المشروع إلى داخل الحاوية
COPY . /app

# تثبيت المكتبات المطلوبة
RUN pip install --no-cache-dir -r requirements.txt

# فتح المنفذ الافتراضي (اختياري)
EXPOSE 8080

# أمر التشغيل الافتراضي لتشغيل البوت
CMD ["python", "main.py"]
