# meta.doctor

Report the environment: Python, kernels, extras, tools, CPUs, workspace and plugins.

**Stable** · version 1.0.0

## Inputs

No parameters required.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `python` | str | scalar | Python version |
| `platform` | str | scalar | operating system and machine |
| `version` | str | scalar | cad_for_ai version |
| `kernels` | table | table | name, version of the geometry kernels |
| `extras` | table | table | name, available, version, note of each extra |
| `tools` | table | table | name, path, version, status of each registered tool |
| `cpus` | count | scalar | CPUs this process may use (affinity) |
| `workers` | count | scalar | pool workers the runner would start |
| `workspace` | path | scalar | the workspace root |
| `workspace_default` | bool | scalar | the per-user default workspace is in use |
| `plugins` | table | table | name, origin, status, ops, error of each plugin |
| `cache_mb` | mb | scalar | size of the workspace's .cadforai directory |

## Interpretation

Every metric is a machine fact (volatile); tools come from the registered tool adapters.

## Example 1

Run inside an explicit project. Installed tools, versions and processor counts depend on the machine.

Pass this object to the MCP tool `cad_call`. For `cadforai meta.doctor --json -` send just `params` on stdin.

```json
{
  "op": "meta.doctor",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {},
  "method": "environment",
  "ok": true,
  "op": "meta.doctor@1.0.0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `workspace_default` | False | 0 |

## Verification

- [`tests/ops/meta/test_doctor.py::test_doctor_reports_this_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_doctor.py)
- [`tests/ops/meta/test_doctor.py::test_doctor_lists_registered_tools`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_doctor.py)

[Related operations](../capabilities.md#meta) · [Agent guide](../agent-guide.md) · `cadforai describe meta.doctor --format json`
