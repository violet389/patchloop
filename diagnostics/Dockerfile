FROM python:3.10-slim
RUN pip install --no-cache-dir asgiref==3.7.2 pytz==2024.1 sqlparse==0.4.4 PyMySQL==1.1.2
COPY django_probes.py /probe.py
USER 65534:65534
ENTRYPOINT ["python","-I","-B","/probe.py"]
