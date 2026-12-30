# Smart Bill: a ready-made Linux program, its page, and Python for the network part.
FROM ubuntu:26.04
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --chown=1000 smart-bill smart-bill.proof.json ./
COPY --chown=1000 web ./web
RUN chmod 755 smart-bill
USER 1000
ENV HOST=0.0.0.0 PORT=7860
EXPOSE 7860
CMD ["./smart-bill"]
