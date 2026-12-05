#!/bin/bash
# Fixed runner. No repository build scripts, plugin downloads or arbitrary commands.
set -eu
cd /workspace
mode="${1:-execute}"
[[ "$mode" == discover || "$mode" == execute ]] || exit 2
[[ -d src/main/java && -d src/test/java ]] || { echo 'Expected src/main/java and src/test/java'; exit 2; }
mapfile -d '' sources < <(find src/main/java src/test/java -type f -name '*.java' -print0)
[[ ${#sources[@]} -gt 0 ]] || { echo 'No Java source files'; exit 2; }
mkdir -p /tmp/classes
# Disable annotation processing and limit heap. Compile outside the read-only source tree.
javac -J-Xmx384m -proc:none -encoding UTF-8 -cp /opt/junit/console.jar:/opt/derby/derby.jar:/opt/derby/derbyshared.jar -d /tmp/classes "${sources[@]}" || { echo 'BUGFIXER: compilation failed'; exit 3; }
args=("$mode" --class-path /tmp/classes:/opt/derby/derby.jar:/opt/derby/derbyshared.jar --scan-class-path=/tmp/classes --include-classname '.*' --include-engine junit-jupiter --disable-ansi-colors --details tree --details-theme ascii)
[[ "$mode" != execute ]] || args+=(--fail-if-no-tests)

exec java -Xmx384m -Djava.io.tmpdir=/tmp -Dderby.system.home=/tmp -Dderby.stream.error.file=/tmp/derby.log -jar /opt/junit/console.jar "${args[@]}"
