---
id: example-local-storage
type: decision
project: Example
title: Catalog storage
created: '2026-11-16T12:00:00+00:00'
updated: '2026-11-16T12:00:00+00:00'
tags: [example, architecture]
source: fictional-example
confidence: 0.5
status: active
sensitivity: public
---

# Catalog storage

Keep each book in a Markdown note and build a SQLite index for fast lookup.
The notes remain readable when the database is rebuilt. Check search time
and index size after importing the next collection.
