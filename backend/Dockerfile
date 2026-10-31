# Image shared by the API and the daily refresh (docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/models

# Tesseract: OCR fallback for scanned CVs (processing/cv_text.py).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra tesseract-ocr-ara \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

# CPU-only PyTorch first: the default wheel bundles CUDA (several GB) that a
# laptop without an NVIDIA GPU never uses.
COPY requirements.txt constraints.txt ./
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt -c constraints.txt

COPY . .

# Run as an unprivileged user. The data and model folders exist in the image
# with that owner, so the named volumes mounted on them start with it too.
RUN useradd --create-home --uid 1000 app \
 && mkdir -p /app/data /models \
 && chown -R app:app /app/data /models
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
