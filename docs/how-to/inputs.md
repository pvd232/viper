# Load local and HTTP inputs

Use a local input when the bytes already live in the workspace. Use a download stage
when execution must retrieve bytes over HTTP and record the response.

Run the complete [download-and-training program](../../examples/download_training.py)
from the repository root with `python -m examples.download_training`. It retrieves
the pinned CSV over HTTPS, checks its bytes, and passes the downloaded artifact
to the training stage. The sections below explain each declaration.

## Select a local file

Give `input()` a name, repository-relative path, and a member of
`viper.roles.DataRole`. The enum is closed:

| Python value | Serialized value | Scientific use |
| --- | --- | --- |
| `DataRole.TRAIN` | `train` | Model fitting. |
| `DataRole.TUNE` | `tune` | Hyperparameter tuning or model selection during training. |
| `DataRole.TEST` | `test` | Held-out evaluation. |
| `DataRole.BENCHMARK` | `benchmark` | Independent benchmark evidence. |

The order expresses increasing restrictions on downstream use. Stage kinds
are separate: an evaluation stage has kind `eval`, while held-out data uses
role `test`.

```python
from viper.roles import DataRole

from viper.authoring import input

dataset = input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN)
```

In the [CPU tutorial](../tutorials/getting-started.md#3-declare-the-experiment),
use `dataset` in the training declaration before constructing `study`.
The tutorial defines `fit`, `mse`, `load_json`, and `load_state`:

```python
from viper.roles import DataRole

from viper.authoring import stage
from viper.metrics import min
from viper.outputs import output

training_outputs = {
    'model': output(relative_path="model.json", loader=load_json, data_role=DataRole.TRAIN),
    'resume_state': output(
        relative_path="resume_state.pt", loader=load_state, data_role=DataRole.TRAIN
    ),
}

training = stage(
    fit,
    stage_id="train",
    inputs=(dataset,),
    outputs=training_outputs,
    computations=(mse,),
    objective=min(mse),
)
```

Inside `fit()`, `context.inputs["dataset"]` is a read-only `Readable` for the
captured CSV. Read the bytes with `read_bytes()`, decode text with `read_text()`,
or use `open()` for a scoped binary stream. The authoring name and context
lookup must match.

Pass an upstream output directly: `inputs=(prepared.outputs["dataset"],)`.
It keeps the name `dataset`. To rename it for the receiving function, use
`input("features", source=prepared.outputs["dataset"])`. Both forms retain the
producer and its data role. Duplicate input names are rejected.

## Declare an HTTP download

HTTP retrieval is a stage because the response is observed during execution. The request
records the expected body identity; the policy limits where the runner may connect and
how much it may accept.

This declaration retrieves the quickstart CSV from a fixed VIPER source commit.
The expected digest and size identify that committed file.
`load_text` comes from [workflow_functions.py](../../examples/workflow_functions.py)
and reads the retrieved CSV as UTF-8 text.

```python
from viper.roles import DataRole

from examples.workflow_functions import load_text
from pydantic import HttpUrl
from viper.outputs import output
from viper.authoring import download
from viper.http import HttpRequestSpec


fetch_data = download(
    stage_id="download",
    inputs={
        "dataset": HttpRequestSpec(
            url=(
                HttpUrl(
                    "https://raw.githubusercontent.com/pvd232/viper/"
                    "327d1f89ad38d855e500f5386bdd2894d049a899/examples/data/tiny.csv"
                )
            ),
            version="327d1f89ad38d855e500f5386bdd2894d049a899",
            expected_body_sha256="5962ba6c35b56dabeb8121dd6656aba7b1e60afe0d2ddec498feb191057d15fe",
            expected_body_bytes=16,
        )
    },
    outputs={
        'dataset': output(
            relative_path="train.csv",
            loader=load_text,
            data_role=DataRole.TRAIN,
        )
    },
)
```

When omitted, the retrieval policy binds the initial request's origin and
accepts HTTP 200 with at most five redirects. Credential-free HTTPS requests
may redirect to other HTTPS hosts on the declared port or port 443. Public
downloads have a six-hour overall transfer deadline and a 60-second
inactivity timeout. Credentialed requests retain the single-origin, 300-second
default; explicit policies retain their specified limits and origin-scoped
credential delivery. Each body is capped at the stage's largest expected response size, or at a
16 GiB default when any size is unknown (unless a larger expected size is specified).
Every supplied size or SHA-256 expectation is enforced.
The frozen stage records the selected policy. Supply an explicit
`HttpRetrievalPolicy` for multiple initial origins or different limits.
HTTPX checks the overall deadline at request and streaming boundaries; an
in-progress blocking read is bounded by the inactivity timeout. aria2 also
has a subprocess wall-clock timeout.

Either expectation can be omitted. VIPER seals the observed digest and byte count
without changing the frozen request. An unpinned acquisition establishes content
identity, not independently verified source authenticity. For subsequent experiments,
select the sealed artifact with `artifact(run_id)`. Retrying the same plan rejects
a changed response after a prior acquisition was sealed. To independently verify
source authenticity, obtain the expected digest from a trusted release or manifest.

## Feed downloaded bytes to another stage

Continue with the training function, metric, and `training_outputs` defined
above. Select the download stage's output in the downstream stage:

```python
training = stage(
    fit,
    stage_id="train",
    inputs=(fetch_data.outputs["dataset"],),
    outputs=training_outputs,
    computations=(mse,),
    objective=min(mse),
    input_roots="download",
)
```

Include both stages in the variant, with the download before training. Freezing turns
the output reference into a same-run dependency. The download input and output names
must match: `"dataset"` selects the retrieved body in this example.

`input_roots="download"` requires every transitive input to end at a verified
Download receipt. VIPER checks this before reuse or worker startup and saves the
closure in the resolved stage. Passing a local `input(..., path=...)` to this
stage fails the check, even if its file happens to contain the same bytes.
Omit this setting, or use `input_roots="any"`, when local files are intentional.

For the complete HTTP protocol and credential model, use the [Python API
reference](../reference/api.md) and [`viper.http`](../../src/viper/http.py).

## Output names and paths

`output(relative_path="model.json", ...)` selects a path beneath that output's directory. For a
stage named `train` and an output named `model`, the working file is
`artifacts/train/model/model.json` beneath the run directory. Use `kind="bundle"` for a
directory whose member files are recorded together.

Training requires `model` and `resume_state`; evaluation requires
`predictions`. All stages declare outputs with typed dictionaries. An output declaration reserves
the path and loader; your function writes the file. The recorded file then becomes an
artifact.

Define loaders as top-level functions in a module whose imports are available
in the verification environment. Verification retrieves that module from the
recorded commit; sibling workspace modules require separate installation in
the environment. The examples keep shared loaders in
[workflow_functions.py](../../examples/workflow_functions.py), whose imports
are satisfied by the installed VIPER environment.

Set each output’s `data_role`
explicitly to preserve the restrictions inherited from input data. If a
training stage consumes tuning data, its outputs must retain at least the
`tune` role. Declaring them as `train` would discard that restriction
and is rejected. Training stages accept only `train` and `tune` inputs.

## Use an artifact from a completed run

The [evaluation example](../../examples/evaluation.py) first runs
`prepare_test_data`, which copies the held-out CSV and writes its split indices.
It stores the completed result in `data_run`. After that preparation run,
the following calls select those outputs for the evaluation run:

```python
test_data = data_run.outputs["test_data"]
test_split = data_run.outputs["test_split"]
```

Each selection returns an `Artifact`. Pass it to the next stage with
`inputs={"test": test_data}` or open the file with `test_data.open()`. The
declared estimator is also available as `data_run.output`.

From another process, use `from viper import artifact` and select
`artifact(run_id, "test_data")`. If several stages wrote that name, specify
`artifact(run_id, "test_data", stage="build")`. VIPER preserves the producer's
role and derives a default input path. To choose a logical location under
`inputs/`, use `input("test", source=test_data, path="inputs/test.csv")`.
Freezing saves the immutable pointer internally. Publication includes any
required benchmark confirmation and its evidence. The consumer receives a file
value or an exact-member bundle mapping through `context.inputs`.

The resolver reuses verified resident bytes or retrieves the required payload.
Declared-file observation may create an attempt-owned input path under
`.viper/workspaces/<run-id>/attempt-<number>/inputs/<stage>/<input>/`. These paths
keep attempts isolated. Ordinary scientific access uses the file value's stream.
Current stored-input declarations use the attempt-workspace materialization mode.

A local file reference records the producer's workspace path and store directory.
VIPER first checks whether the current workspace's registry knows that snapshot.
Otherwise, it opens the producer's store at the recorded path. For another
machine, use verified cloud publication and import verified snapshot copies to
register the original inventory and its backing copies.

The selected data role must agree with the stored artifact. Training accepts
`train` and `tune` inputs. Evaluation test data uses `test` or
`benchmark`. Output roles retain the restrictions imposed by their inputs;
VIPER rejects relabeling benchmark data as training data.

## Customize HTTP retrieval

The default HTTPX transport streams individual files and pools connections for
stages with multiple requests (up to 12 in flight). Each request retains its
own credentials, cookies, timeout, and verification.

For large, trusted, credential-free files, select `download(http="aria2", ...)`.
Install `aria2c` separately; authoring pins the executable bytes and execution
checks that pin. This transport uses up to eight connections for large files,
bounded retries and partial files within the retrieval workspace. If an HTTP
response error (aria2 exit 22) follows a redirect, VIPER probes the original URL
once more within the same deadline. A new link can resume partial bytes only
with a pinned SHA-256 or a matching strong ETag, origin, path and reported length.
VIPER checks the final size against the probe when available. The receipt
records the successful probe. Its inferred policy
has `request_scope="probe"`: an HTTPX GET checks the declared origin, redirect
and status rules before delegating the transfer to aria2. The receipt's URL,
status and headers describe that probe, not every subsequent request. aria2
controls later redirects and may follow origins or statuses outside the probe
policy. Explicit policies must select `request_scope="probe"` to acknowledge
this scope; VIPER rejects transfer-wide policies for aria2 rather than silently
weakening them. Use HTTPX for transfer-wide HTTP rules, credentials or encoded
responses. These are HTTP-level checks, not operating-system network isolation.

The child has a hard output-file size limit and a timeout, rather than a limit
on cumulative network traffic including retries. Both transports always verify
the observed byte count and SHA-256 against every supplied expectation and
record both observed identities. Override the transfer timeout or file-size
limit with an explicit compatible policy when needed. An interrupted transfer
can retain partial files in its attempt workspace; new attempts have separate
workspaces.

To integrate a workspace-specific client, decorate a function with
`viper.http.http`, then
pass a `CustomHttpDraft` through `download(http=...)`. The function receives an
`HttpContext` containing the request, policy, config, and destination, and
returns an `HttpResult` describing the observed response.

Custom implementations own their in-transfer network policy enforcement; VIPER
checks the declared initial and reported terminal origins, status, final size,
and digest. The custom implementation is trusted to enforce in-transfer HTTP
rules; VIPER does not independently observe every connection. See the exact callable and draft signatures in
[`viper.http`](../../src/viper/http.py), and the custom-client cases in
[HTTP retrieval tests](../../tests/test_http_retrieval.py). Credentials are supplied
through the execution environment. Keep versioned URLs free of credentials.

The `HttpContext` fields provide the values needed by the client:

| Field | Use |
| --- | --- |
| `request` | Read the URL and expected response identity. |
| `policy` | Enforce the allowed hosts, redirects, body size, and timeout. |
| `credential` | Use the resolved header, prefix, and secret value when credentials were requested. |
| `destination` | Write the response body to this path. |
| `workspace` | Use this directory for temporary request files. |
| `config` | Read your validated `HttpConfig` settings. |
| `executables` | Look up declared external commands by their assigned names. |

Return `HttpResult(body=context.destination, response=observed_response)` after
writing the body. `observed_response` must be an `ObservedHttpResponse` populated
from the actual HTTP response. Its schema in [viper.http](../../src/viper/http.py)
records the observed URL, status and selected headers. VIPER computes the body
identity and records it in the retrieval receipt.
