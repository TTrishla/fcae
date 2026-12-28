# The hosted Growth Analyst (website/hosted.py). Guide: docs/build/step-06-hosting.md
# No secret is needed to build. GEMINI_API_KEY is given to the running container by the host.

FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Synthetic data (seeded) and public Census files -> the gold tables. Same steps as `make foodhub`.
FROM base AS figures
COPY . .
RUN python -m data.synthetic.generator.run \
 && python -m pipelines.reference.zip_centroids \
 && python -m pipelines.bronze.loader \
 && python -m pipelines.silver.build \
 && python -m pipelines.gold.build

FROM base
COPY . .
COPY --from=figures /app/data/warehouse ./data/warehouse
# The files belong to root, so the app can read them but not change them.
RUN useradd --uid 1000 --no-create-home app
USER 1000
ENV HOST=0.0.0.0 PORT=8080
EXPOSE 8080
CMD ["python", "-m", "website.hosted"]
