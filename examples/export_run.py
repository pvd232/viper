"""Run training once, export its evidence, and verify the bundle."""

from pathlib import Path

from examples.cpu_quickstart import study
from viper import execution
from viper.authoring import plan

if __name__ == "__main__":
    draft = plan(experiment=study)
    result = execution.run(draft)
    exported = execution.export_run(result.path, Path("exports") / draft.run_id)
    checked = execution.verify_run_bundle(
        exported.bundle_path,
        expected_manifest_sha256=exported.manifest_sha256,
    )
    print(f"bundle: {checked.bundle_path}")
    print(f"manifest: {checked.manifest_sha256}")
