FROM eclipse-temurin:21-jdk-jammy
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/junit \
    && curl --fail --silent --show-error --location --retry 3 https://repo.maven.apache.org/maven2/org/junit/platform/junit-platform-console-standalone/1.11.4/junit-platform-console-standalone-1.11.4.jar -o /opt/junit/console.jar \
    && chmod 644 /opt/junit/console.jar
COPY docker/run-junit.sh /opt/run-junit.sh
RUN chmod 755 /opt/run-junit.sh
WORKDIR /workspace
ENTRYPOINT ["/bin/bash", "/opt/run-junit.sh"]
