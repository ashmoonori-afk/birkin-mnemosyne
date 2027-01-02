"""Mnemosyne — a zero-dependency memory palace + safe curation for LLM agents.

Two things, both built from the Python standard library alone:

- **Retrieval** (:class:`Mnemosyne`): Markdown notes in zone directories, an
  Okapi-BM25 inverted index with a Unicode-aware tokenizer (CJK and Hangul
  bigrams, accent folding), and a usage-driven
  Ebbinghaus decay wired into the ranking.
- **Curation** (:func:`run_curation_pass`): the *CurationPlan/1* interface —
  the model emits a typed JSON plan, a deterministic executor validates,
  clamps, and applies it under file-safety invariants enforced in code, so a
  weak or adversarial model cannot delete, mass-archive, escape, or archive a
  protected note.
- **Evidence-grounded observations** (:mod:`birkin_mnemosyne.observations`):
  an optional, opt-in phase 2 that deterministically gates and journals new
  derived notes in the reserved ``observations/`` zone from exact quotes in
  active raw stated notes. The core makes no model or network call; an
  external ``complete(prompt: str) -> str`` callable is the only model seam.

Quick start::

    from birkin_mnemosyne import Mnemosyne, run_curation_pass, get_completer

    mem = Mnemosyne("my_vault")
    mem.refresh()
    hits = mem.search("kubernetes ingress dns")

    # nightly reorganization, safe on any model:
    complete = get_completer("codex")            # or "claude" / "api" / ...
    run_curation_pass("my_vault", complete, provider="codex")

Any ``complete(prompt: str) -> str`` works as the model surface — including
your own client from openclaw, hermes, or a raw HTTP call.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__version__ = "0.9.1"

_EXPORTS = {
    "MemoryIndex": "birkin_mnemosyne.memory_index",
    "MemoryIndexError": "birkin_mnemosyne.memory_index",
    "IndexEntry": "birkin_mnemosyne.memory_index",
    "IndexView": "birkin_mnemosyne.memory_index",
    "TopicSummary": "birkin_mnemosyne.memory_index",
    "OpenResult": "birkin_mnemosyne.memory_index",
    "HandoffStore": "birkin_mnemosyne.handoffs",
    "HandoffConfig": "birkin_mnemosyne.handoffs",
    "HANDOFFS_DIRECTORY": "birkin_mnemosyne.handoffs",
    "DEFAULT_MAX_TOKENS": "birkin_mnemosyne.handoffs",
    "SOFT_BUDGET_WARNING": "birkin_mnemosyne.handoffs",
    "LARGE_HISTORY_WARNING": "birkin_mnemosyne.handoffs",
    "MAX_RECORD_BYTES": "birkin_mnemosyne.handoffs",
    "HandoffError": "birkin_mnemosyne.handoff_records",
    "HandoffFields": "birkin_mnemosyne.handoff_records",
    "HandoffNote": "birkin_mnemosyne.handoff_records",
    "HandoffReceipt": "birkin_mnemosyne.handoff_records",
    "HandoffRecord": "birkin_mnemosyne.handoff_records",
    "HandoffScope": "birkin_mnemosyne.handoff_records",
    "IndexCheck": "birkin_mnemosyne.memory_index_integrity",
    "check_index": "birkin_mnemosyne.memory_index_integrity",
    "SplitReport": "birkin_mnemosyne.memory_index_migration",
    "split_note": "birkin_mnemosyne.memory_index_migration",
    "format_coverage": "birkin_mnemosyne.memory_index_migration",
    "KibitzerAdapter": "birkin_mnemosyne.kibitzer",
    "RecallDocument": "birkin_mnemosyne.kibitzer",
    "RecallCandidate": "birkin_mnemosyne.kibitzer",
    "RecallResult": "birkin_mnemosyne.kibitzer",
    "RecallNudge": "birkin_mnemosyne.kibitzer",
    "Admission": "birkin_mnemosyne.kibitzer",
    "admit": "birkin_mnemosyne.kibitzer",
    "render_recall": "birkin_mnemosyne.kibitzer",
    "RerankError": "birkin_mnemosyne.crosslingual",
    "opengateway_decider": "birkin_mnemosyne.crosslingual",
    "translate_views": "birkin_mnemosyne.crosslingual",
    "StartupReader": "birkin_mnemosyne.startup",
    "StartupBundle": "birkin_mnemosyne.startup",
    "StartupError": "birkin_mnemosyne.startup",
    "Coverage": "birkin_mnemosyne.startup_coverage",
    "IdentityReader": "birkin_mnemosyne.identity_reader",
    "IdentityReadError": "birkin_mnemosyne.identity_reader",
    "ReadResult": "birkin_mnemosyne.identity_reader",
    "Section": "birkin_mnemosyne.identity_reader",
    "Answer": "birkin_mnemosyne.consolidation",
    "Consolidation": "birkin_mnemosyne.consolidation",
    "Question": "birkin_mnemosyne.consolidation",
    "ReviewError": "birkin_mnemosyne.review_journal",
    "Receipt": "birkin_mnemosyne.review_journal",
    "ARCHIVE_CAP_FRACTION": "birkin_mnemosyne.curation_contract",
    "ARCHIVE_CAP_MIN": "birkin_mnemosyne.curation_contract",
    "ARCHIVE_ZONE": "birkin_mnemosyne.mnemosyne",
    "OPS": "birkin_mnemosyne.curation_contract",
    "PLAN_VERSION": "birkin_mnemosyne.curation_contract",
    "PROFILE_DESCRIPTIONS": "birkin_mnemosyne.profiles",
    "CurationOutcome": "birkin_mnemosyne.curation_contract",
    "Mnemosyne": "birkin_mnemosyne.mnemosyne",
    "ProfileAction": "birkin_mnemosyne.profiles",
    "ProfileExchange": "birkin_mnemosyne.profiles",
    "ProfileMemory": "birkin_mnemosyne.profiles",
    "ProfileProposal": "birkin_mnemosyne.profiles",
    "ProfileReviewError": "birkin_mnemosyne.profiles",
    "ProfileReviewer": "birkin_mnemosyne.profiles",
    "ProfileSaver": "birkin_mnemosyne.profiles",
    "VaultMemory": "birkin_mnemosyne.memory",
    "BASIS_VALUES": "birkin_mnemosyne.evidence",
    "EvidenceError": "birkin_mnemosyne.evidence",
    "validate_provenance": "birkin_mnemosyne.evidence",
    "read_provenance": "birkin_mnemosyne.evidence",
    "format_provenance": "birkin_mnemosyne.evidence",
    "provenance_fields": "birkin_mnemosyne.evidence",
    "provenance_fields_from_text": "birkin_mnemosyne.evidence",
    "declared_provenance_fields": "birkin_mnemosyne.evidence",
    "OBSERVATION_PLAN_VERSION": "birkin_mnemosyne.observations",
    "OBSERVATION_ZONE": "birkin_mnemosyne.observations",
    "MAX_OBSERVATION_OPS": "birkin_mnemosyne.observations",
    "DERIVED_BASES": "birkin_mnemosyne.observations",
    "ObservationError": "birkin_mnemosyne.observations",
    "ObservationOutcome": "birkin_mnemosyne.observations",
    "mechanical_observation_catalog": "birkin_mnemosyne.observations",
    "build_observation_prompt": "birkin_mnemosyne.observations",
    "validate_observation_plan": "birkin_mnemosyne.observations",
    "parse_observation_plan": "birkin_mnemosyne.observations",
    "generate_observation_plan": "birkin_mnemosyne.observations",
    "evaluate_observation_plan": "birkin_mnemosyne.observations",
    "undo_observation_transaction": "birkin_mnemosyne.observations",
    "compose_observation_note": "birkin_mnemosyne.memory",
    "render_entity_cards": "birkin_mnemosyne.entity_cards",
    "render_cards": "birkin_mnemosyne.entity_cards",
    "matching_entities": "birkin_mnemosyne.entity_cards",
    "discover_entities": "birkin_mnemosyne.entity_cards",
    "MAX_FACTS_PER_CARD": "birkin_mnemosyne.entity_cards",
    "DEFAULT_MAX_CARDS": "birkin_mnemosyne.entity_cards",
    "MAX_CARDS": "birkin_mnemosyne.entity_cards",
    "MemoryStore": "birkin_mnemosyne.store",
    "FileStore": "birkin_mnemosyne.store",
    "SqliteStore": "birkin_mnemosyne.store",
    "ReadOnlySqliteStore": "birkin_mnemosyne.store",
    "Source": "birkin_mnemosyne.store",
    "SourceMissing": "birkin_mnemosyne.store",
    "StoreLocked": "birkin_mnemosyne.store",
    "MigrationReport": "birkin_mnemosyne.store",
    "migrate": "birkin_mnemosyne.store",
    "VersionMismatchError": "birkin_mnemosyne.memory",
    "bm25_scores": "birkin_mnemosyne.mnemosyne",
    "build_plan_prompt": "birkin_mnemosyne.curation_prompt",
    "default_dynamics": "birkin_mnemosyne.mnemosyne",
    "effective_strength": "birkin_mnemosyne.mnemosyne",
    "evaluate_plan": "birkin_mnemosyne.curation",
    "extract_plan": "birkin_mnemosyne.curation_prompt",
    "get_completer": "birkin_mnemosyne.providers",
    "mechanical_catalog": "birkin_mnemosyne.curation_prompt",
    "potentiate": "birkin_mnemosyne.mnemosyne",
    "run_curation_pass": "birkin_mnemosyne.curation",
    "slug": "birkin_mnemosyne.mnemosyne",
    "tokenize": "birkin_mnemosyne.mnemosyne",
    "validate_clamp": "birkin_mnemosyne.curation_gate",
}

__all__ = [*_EXPORTS, "entity_cards", "__version__"]


def __getattr__(name: str) -> Any:
    if name == "entity_cards":
        # Keep the submodule itself on the package so both
        # ``from birkin_mnemosyne.entity_cards import ...`` and
        # ``from birkin_mnemosyne import entity_cards`` stay order-independent.
        # The module is callable and forwards to its public function.
        module = import_module("birkin_mnemosyne.entity_cards")
        globals()[name] = module
        return module
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(_EXPORTS[name])
    value = getattr(module, name)
    globals()[name] = value
    return value
