# Changelog

## 2026-12-28  Study methods and scoring

The [README](README.md#how-this-was-built) explains why a missed decision and an override are scored separately. All three reports link to that explanation.

## 2026-12-28  How I designed the memory studies

The README and three reports explain what I chose to compare and how the studies were built. The saved trials and scores are unchanged.

## 2026-12-28  How I tested the memory effect

The README explains why I reran the first experiment with controls. The data guide describes what the three archives contain.

## 2026-12-27  Two decisions from the memory studies

The README shows why waiting was correct on a tie and how a summary lost both scores needed to pick B. The original demo now says up front that it uses placeholders and runs no model.

## 2026-12-27  Replay the saved studies offline

`python3 -m evaluation.replay` verifies the three evidence archives and checks all 580 trial scores against the saved results. It shows two recorded decisions without an API key or new model calls.

## 2026-12-27  Automated tests

GitHub Actions runs the offline tests on every push and pull request. A second job fetches the full Git history so both comparisons with the original code must pass.

## 2026-12-27  Offline pilot tests

Tests with fake providers use each plan's pricing date so they can check setup failures and plan expiry separately. Two tests skip when the original Git commit is unavailable, including in ZIP downloads.
