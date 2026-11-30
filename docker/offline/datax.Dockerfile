FROM eclipse-temurin:8-jre-jammy

ENV DEBIAN_FRONTEND=noninteractive \
    DATAX_HOME=/opt/datax \
    TZ=Asia/Shanghai

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 curl ca-certificates tar gzip tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3 /usr/bin/python

# 下载 DataX 官方包并精简插件，仅保留离线同步常用插件以控制镜像体积
RUN mkdir -p /opt /datax/jobs /datax/logs \
    && curl -fsSL --retry 3 --connect-timeout 20 \
       https://datax-opensource.oss-cn-hangzhou.aliyuncs.com/202309/datax.tar.gz \
       -o /tmp/datax.tar.gz \
    && tar -xzf /tmp/datax.tar.gz -C /opt \
    && rm -f /tmp/datax.tar.gz \
    && find /opt/datax/plugin/reader -mindepth 1 -maxdepth 1 -type d \
       ! -name 'mysqlreader' ! -name 'hdfsreader' ! -name 'streamreader' ! -name 'txtfilereader' -exec rm -rf {} + \
    && find /opt/datax/plugin/writer -mindepth 1 -maxdepth 1 -type d \
       ! -name 'hdfswriter' ! -name 'mysqlwriter' ! -name 'streamwriter' ! -name 'txtfilewriter' -exec rm -rf {} + \
    && chmod +x /opt/datax/bin/datax.py

WORKDIR /opt/datax
CMD ["tail", "-f", "/dev/null"]
