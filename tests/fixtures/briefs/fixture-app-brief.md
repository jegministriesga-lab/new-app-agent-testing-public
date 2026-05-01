# Fixture App — Technical Brief

## Overview

A minimal "request approval" app used to integration-test the QA agent.

## Personas (PCO custom field: `app_role`)

- **Applicant** (`app_role: applicant`) — submits requests, sees only their own.
- **Reviewer** (`app_role: reviewer`) — sees pending requests in `/admin/queue`.
- **Admin** (`app_role: admin`) — same as reviewer plus future approval powers.

## Permissions

- `/admin/queue` is admin-only. Applicants and reviewers must receive 403.
- Applicants can only see their own request detail (`GET /requests/{id}`).

## User flows

1. Applicant logs in, posts a new request via `POST /requests` with title + body. Request appears with `status=pending`.
2. Admin views `/admin/queue` and sees the new pending request.
3. Submitting a request triggers an email notification (suppressed in test mode).

## Out of scope

- Approval workflow itself (intentionally not implemented in fixture).
- Edit / delete of submitted requests.
