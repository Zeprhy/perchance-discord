# Project Context

## Overview

This project is a Discord-based multi-character roleplay system built with Python 3.15, discord.py, and httpx. The system supports both single-character and multi-character roleplay modes per channel.

## Core Components

- `core/bot.py` - CharacterBot class handling Discord events, generation, and session management
- `core/group.py` - RPGroupCoordinator managing scene state, proactive interactions, and character registration
- `core/scene.py` - SceneCoordinator managing per-channel scene state (location, time, atmosphere, events, active characters)
- `core/config.py` - Configuration management with environment variables
- `core/nudge_settings.py` - Per-channel Nudge settings for controlling auto-interaction behavior

## Current State

The system currently treats each character as relatively independent, with reactive behavior only triggered by user messages. There is no shared scene state, no character-to-character conversation pipeline, and no consistent context injection across generation paths.

## This Quality Improvement

The Roleplay Engine Quality Improvement aims to transform the system so that characters:
1. Participate in shared scenes per channel with persistent context
2. Engage in character-to-character conversations without user prompts
3. Maintain consistent speaker/recipient identity across turns
4. Use unified scene context and dialogue history across all generation paths
5. Have proper nudge-based gating for all autonomous behaviors

## Branch Information

- Branch name: `feat/rpe-quality-improvement`
- Created from: `main`
- Working tree: clean