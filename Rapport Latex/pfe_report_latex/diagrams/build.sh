#!/usr/bin/env bash
# Builds every UML diagram of the report: diagrams/*.puml -> figures/uml/*.pdf
# Needs Java, Graphviz (dot), rsvg-convert and plantuml.jar.
#   PLANTUML_JAR=/path/to/plantuml.jar ./diagrams/build.sh
set -euo pipefail
cd "$(dirname "$0")"
JAR="${PLANTUML_JAR:-plantuml.jar}"
mkdir -p ../figures/uml
for f in *.puml; do
  java -Djava.awt.headless=true -jar "$JAR" -tsvg -charset UTF-8 "$f"
  rsvg-convert -f pdf -o "../figures/uml/${f%.puml}.pdf" "${f%.puml}.svg"
  rm "${f%.puml}.svg"
done
echo "Diagrams written to figures/uml/"
