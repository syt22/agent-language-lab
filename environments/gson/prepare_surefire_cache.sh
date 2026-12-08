#!/usr/bin/env bash
set -euo pipefail
root=/root/.m2/repository
find "$root/org/apache/maven/surefire" "$root/junit" "$root/org/hamcrest" "$root/org/easytesting" -name '*.pom' -type f -print0 | while IFS= read -r -d '' pom; do
  dir=${pom%/*}; file=${pom##*/}; artifact=${file%.pom}
  mkdir -p "$dir"
  touch "$dir/_remote.repositories"
  grep -Fq "$artifact.pom>central=" "$dir/_remote.repositories" || printf '%s>central=\n' "$artifact.pom" >> "$dir/_remote.repositories"
done
