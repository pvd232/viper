# W1-PB-06 · Reusing authenticated input facts

This CPU preview implements guarded repeated evaluation within one admitted request. It adds no worker or audit shortcut. The installed baseline matches 353 hashes in admitted.sha256. Both installation routes produced the same 356 hashes in after.sha256. Use bash ~/evidence/viper/checks/W1-PB-06-reuse-01/install.sh --apply on the VM. The installer checks the branch, revision, manifests, source coverage and result. The main patch is pb06-reuse.patch. The combined file includes the preceding direct preview for older checkouts.

## Scope

The private Python context copies the supported request records once and authenticates that captured request with the existing verifier. Each evaluation checks worker lifetime, the original request object, every captured field reference and the checker file observation on entry and delivery. The numerical evaluator runs on each accepted invocation. The scope is supplied by the authorized caller. Frozen records, immutable leaves, the local file observation policy and a trusted Python runtime are assumptions. This does not establish new authorization, resist arbitrary in-process code, inspect a remote producer again, or replace a fresh audit.

The Lean proofs model guards on retained records and verified projected discovery. The final two theorems factor the already verified projection out of discovery for arbitrary field lists, including failures. They apply to the decoded projection model. The identity of an external producer, correct Python decoding, a live permission check and trustworthy transport of evidence across workers remain separate obligations.

## Reproduction

Use disposable checkouts, the existing venv, Lean 4.37 and the built verifyPortableOutput fixture. The commands in preview.json assume the checkout root. Copy the two .py.txt inputs to their .py names there. Set HOST to mac or linux. The reports combine timings from the numerical patch and the final proof extension, which preserves the Python hashes. Run the controller report from this committed directory using agent-github python verify.py.txt. Verify the archive with shasum -a 256 -c SHA256SUMS. Source changes are isolated to the candidate pending guided installation.

## Timing interpretation

bench.py measures the synthetic 19 by 2000 case with 171 requested pairs, plus a separate squared-distance expression. Seven alternating fresh preparations and guarded entries include authentication in an existing Python process. The prepared run and guarded run each have eleven warmups and 151 individual timed calls. The prepared NumPy controls reuse sums. Inputs, independent exact references, process startup, worker publication and final audit are excluded. Hardware occupancy and cache state were uncontrolled. Repeated identical answers measure authentication overhead. A caller that only needs the same answer again could instead load the verified publication.

different.py evaluates eight ordered groups of eighteen dots over the same 19 rows. Each group uses the same role assignments and changes edges. All 144 exact results are checked against explicit arbitrary-precision products, including the 28 repeated edges. The separate arm authenticates eight requests. The grouped arm uses one ordinary predeclared request and one checked projection. Grouping also shares preparation and changes the failure boundary, so it applies only when one joint request is intended.

The receipt arm is an isolated cost experiment. It temporarily substitutes a local projection check inside this synthetic benchmark only. It performs one real verification, then checks the fixture's fixed scope, source identity and ordered bindings while the regular compiler validates each field list and builds each graph. The experiment rejects six changed or invalid inputs, including a malformed formula with a valid projection. It does not provide a general authorization mechanism. Neither this substitution nor cross-request receipt reuse is enabled in the patch or installer.

Each host ran two sessions of three rotating orders. timings.json uses the median of six durations for each arm and records the observed ranges. These are exploratory CPU timings, with substantial VM variability. They do not constitute independent-worker, GPU or production acceptance.
