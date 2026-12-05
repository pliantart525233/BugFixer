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
javac -J-Xmx384m -proc:none -encoding UTF-8 -cp /opt/junit/console.jar -d /tmp/classes "${sources[@]}" || { echo 'BUGFIXER: compilation failed'; exit 3; }
args=("$mode" --class-path /tmp/classes --scan-class-path --include-classname '.*' --include-engine junit-jupiter --disable-ansi-colors --details tree --details-theme ascii)
[[ "$mode" != execute ]] || args+=(--fail-if-no-tests)

exec java -Xmx384m -Djava.io.tmpdir=/tmp -jar /opt/junit/console.jar "${args[@]}"
