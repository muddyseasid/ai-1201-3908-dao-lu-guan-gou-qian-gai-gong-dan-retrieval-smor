FROM python:3.11-slim
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_STATE=/app/state
COPY src ./src
COPY tests ./tests
COPY sample_data ./sample_data
COPY pyproject.toml ./pyproject.toml
EXPOSE 8000
CMD ["python3", "-m", "gridmark", "serve", "--host", "0.0.0.0"]
