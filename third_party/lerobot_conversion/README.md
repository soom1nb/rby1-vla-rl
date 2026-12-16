# RB-Y1 connector demonstrations, LeRobot v3 to v2.1

This project-specific adaptation of the Apache-2.0 converter runs offline from
the **rb repository root**. It reads a local v3.0 dataset and its recording
sidecar. All files are written to a fresh v2.1 directory. Existing outputs and
in-place conversions are rejected. Never use the former Hub, force or backup
rotation commands.

Use Python 3.10+ with NumPy, PyArrow and PyAV including libx264, for example
the recording environment. A standalone conversion environment can install
the dependencies with `python -m pip install ./third_party/lerobot_conversion`.
Run the module from the repository root to find `rby1_resfit`.

```bash
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
python -m rby1_resfit.data.qa_episodes --source "$HOME/rb_data/rby1_connector_pilot"
python -m third_party.lerobot_conversion.convert_v3_to_v2 \
  --source "$HOME/rb_data/rby1_connector_pilot" \
  --destination "$HF_LEROBOT_HOME/local/rby1_connector_pilot_v21"
```

For production replace both instances of `pilot` in paths with `insertion`.
The source folder can be named freely. Sidecars default to
`<source>/resfit_meta/` and fall back to `<source>_resfit_meta/` for earlier recordings. Both commands accept `--meta-dir` for custom locations.
The destination selects the OpenPI split and must end in
`/local/rby1_connector_pilot_v21` or `/local/rby1_connector_insertion_v21`.
Custom recording IDs are allowed. A canonical pilot or production ID cannot switch splits.
For several IDs from the same experimental setup, use `merge_sessions --repo-id` first.
After QA the converter maps approved prompts to task index 0 and retains each original
recording ID, session, episode number and prompt in `resfit_selection.json`.
The manifest's `source_repo_id` denotes the canonical split used by OpenPI.
Retain the original v3 dataset
and sidecars for RL. The v2.1 dataset contains approved, complete demonstrations
with contiguous IDs and recalculated numeric statistics. Camera statistics are
aggregated from the approved recordings' per-episode RGB statistics. Video
cuts use exact frames encoded as H.264 (CRF 0, YUV420P) and can require
additional disk space. `meta/resfit_selection.json` records exclusions, source
IDs, frame counts and the hashes of converted Parquet files. See
[the project workflow](../../docs/05_data_collection.md) for the acceptance
criteria and isolated pilot and production configurations.
