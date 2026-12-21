# Architecture Decisions

## Key Design Decisions

### 1. Immutable Per-Interaction Context (vs Mutable Global State)

**Decision:** Replace mutable global `current_pair` in RPGroupCoordinator with immutable per-interaction `InteractionContext` objects.

**Rationale:**
- Multi-channel concurrency safety: each channel's interaction context is independent
- Eliminates race conditions when multiple channels run simultaneously
- Makes testing easier by providing deterministic context per test case
- Clear ownership of identity state (speaker, recipient, scene context, shared history)

**Status:** PROPOSED - pending implementation audit

### 2. Scene Context Before Group Context

**Decision:** Always inject `[SCENE ADEGAN BERSAMA]` block into prompt `extra_parts` before any group-level context, for both reactive (user-message) and proactive (scheduled) generation paths.

**Rationale:**
- Ensures all characters have consistent scene awareness regardless of generation trigger
- Prevents "scene amnesia" after user commands
- Shared across all characters in the same channel

**Status:** PROPOSED

### 3. Dedicated Pair Conversation Pipeline (not kirim_dan_balas for target dialogue)

**Decision:** Do NOT assume `target.kirim_dan_balas()` is suitable for receiving character-originated dialogue. Instead, build a dedicated pair conversation pipeline in `core/group.py`.

**Audit findings of `kirim_dan_balas()` semantics:**
- History handling: designed for user-originated replies, not character-to-character
- User identity assumptions: embeds user_name/user_persona which are inappropriate for inter-character dialogue
- Message dispatch: sends to Discord with user attribution, not character attribution
- Group notification: triggers group-wide notifications unsuitable for pair conversations
- History persistence: does not integrate with shared dialogue history system

**Status:** PROPOSED - pending dedicated pipeline implementation

### 4. Separation of Three Context Types

**Decision:** Explicitly distinguish and separate three types of context:

- **Scene Context:** Lokasi, waktu, atmosfer, karakter yang hadir di adegan
- **Shared Dialogue History:** Dialog terbaru antar karakter dalam satu adegan (dicatat setelah generation, sebelum dikirim)
- **Character Personal Context:** Memori personal masing-masing karakter (seperti preferensi, historis hubungan)

**Rationale:**
- Prevents confusion between scene metadata and conversation history
- Enables precise repetition prevention (exact duplicate vs tracking across history)
- Makes each generation path's dependencies explicit

**Status:** PROPOSED - pending implementation verification

### 5. Nudge Gating at Runtime (not just GUI storage)

**Decision:** Nudge settings must be actively applied at runtime via `apply_nudge_settings()` in coordinator, not just stored per-channel via GUI.

**Rationale:**
- Settings stored but not applied = toggle ignored failure mode
- Runtime gating ensures immediate effect when toggles change
- Enables dynamic reconfiguration without bot restart

**Status:** PROPOSED - pending runtime integration test

### 6. Emotion System Excluded from Scope

**Decision:** Remove `core/emotion.py`, jealousy/trust decay, energy-based autonomous behavior, and mood simulation from this quality improvement.

**Rationale:**
- Complexity outweighs benefit for this iteration
- Repetition prevention retained as separate concern
- Keeps scope focused on core scene participation and conversation flow
- Can be added in a follow-up iteration

**Status:** DECIDED - removed from scope

## Implementation Principles

1. **Test-driven:** Every task has corresponding tests that must pass RED→GREEN
2. **Minimal risk:** Each task builds on established interfaces; no circular imports
3. **Backward compatible:** Existing user-to-character interactions continue working
4. **Configurable:** All new capabilities via environment variables with sensible defaults
5. **Documentation-first:** Roadmap, README, and plan files stay in sync

## Unresolved Questions (for future decisions)

1. Final `InteractionContext` data model fields and serialization format
2. Exact size and content of `recent_dialogue_hashes` set (currently 5 entries)
3. Whether `kirim_dan_balas()` receives any enhancement or remains as-is for user-only paths
4. Long-term emotion system design if added in follow-up iteration
5. Optimal `PROACTIVE_PAIR_EVERY` default value after empirical testing