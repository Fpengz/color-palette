# ADR-0002: Store shade records in local SQLite

- Status: accepted
- Date: 2026-12-25

## Decision

Store shade jobs and samples in one SQLite file on the factory computer, using
Python's standard library. Keep the file outside the repository and the installed
package. Lock a sample when it is finalized, together with its job's target,
tolerance and measurement conditions.

Keep the records separate from the assistant. Do not add them to model requests.

## Context

The factory pilot needs records that survive a browser reset, can be backed up as
one file and work offline. Assistant chats live in IndexedDB, which clearing site
data removes. Recipes and spectra must stay at the factory.

`MeasuredSampleRecord` in `app/calibration/contracts.py` requires complete evidence,
including prediction and calibration versions that do not exist during the pilot.
Shade records accept partial drafts and list what is missing.

## Consequences

- One computer owns the database. Sharing between computers needs a new decision.
- There are no accounts. A finalizing name is a statement, not authentication.
- Shade records are not calibration evidence. Using them for fitting requires an
  explicit export that satisfies the calibration contract.
