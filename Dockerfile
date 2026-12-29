FROM alpine:3.24
ADD --checksum=sha256:271030b6882de268b7a6b45d62289b549b1560bb2803df135c421b78f62856c7 \
    https://github.com/exiftool/exiftool/archive/refs/tags/13.71.tar.gz /tmp/exiftool.tar.gz
RUN apk add --no-cache perl python3 \
    && mkdir /opt/exiftool && tar -xzf /tmp/exiftool.tar.gz -C /opt/exiftool --strip-components=1 && rm /tmp/exiftool.tar.gz \
    && rm -rf /opt/exiftool/t /opt/exiftool/html \
    && ln -s /opt/exiftool/exiftool /usr/local/bin/exiftool && exiftool -ver
COPY photo_check.py /usr/local/bin/photo_check.py
# -I: nothing from the workspace or from PYTHON* variables is loaded.
ENTRYPOINT ["python3", "-I", "/usr/local/bin/photo_check.py"]
