ARG BASE_IMAGE
FROM ${BASE_IMAGE}
LABEL org.swe-b-m.implementation-pilot.task="google__gson-2024"
COPY toolchains/kotlin-1.6.21/m2/ /root/.m2/repository/
COPY toolchains/kotlin-1.6.21/bin/kotlinc /opt/kotlin-1.6.21/bin/kotlinc
COPY dependency_cache/gson-surefire-3.0.0-M5/ /root/.m2/repository/
COPY environments/gson/prepare_surefire_cache.sh /usr/local/bin/prepare-surefire-cache
RUN chmod +x /opt/kotlin-1.6.21/bin/kotlinc \
 && /usr/local/bin/prepare-surefire-cache \
 && mkdir -p /opt/kotlin-1.6.21/lib \
 && find /root/.m2/repository/org/jetbrains/kotlin /root/.m2/repository/org/jetbrains/intellij/deps /root/.m2/repository/org/jetbrains/annotations /root/.m2/repository/net/java/dev/jna -name '*.jar' -exec cp {} /opt/kotlin-1.6.21/lib/ \; \
 && ln -sf kotlin-stdlib-1.6.21.jar /opt/kotlin-1.6.21/lib/kotlin-stdlib.jar \
 && ln -sf kotlin-script-runtime-1.6.21.jar /opt/kotlin-1.6.21/lib/kotlin-script-runtime.jar \
 && ln -sf kotlin-reflect-1.6.21.jar /opt/kotlin-1.6.21/lib/kotlin-reflect.jar
ENV KOTLIN_HOME=/opt/kotlin-1.6.21
ENV PATH="/opt/kotlin-1.6.21/bin:${PATH}"
