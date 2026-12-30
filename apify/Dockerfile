# Skeleton image for the Apify / container shelf.
# Builds the package and runs the MCP server over stdio.
# See PUBLISH.md: the shelf's current MCP transport wiring (stdio vs
# streamable HTTP on the actor port) is a publish-time confirmation step.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

# Optional but recommended on agent hosts behind egress proxies; the
# package works without it (urllib fallback) on open networks.
RUN pip install --no-cache-dir requests

CMD ["zambo-trading-certifier"]
