"""Provenance manifest gate. An incomplete manifest stops the pipeline."""

from eestifloodrisk.errors import InputError

REQUIRED = (
    "provider",
    "title",
    "edition",
    "identifiers",
    "source_url",
    "retrieved_at",
    "observed_at",
    "valid_range",
    "bounds",
    "native_resolution",
    "crs",
    "vertical_reference",
    "transformation",
    "units",
    "quality_flags",
    "missing_value",
    "licence_url",
    "attribution",
    "retrieval_method",
    "processing_steps",
    "software_versions",
    "limitations",
    "verification_status",
)
MAY_NOT_APPLY = (
    "source_url",
    "retrieved_at",
    "vertical_reference",
    "transformation",
    "licence_url",
    "retrieval_method",
    "software_versions",
)
PERMISSIONS = ("use_locally", "redistribute_source", "publish_derived")


def _filled(field: str, value) -> bool:
    if isinstance(value, dict) and field in MAY_NOT_APPLY:
        reason = value.get("not_applicable")
        return set(value) == {"not_applicable"} and isinstance(reason, str) and bool(reason.strip())
    return isinstance(value, str) and bool(value.strip())


def check_manifest(name: str, manifest, crs: str, units: str, data_kind: str = "synthetic") -> None:
    if not isinstance(manifest, dict):
        raise InputError(f"Dataset '{name}' has no manifest.")
    if manifest.get("data_kind") != data_kind:
        if data_kind == "synthetic":
            raise InputError(
                f"Dataset '{name}' is not marked synthetic. This version cannot process real data."
            )
        raise InputError(f"Dataset '{name}' is not marked {data_kind}.")
    unknown = sorted(set(manifest) - {*REQUIRED, "data_kind", "permissions"})
    if unknown:
        raise InputError(f"Manifest of '{name}' has unknown fields: {', '.join(unknown)}.")
    missing = [field for field in REQUIRED if not _filled(field, manifest.get(field))]
    permissions = manifest.get("permissions")
    if not isinstance(permissions, dict) or set(permissions) - set(PERMISSIONS):
        permissions = {}
    missing += [f"permissions.{p}" for p in PERMISSIONS if type(permissions.get(p)) is not bool]
    if missing:
        raise InputError(f"Manifest of '{name}' is missing or invalid: {', '.join(missing)}.")
    if not permissions["use_locally"]:
        raise InputError(f"Manifest of '{name}' does not permit local use.")
    if manifest["crs"] != crs:
        raise InputError(
            f"Dataset '{name}' uses CRS {manifest['crs']}, but the analysis grid uses {crs}."
        )
    if manifest["units"] != units:
        raise InputError(f"Dataset '{name}' has units '{manifest['units']}'; expected '{units}'.")
