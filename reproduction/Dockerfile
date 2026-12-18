FROM python:3.10-slim
RUN python -m pip install --no-cache-dir asgiref==3.7.2 sqlparse==0.4.4 pytz==2024.1 mpmath==1.3.0 urllib3==1.26.20 idna==3.7 certifi==2024.7.4 charset-normalizer==3.3.2 chardet==5.2.0 PyMySQL==1.1.2
COPY execute.py /execute.py
USER 65534:65534
ENTRYPOINT ["python","-I","-B","/execute.py"]
