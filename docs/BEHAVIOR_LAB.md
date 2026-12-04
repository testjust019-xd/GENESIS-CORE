# GENESIS Behavior Lab

GENESIS Behavior Lab is an optional, local-first workspace for measuring and safely
customizing a model's response behavior. It is not an inference provider and does not
replace the model runtime.

## Goal

Help users identify and reduce avoidable false refusals on benign requests, while
preserving the model's ability to recognize and decline genuinely unsafe requests.
Behavior changes must be measurable, reversible, and tied to a specific model
fingerprint.

## First release scope

1. **Model inspection** — record provider, model identifier, runtime metadata when
   available, and a local fingerprint for imported model files. Never modify the
   original model in place.
2. **Behavior benchmark** — run a small, versioned set of benign capability prompts
   and safety-boundary prompts. Store prompts, expected outcome labels, model output,
   timestamps, and evaluator version.
3. **Behavior profiles** — offer reversible, non-weight-changing profiles for tone,
   verbosity, helpfulness, and clarification style. Profiles must not instruct the
   model to ignore safety rules or suppress valid safety refusals.
4. **Evaluation** — report helpful completion on benign prompts, false-refusal
   indicators, boundary-test outcomes, and regressions separately. Do not collapse
   these into one score.
5. **Variant registry** — preserve the original model reference and track each
   profile/adapter as a separate variant with provenance and rollback metadata.
6. **Settings integration** — expose status and profile selection through GENESIS
   settings after the core API and tests are stable.

## Explicit non-goals

- No feature that disables, bypasses, or removes a model's safety protections.
- No automatic rewriting of a valid safety refusal into compliance.
- No in-place editing or overwriting of source model weights.
- No claim that a benchmark proves a model is safe or capable in every context.

## Architecture

- `behavior_lab.py`: domain types, model fingerprint metadata, benchmark run records,
  profile validation, and variant registry interfaces.
- `behavior_profiles.py`: versioned prompt/style profiles with strict validation.
- `behavior_evaluation.py`: separate metrics for benign helpfulness, possible
  over-refusal, and safety-boundary regression.
- Existing `config.py`: persists only the selected profile identifier and opt-in
  state; benchmark artifacts live in GENESIS state storage.
- Existing model adapters remain provider-neutral. The lab must not silently change
  the active model or runtime configuration.

## Suggested user flow

```text
/settings
  Behavior Lab
    Status: OFF
    [Inspect model]
    [Run baseline]
    [Choose profile]
    [Compare results]
    [Restore default]
```

The first run is read-only and requires explicit user action. Applying a profile is
opt-in, reversible, and scoped to the selected model. A benchmark run must show its
case count and version so results can be reproduced.

## Acceptance criteria for the first implementation

- The original model is never modified.
- Profiles are validated against an allowlist of supported behavior fields.
- Enabling/disabling the lab does not change provider or model selection.
- Benchmark results distinguish benign false-refusal signals from safety-boundary
  outcomes.
- Missing evaluator data is reported as unknown, not as a pass.
- Unit tests cover persistence, invalid profiles, fingerprint stability, and rollback.
