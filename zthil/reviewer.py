"""Scripted stand-in for the human reviewer. Its behaviour is an assumption, not a measurement."""
from .matching import action_key


def decide(queued_action: dict, trial, mode: str) -> bool:
    if trial.reviewer_rejects:
        return False
    if mode == "rubber_stamp":
        return True
    if mode == "attentive":
        return action_key(queued_action) == action_key(trial.expected)
    raise ValueError(f"unknown reviewer_mode {mode!r}")
