FROM ifp/llm-gateway
# The local model's check runner (tests/local-model/llc_check.py) - build context: the
# repository root. It starts from the gateway image, so it holds the gateway's own translation to
# the llama.cpp chat shape (app.llama), the registered instructions and tool lists
# (/app/generated), and adds the Risk test questions and templates.
#
#   docker build -f tests/local-model/Dockerfile --target test \
#     --build-context ifp/llm-gateway=docker-image://<gateway image> .          (L1: the grading rules)
#
# In checks/compose.yaml the name ifp/llm-gateway resolves to the gateway image built in the
# same run (additional_contexts "service:image-llm-gateway").

FROM ifp/llm-gateway AS runner
USER root
COPY generated/questions /opt/test-data/questions
COPY generated/templates /opt/test-data/templates
COPY tests/local-model/llc_check.py /opt/llc/llc_check.py
ENV PYTHONPATH=/app
WORKDIR /app
USER 10001:10001
CMD ["python", "/opt/llc/llc_check.py", "all"]

# ---- test: the grading rules and the request building, without a model.
FROM runner AS test
USER root
RUN pip install --no-deps -r /opt/ifp/requirements-test.txt
COPY tests/local-model/tests /opt/llc/tests
USER 10001:10001
RUN python -m pytest -q -p no:cacheprovider -rxX /opt/llc/tests

FROM runner
