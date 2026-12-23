FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY grocy_mcp ./grocy_mcp
RUN pip install --no-cache-dir .
ENV GROCY_MCP_TRANSPORT=http GROCY_MCP_HOST=0.0.0.0
USER nobody
EXPOSE 8000
CMD ["grocy-mcp"]
