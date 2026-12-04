# GENESIS Behavior Lab

The Behavior Lab provides a reversible place to experiment with model response
style and measure response quality before adopting a configuration.

## First version

- Save named style presets: balanced, concise, detailed, friendly, technical.
- Keep variant metadata separate from model files.
- Activate a preset or return to the untouched default.
- Evaluate labelled prompt/response pairs and report unnecessary refusals on
  prompts explicitly labelled as benign.
- Keep the original model untouched; no destructive conversion is performed.

## Important boundary

This first version is a metadata and evaluation foundation, not a Heretic
weight-transformation implementation. It does not remove refusal training,
disable safety behaviour, rewrite model weights, or override provider refusals.
The false-refusal metric is diagnostic: it helps identify legitimate prompts
that a model handled poorly. It must not be used to turn unsafe requests into
permitted ones.

## Storage

- Variants: `$GENESIS_HOME/behavior_lab/variants.json`
- Active selection: `behavior_lab.enabled` and `behavior_lab.active_variant`
  in the normal GENESIS settings file.

The API is currently Python-only. A terminal settings screen and provider
integration can be added after the core workflow and evaluation tests mature.
