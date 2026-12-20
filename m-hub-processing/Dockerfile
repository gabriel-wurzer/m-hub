# Plausibilitaets-Service (Processing-Core). material_markov laedt Wolfgangs
# Katalog beim Import; plausibility_api beantwortet POST /check fuer node-red.
# Dasselbe Image traegt den Nachtlauf (nightly_retrain.py), der die erfassten
# Bauteile ins Modell nachzieht; compose startet ihn mit eigenem command.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir pandas openpyxl psycopg2-binary

COPY material_markov.py material_alias.py plausibility_api.py nightly_retrain.py ./
COPY data/aufbauten_katalog.xlsx data/bp5_referenz.csv ./data/

# Erzeugtes getrennt vom Mitgelieferten: hierher haengt compose das Volume, in
# dem der Nachtlauf seine Zeilen ablegt. Ein Volume ueber ./data wuerde den
# Katalog aus dem Image einfrieren.
RUN mkdir -p ./data/nutzer

ENV PLAUSIBILITY_HOST=0.0.0.0
EXPOSE 8971
CMD ["python", "plausibility_api.py"]
