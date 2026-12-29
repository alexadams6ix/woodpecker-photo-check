FROM alpine:3.24
RUN apk add --no-cache exiftool python3
COPY photo_check.py /usr/local/bin/photo_check.py
# -I: nothing from the workspace or from PYTHON* variables is loaded.
ENTRYPOINT ["python3", "-I", "/usr/local/bin/photo_check.py"]
