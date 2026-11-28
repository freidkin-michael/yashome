# The house TTS (docs/voice.md): Silero (ru, en) and Phonikud + Piper (he) on the CPU. The models (non-commercial) are not in the image:
# the service fetches them once into the volume at /models.
FROM python:3.12-slim
RUN pip install --no-cache-dir torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir numpy==2.5.4 scipy
# Hebrew: Phonikud diacritics + Piper on ONNX Runtime (models fetched into /models/he on the first Hebrew phrase)
RUN pip install --no-cache-dir onnxruntime==1.32.0 phonikud==0.4.1 phonikud-onnx==1.0.6 piper-onnx==1.0.6
RUN mkdir -p /models /data && chmod 777 /models /data
WORKDIR /app
COPY service/tts/server.py service/tts/numwords.py ./
CMD ["python", "-u", "server.py"]
