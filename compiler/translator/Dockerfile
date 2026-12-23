# ifp/compiler-translator - the translator of "python -m compiler build --translate"
# (compiler/compiler/translate.py; api/ontop-supervisor.md, 10.2; decision D14). Build context:
# the repository root. It is ifp/ontop (Ontop 5.5.0, the PostgreSQL driver, the supervisor's
# Python) with one small server, compiler/translator/translator.py, that starts Ontop in
# development mode (--dev, the path /ontop/reformulate) over the mapping it is sent. It is a
# developer tool, run only through tools/compose.tools.yaml (profile translate); never part of the
# platform, where every slot runs Ontop without --dev.
FROM ifp/ontop
COPY compiler/translator/translator.py /opt/translator/translator.py
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["python", "/opt/translator/translator.py"]
CMD []
