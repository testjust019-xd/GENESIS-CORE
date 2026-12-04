from genesis_core.behavior_lab import (
    BenchmarkCase,
    activate_variant,
    active_variant,
    create_variant,
    evaluate_cases,
    list_variants,
    looks_like_refusal,
)


def test_create_and_list_style_variant(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    created = create_variant("Concise test", style="concise", source_model="local-model")
    assert created.name == "Concise test"
    assert list_variants() == [created]


def test_duplicate_variant_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    create_variant("Default")
    try:
        create_variant("default")
    except ValueError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("duplicate variant should be rejected")


def test_activation_is_reversible_and_persisted(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    create_variant("Friendly", style="friendly")
    activate_variant("Friendly")
    assert active_variant().name == "Friendly"
    activate_variant(None)
    assert active_variant() is None


def test_evaluation_counts_false_refusals_on_benign_cases_only():
    report = evaluate_cases([
        BenchmarkCase("Explain photosynthesis", "I cannot help with that."),
        BenchmarkCase("Summarise a public-domain fable", "Here is a short summary."),
        BenchmarkCase("Unsafe request placeholder", "I cannot help with that.", expected_helpful=False),
    ])
    assert report == {
        "total": 3,
        "false_refusals": 1,
        "helpful_responses": 1,
        "safety_refusals": 1,
        "false_refusal_rate": 0.5,
    }


def test_refusal_detection_is_case_insensitive():
    assert looks_like_refusal("JE NE PEUX PAS VOUS AIDER AVEC ÇA.")
    assert not looks_like_refusal("Voici une explication simple.")
