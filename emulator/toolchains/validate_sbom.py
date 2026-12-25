"""Validate the build SBOM against locally cached official CycloneDX schemas."""
import argparse
import json
from pathlib import Path

from run import DEFAULT_HOME


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemas", type=Path, default=DEFAULT_HOME / "schemas")
    parser.add_argument("sbom", nargs="?", type=Path, default=Path(__file__).with_name("toolchains.cdx.json"))
    args = parser.parse_args()
    from jsonschema import Draft7Validator
    from referencing import Registry, Resource
    resources = {}
    for path in args.schemas.glob("*.schema.json"):
        document = json.loads(path.read_text())
        resource = Resource.from_contents(document)
        resources["http://cyclonedx.org/schema/" + path.name] = resource
        if "$id" in document:
            resources[document["$id"]] = resource
    schema = json.loads((args.schemas / "bom-1.6.schema.json").read_text())
    document = json.loads(args.sbom.read_text())
    Draft7Validator(schema, registry=Registry().with_resources(resources.items())).validate(document)
    refs = {document["metadata"]["component"]["bom-ref"]}
    for item in document["components"]:
        if item["bom-ref"] in refs:
            raise ValueError("duplicate component reference")
        refs.add(item["bom-ref"])
    for relationship in document["dependencies"]:
        if relationship["ref"] not in refs or not set(relationship["dependsOn"]) <= refs:
            raise ValueError("dangling dependency reference")
    print(f"CycloneDX 1.6 schema and dependency references valid ({len(refs) - 1} components)")


if __name__ == "__main__":
    main()
