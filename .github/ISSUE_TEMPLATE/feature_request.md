---
name: Feature request / backend proposal
about: Propose a new backend, pipeline, QA check or benchmark task
title: "[feat] "
labels: enhancement
assignees: ""
---

## Problem

What is missing or painful today? Which task family (face / body / hard_surface / general_object / scene) does it affect?

## Proposal

Describe the change. For a new upstream backend, include:

- Upstream repo URL and pinned commit SHA:
- License (code **and** weights) and whether commercial use is allowed:
- VRAM / runtime requirements and modalities (text / image / mesh / pointcloud):
- Output contract: GLB metres/Y-up? Scene IR (`scene_dir`)? STEP? rig?
- Which pipeline stage(s) it should join in `configs/pipelines.yaml`:

## Alternatives considered

## Validation plan

How should this be tested (CPU test, mock, GPU hardware, benchmark tasks)? Are you willing to submit a PR?
