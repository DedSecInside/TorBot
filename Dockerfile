FROM python:3.11

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md LICENSE.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir --no-deps .

ENV SOCKS5_PORT=9050
EXPOSE ${SOCKS5_PORT}

ENTRYPOINT ["torbot"]
CMD ["--help"]
