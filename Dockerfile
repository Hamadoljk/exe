FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python -m compileall -q src dashboard main.py
RUN python -m unittest discover -s tests -q
CMD ["python", "main.py"]
