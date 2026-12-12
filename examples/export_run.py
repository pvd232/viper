"""Run training once, export its evidence, and verify the portable bundle."""

from examples.cpu_quickstart import study
from viper import execution
from viper.authoring import plan
from viper.repository import resolve_root

if __name__ == "__main__":
    root = resolve_root()
    draft = plan(experiment=study)
    result = execution.run(draft)
    trusted = frozenset({str(draft.source.repository)})
    exported = execution.export_run(
        result.path,
        root / "exports" / draft.run_id,
        root=root,
        trusted_source_repositories=trusted,
    )
    checked = execution.verify_run_bundle(
        exported.bundle_path,
        trusted_source_repositories=trusted,
        expected_manifest_sha256=exported.manifest_sha256,
        root=root,
    )
    print(f"bundle: {checked.bundle_path}")
    print(f"manifest: {checked.manifest_sha256}")
