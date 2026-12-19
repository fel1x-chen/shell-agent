FROM python:3.13-slim
WORKDIR /app
COPY platform/planner/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY src/shell_agent/__init__.py src/shell_agent/providers.py src/shell_agent/retrieval.py ./shell_agent/
COPY platform/planner/service.py ./
USER 65532:65532
CMD ["python", "-B", "-m", "uvicorn", "service:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
