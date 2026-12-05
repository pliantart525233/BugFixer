# For controlled Python test cases. Dependencies are installed when the image is built.
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.4.2
WORKDIR /workspace
ENTRYPOINT ["python", "-m", "pytest"]
