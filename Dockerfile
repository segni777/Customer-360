FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY dbt ./dbt
COPY templates ./templates
RUN pip install --no-cache-dir --no-deps -e . && useradd --create-home analyst && mkdir /app/data && chown analyst:analyst /app/data
USER analyst
CMD ["c360", "demo", "--offline"]
