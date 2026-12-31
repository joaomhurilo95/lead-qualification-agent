FROM python:3.12-slim
RUN useradd --no-create-home player && mkdir /database && chown player /database
WORKDIR /project
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=player . .
USER player
CMD ["uvicorn", "app.server:application", "--host", "0.0.0.0", "--port", "8000"]
